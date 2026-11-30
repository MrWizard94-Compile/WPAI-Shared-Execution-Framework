"""Tests for composed W1 workflow behavior, branch/fallback paths, CLI, and security boundaries."""

from __future__ import annotations

import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import repo_health as repo
import wpai_exec as app


MAIN_SHA = "a" * 40
FEAT_SHA = "b" * 40
ALT_SHA = "c" * 40


class SyntheticW1Reader(repo.Reader):
    """Deterministic fake Reader recording every Git and GitHub read without network or private checkout."""

    def __init__(
        self,
        cancellation=None,
        *,
        local_ok: bool = True,
        remote_ok: bool = True,
        branch: str | None = "main",
        head_sha: str = MAIN_SHA,
        local_main_sha: str = MAIN_SHA,
        remote_main_sha: str = MAIN_SHA,
        live_branches: list[dict] | None = None,
        live_truncated: bool = False,
        remote_active_sha: str | None = FEAT_SHA,
        failed_runs_main: list[dict] | None = None,
        failed_runs_active: list[dict] | None = None,
        worktree_dirty: bool = False,
    ):
        super().__init__(cancellation)
        self.local_ok = local_ok
        self.remote_ok = remote_ok
        self.branch = branch
        self.head_sha = head_sha
        self.local_main_sha = local_main_sha
        self.remote_main_sha = remote_main_sha
        self.live_branches = (
            [{"name": "main", "sha": remote_main_sha}] if live_branches is None else live_branches
        )
        self.live_truncated = live_truncated
        self.remote_active_sha = remote_active_sha
        self.failed_runs_main = [] if failed_runs_main is None else failed_runs_main
        self.failed_runs_active = [] if failed_runs_active is None else failed_runs_active
        self.worktree_dirty = worktree_dirty
        self.git_calls: list[tuple[str, ...]] = []
        self.github_calls: list[tuple[str, dict | None]] = []

    def git(self, *args, config=(), empty_code=None, input_bytes=None):
        self.git_calls.append(tuple(args))
        if not self.local_ok:
            raise repo.Unavailable("checkout_origin_mismatch")
        cmd = args[0]
        if cmd == "rev-parse":
            if "--verify" in args and args[-1] == "HEAD":
                return (self.head_sha + "\n").encode()
            if "--verify" in args and args[-1] == "refs/heads/main":
                return (self.local_main_sha + "\n").encode()
            if args[-1] == "--is-shallow-repository":
                return b"false\n"
        if cmd == "symbolic-ref":
            return ((self.branch + "\n").encode() if self.branch else b"")
        if cmd == "ls-files":
            return b"100644 deadbeef 0\tREADME.md\0"
        if cmd == "config":
            return b""
        if cmd == "check-attr":
            return b"README.md\0filter\0unspecified\0"
        if cmd == "status":
            return b"1 .M N... 100644 100644 100644 dead dead README.md\0" if self.worktree_dirty else b""
        if cmd == "for-each-ref":
            rows = [f"refs/heads/main\t{self.local_main_sha}\t"]
            if self.branch and self.branch != "main":
                rows.append(f"refs/heads/{self.branch}\t{self.head_sha}\t")
            return ("\n".join(rows) + "\n").encode()
        if cmd == "rev-list":
            return b"1\t2\n"
        if cmd == "log":
            return f"{self.head_sha}\t2026-11-29T00:00:00Z\tLocal commit subject\n".encode()
        raise repo.Unavailable(f"unexpected_git_{cmd}")

    def github(self, endpoint, *, query=None, jq):
        self.github_calls.append((endpoint, query))
        if endpoint == "":
            if not self.remote_ok:
                return {"id": 999, "full_name": "other/repo", "default_branch": "main", "private": True}
            return {"id": repo.REPO_ID, "full_name": repo.REPO, "default_branch": "main", "private": True}
        if not self.remote_ok:
            raise AssertionError(f"Dependent GitHub call {endpoint!r} must not execute when remote_identity failed")
        if endpoint == "/git/ref/heads/main":
            return self.remote_main_sha
        if endpoint.startswith("/git/ref/heads/"):
            if self.remote_active_sha is None:
                raise repo.Unavailable("github_get_exit_1")
            return self.remote_active_sha
        if endpoint == "/branches":
            items = list(self.live_branches)
            if self.live_truncated:
                items.extend(
                    {"name": f"extra-{idx:02d}", "sha": MAIN_SHA}
                    for idx in range(repo.REF_LIMIT + 1)
                )
            return items
        if endpoint == "/pulls":
            return [{"number": 12, "draft": False, "destination": "main", "head_sha": FEAT_SHA}]
        if endpoint == "/actions/workflows":
            return {"total": 1, "items": [{"id": 1, "name": "CI", "state": "active"}]}
        if endpoint == "/actions/runs":
            req_branch = (query or {}).get("branch")
            items = self.failed_runs_main if req_branch == "main" else self.failed_runs_active
            return {"total": len(items), "items": items}
        if endpoint == "/commits":
            return [{"sha": self.remote_main_sha, "date": "2026-11-29T00:00:00Z", "subject": "Remote commit"}]
        if endpoint.endswith("/check-runs"):
            return {"total": 1, "items": [{"id": 50, "name": "unit", "status": "completed", "conclusion": "success"}]}
        if endpoint.endswith("/status"):
            return {"total": 1, "items": [{"context": "lint", "state": "success"}]}
        if "/actions/runs/" in endpoint and endpoint.endswith("/jobs"):
            run_id = int(endpoint.split("/")[3])
            return {
                "total": 1,
                "items": [{
                    "id": run_id * 10,
                    "conclusion": "failure",
                    "name": f"job-{run_id}",
                    "failed_steps": [{"number": 2, "name": "test", "conclusion": "failure"}],
                }],
            }
        if endpoint.startswith("/compare/"):
            return {"ahead": 2, "behind": 1}
        raise repo.Unavailable(f"unexpected_github_{endpoint}")


class W1WorkflowBehaviorTests(unittest.TestCase):
    def _run_with_reader(self, reader_instance: SyntheticW1Reader):
        def factory(ctx):
            reader_instance.bind_context(ctx)
            return reader_instance

        with patch.object(
            repo,
            "local_identity",
            side_effect=lambda r: (
                {"origin_repo": repo.REPO}
                if r.local_ok
                else (_ for _ in ()).throw(repo.Unavailable("checkout_origin_mismatch"))
            ),
        ):
            host = repo.create_execution_host(process_factory=factory)
            run_result = repo.run_w1_workflow({"project": "trackforge"}, host=host)
            first_git_calls = list(reader_instance.git_calls)
            first_github_calls = list(reader_instance.github_calls)
            public_payload = repo.health({"project": "trackforge"}, host=host)
        reader_instance.git_calls = first_git_calls
        reader_instance.github_calls = first_github_calls
        return run_result, public_payload

    def test_healthy_main_branch_runs_through_dag_and_skips_active_branch_steps(self):
        reader = SyntheticW1Reader(branch="main", head_sha=MAIN_SHA, local_main_sha=MAIN_SHA, remote_main_sha=MAIN_SHA)
        run_res, payload = self._run_with_reader(reader)

        self.assertEqual(run_res.state, "SUCCEEDED")
        for skipped_id in (
            "s17_active_divergence",
            "s18_runs_active",
            "s19_remote_active",
            "s20_resolve_active_target",
            "s21_checks_active",
            "s22_statuses_active",
            "s24_failed_jobs_0",
            "s25_failed_jobs_1",
            "s26_failed_jobs_2",
        ):
            self.assertEqual(run_res.steps[skipped_id]["state"], "SKIPPED", skipped_id)

        self.assertEqual(payload["status"], "OK")
        self.assertEqual(tuple(payload["facts"].keys()), repo.W1_FIELD_NAMES)
        self.assertTrue(all(f["status"] == "observed" for f in payload["facts"].values()))
        self.assertEqual(
            payload["facts"]["07_main_divergence"]["value"]["active_divergence"],
            payload["facts"]["07_main_divergence"]["value"]["local_main_divergence"],
        )

    def test_local_identity_failure_blocks_only_local_steps_while_remote_branch_completes(self):
        reader = SyntheticW1Reader(local_ok=False, remote_ok=True)
        run_res, payload = self._run_with_reader(reader)

        self.assertEqual(run_res.state, "PARTIAL")
        self.assertEqual(run_res.steps["s01_local_identity"]["state"], "FAILED")
        self.assertEqual(run_res.steps["s02_remote_identity"]["state"], "SUCCEEDED")
        for blocked_local in (
            "s03_local_head",
            "s04_local_worktree",
            "s05_local_refs",
            "s06_local_main",
            "s12_local_commits",
            "s16_local_main_divergence",
            "s17_active_divergence",
            "s18_runs_active",
            "s19_remote_active",
            "s20_resolve_active_target",
            "s21_checks_active",
            "s22_statuses_active",
        ):
            self.assertEqual(run_res.steps[blocked_local]["state"], "BLOCKED", blocked_local)
        self.assertEqual(reader.git_calls, [])

        for succeeded_remote in (
            "s07_remote_main",
            "s08_live_refs",
            "s09_open_pulls",
            "s10_workflows",
            "s11_runs_main",
            "s13_remote_commits",
            "s14_checks_main",
            "s15_statuses_main",
        ):
            self.assertEqual(run_res.steps[succeeded_remote]["state"], "SUCCEEDED", succeeded_remote)

        facts = payload["facts"]
        self.assertEqual(facts["01_identity"]["status"], "partial")
        self.assertEqual(facts["02_local_head"]["reason"], "local_identity_unavailable")
        self.assertEqual(facts["04_working_tree"]["reason"], "local_identity_unavailable")
        self.assertEqual(facts["03_remote_main"]["status"], "observed")
        self.assertEqual(facts["09_open_pull_requests"]["status"], "observed")
        self.assertEqual(facts["10_applicable_actions"]["status"], "observed")

    def test_remote_identity_failure_blocks_only_remote_steps_while_local_branch_completes(self):
        reader = SyntheticW1Reader(local_ok=True, remote_ok=False, worktree_dirty=True)
        run_res, payload = self._run_with_reader(reader)

        self.assertEqual(run_res.state, "PARTIAL")
        self.assertEqual(run_res.steps["s01_local_identity"]["state"], "SUCCEEDED")
        self.assertEqual(run_res.steps["s02_remote_identity"]["state"], "FAILED")
        for blocked_remote in (
            "s07_remote_main",
            "s08_live_refs",
            "s09_open_pulls",
            "s10_workflows",
            "s11_runs_main",
            "s13_remote_commits",
            "s14_checks_main",
            "s15_statuses_main",
            "s16_local_main_divergence",
            "s17_active_divergence",
            "s18_runs_active",
            "s19_remote_active",
            "s20_resolve_active_target",
            "s21_checks_active",
            "s22_statuses_active",
            "s23_plan_failed_jobs",
            "s24_failed_jobs_0",
            "s25_failed_jobs_1",
            "s26_failed_jobs_2",
        ):
            self.assertEqual(run_res.steps[blocked_remote]["state"], "BLOCKED", blocked_remote)

        facts = payload["facts"]
        self.assertEqual(facts["02_local_head"]["status"], "observed")
        self.assertEqual(facts["04_working_tree"]["value"], "dirty")
        self.assertEqual(facts["08_recent_commits"]["value"]["local_head"]["status"], "observed")
        self.assertEqual(facts["03_remote_main"]["reason"], "remote_identity_unavailable")
        self.assertEqual(facts["09_open_pull_requests"]["reason"], "remote_identity_unavailable")
        self.assertEqual(facts["11_failed_checks"]["reason"], "applicable_ci_unavailable")

    def test_active_branch_equal_sha_different_sha_and_truncated_ref_fallback(self):
        # Case A: Non-main branch whose remote SHA differs from main, present in non-truncated sample.
        reader_diff = SyntheticW1Reader(
            branch="feature/core",
            head_sha=FEAT_SHA,
            local_main_sha=MAIN_SHA,
            remote_main_sha=MAIN_SHA,
            live_branches=[
                {"name": "main", "sha": MAIN_SHA},
                {"name": "feature/core", "sha": FEAT_SHA},
            ],
            live_truncated=False,
        )
        res_diff, payload_diff = self._run_with_reader(reader_diff)
        self.assertEqual(res_diff.steps["s17_active_divergence"]["state"], "SUCCEEDED")
        self.assertEqual(res_diff.steps["s18_runs_active"]["state"], "SUCCEEDED")
        self.assertEqual(res_diff.steps["s19_remote_active"]["state"], "SKIPPED")
        self.assertEqual(res_diff.steps["s21_checks_active"]["state"], "SUCCEEDED")
        self.assertEqual(res_diff.steps["s22_statuses_active"]["state"], "SUCCEEDED")
        self.assertIn("checks_active", payload_diff["facts"]["10_applicable_actions"]["value"])

        # Case B: Non-main branch whose remote SHA equals main -> checks_active & statuses_active SKIPPED.
        reader_same = SyntheticW1Reader(
            branch="feature/synced",
            head_sha=MAIN_SHA,
            local_main_sha=MAIN_SHA,
            remote_main_sha=MAIN_SHA,
            live_branches=[
                {"name": "main", "sha": MAIN_SHA},
                {"name": "feature/synced", "sha": MAIN_SHA},
            ],
            live_truncated=False,
        )
        res_same, payload_same = self._run_with_reader(reader_same)
        self.assertEqual(res_same.steps["s18_runs_active"]["state"], "SUCCEEDED")
        self.assertEqual(res_same.steps["s20_resolve_active_target"]["state"], "SUCCEEDED")
        self.assertEqual(res_same.steps["s21_checks_active"]["state"], "SKIPPED")
        self.assertEqual(res_same.steps["s22_statuses_active"]["state"], "SKIPPED")
        self.assertNotIn("checks_active", payload_same["facts"]["10_applicable_actions"]["value"])

        # Case C: Truncated remote-ref sample triggers s19_remote_active fallback; if missing on remote,
        #         checks_active and statuses_active block and report active_remote_sha_unavailable.
        reader_fallback_ok = SyntheticW1Reader(
            branch="feature/deep",
            head_sha=ALT_SHA,
            local_main_sha=MAIN_SHA,
            remote_main_sha=MAIN_SHA,
            live_branches=[{"name": "main", "sha": MAIN_SHA}],
            live_truncated=True,
            remote_active_sha=ALT_SHA,
        )
        res_fb_ok, _ = self._run_with_reader(reader_fallback_ok)
        self.assertEqual(res_fb_ok.steps["s19_remote_active"]["state"], "SUCCEEDED")
        self.assertEqual(res_fb_ok.steps["s21_checks_active"]["state"], "SUCCEEDED")
        self.assertEqual(res_fb_ok.steps["s22_statuses_active"]["state"], "SUCCEEDED")

        reader_fallback_miss = SyntheticW1Reader(
            branch="feature/unpushed",
            head_sha=ALT_SHA,
            local_main_sha=MAIN_SHA,
            remote_main_sha=MAIN_SHA,
            live_branches=[{"name": "main", "sha": MAIN_SHA}],
            live_truncated=True,
            remote_active_sha=None,
        )
        res_fb_miss, payload_fb_miss = self._run_with_reader(reader_fallback_miss)
        self.assertEqual(res_fb_miss.steps["s19_remote_active"]["state"], "FAILED")
        self.assertEqual(res_fb_miss.steps["s20_resolve_active_target"]["state"], "FAILED")
        self.assertEqual(res_fb_miss.steps["s21_checks_active"]["state"], "BLOCKED")
        self.assertEqual(res_fb_miss.steps["s22_statuses_active"]["state"], "BLOCKED")
        actions_val = payload_fb_miss["facts"]["10_applicable_actions"]["value"]
        self.assertEqual(actions_val["checks_active"]["reason"], "active_remote_sha_unavailable")
        self.assertEqual(actions_val["statuses_active"]["reason"], "active_remote_sha_unavailable")

    def test_failed_run_job_detail_cap_and_incomplete_reporting(self):
        runs_main = [
            {"id": 101, "name": "CI-1", "head_sha": MAIN_SHA, "status": "completed", "conclusion": "failure", "event": "push", "created_at": "2026-11-29T00:00:00Z"},
            {"id": 102, "name": "CI-2", "head_sha": MAIN_SHA, "status": "completed", "conclusion": "timed_out", "event": "push", "created_at": "2026-11-29T00:00:00Z"},
        ]
        runs_active = [
            {"id": 103, "name": "CI-3", "head_sha": FEAT_SHA, "status": "completed", "conclusion": "failure", "event": "push", "created_at": "2026-11-29T00:00:00Z"},
            {"id": 104, "name": "CI-4", "head_sha": FEAT_SHA, "status": "completed", "conclusion": "failure", "event": "push", "created_at": "2026-11-29T00:00:00Z"},
            {"id": 105, "name": "CI-5", "head_sha": FEAT_SHA, "status": "completed", "conclusion": "cancelled", "event": "push", "created_at": "2026-11-29T00:00:00Z"},
        ]
        reader = SyntheticW1Reader(
            branch="feature/ci",
            head_sha=FEAT_SHA,
            live_branches=[{"name": "main", "sha": MAIN_SHA}, {"name": "feature/ci", "sha": FEAT_SHA}],
            failed_runs_main=runs_main,
            failed_runs_active=runs_active,
        )
        run_res, payload = self._run_with_reader(reader)
        self.assertEqual(run_res.steps["s24_failed_jobs_0"]["state"], "SUCCEEDED")
        self.assertEqual(run_res.steps["s25_failed_jobs_1"]["state"], "SUCCEEDED")
        self.assertEqual(run_res.steps["s26_failed_jobs_2"]["state"], "SUCCEEDED")

        failed_field = payload["facts"]["11_failed_checks"]
        self.assertEqual(failed_field["status"], "partial")
        self.assertIn("jobs:104", failed_field["value"]["incomplete"])
        self.assertIn("jobs:105", failed_field["value"]["incomplete"])
        job_endpoints = [ep for ep, _ in reader.github_calls if ep.endswith("/jobs")]
        self.assertEqual(
            sorted(job_endpoints),
            ["/actions/runs/101/jobs", "/actions/runs/102/jobs", "/actions/runs/103/jobs"],
        )

    def test_both_identity_checks_failing_blocks_all_descendants(self):
        reader = SyntheticW1Reader(local_ok=False, remote_ok=False)
        run_res, payload = self._run_with_reader(reader)

        self.assertEqual(run_res.state, "PARTIAL")
        self.assertEqual(run_res.steps["s01_local_identity"]["state"], "FAILED")
        self.assertEqual(run_res.steps["s02_remote_identity"]["state"], "FAILED")
        for sid, step_rec in run_res.steps.items():
            if sid in ("s01_local_identity", "s02_remote_identity"):
                continue
            if sid == "s27_reconcile_report":
                self.assertEqual(step_rec["state"], "SUCCEEDED")
            else:
                self.assertEqual(step_rec["state"], "BLOCKED", sid)
        self.assertEqual(reader.git_calls, [])
        self.assertEqual(reader.github_calls, [("", None)])

        facts = payload["facts"]
        self.assertEqual(tuple(facts.keys()), repo.W1_FIELD_NAMES)
        self.assertEqual(facts["01_identity"]["status"], "partial")
        self.assertEqual(facts["01_identity"]["reason"], "no_sources_available")
        self.assertEqual(facts["12_discrepancies"]["reason"], "comparison_inputs_unavailable")

    def test_w1_concurrency_ceiling_and_cancellation_across_real_dag(self):
        import threading

        lock = threading.Lock()
        in_flight = 0
        peak_in_flight = 0

        class SlowSyntheticReader(SyntheticW1Reader):
            def _pause(self):
                nonlocal in_flight, peak_in_flight
                with lock:
                    in_flight += 1
                    if in_flight > peak_in_flight:
                        peak_in_flight = in_flight
                try:
                    threading.Event().wait(0.02)
                finally:
                    with lock:
                        in_flight -= 1

            def git(self, *args, **kwargs):
                self._pause()
                return super().git(*args, **kwargs)

            def github(self, endpoint, *, query=None, jq):
                self._pause()
                return super().github(endpoint, query=query, jq=jq)

        reader = SlowSyntheticReader(
            branch="feature/concurrency",
            head_sha=FEAT_SHA,
            live_branches=[{"name": "main", "sha": MAIN_SHA}, {"name": "feature/concurrency", "sha": FEAT_SHA}],
        )
        run_res, _ = self._run_with_reader(reader)
        self.assertEqual(run_res.state, "SUCCEEDED")
        self.assertLessEqual(peak_in_flight, repo.MAX_ACTIVE_STEPS)
        self.assertLessEqual(run_res.measurements["max_concurrent_steps_observed"], repo.MAX_ACTIVE_STEPS)
        self.assertGreaterEqual(run_res.measurements["max_concurrent_steps_observed"], 2)

        # Verify mid-run cancellation stops remaining admissions and marks the run CANCELLED.
        cancel_event = threading.Event()

        class CancellingReader(SyntheticW1Reader):
            def github(self, endpoint, *, query=None, jq):
                if endpoint == "":
                    cancel_event.set()
                return super().github(endpoint, query=query, jq=jq)

        cancel_reader = CancellingReader()

        def cancel_factory(ctx):
            cancel_reader.bind_context(ctx)
            return cancel_reader

        with patch.object(repo, "local_identity", return_value={"origin_repo": repo.REPO}):
            host = repo.create_execution_host(process_factory=cancel_factory)
            cancelled_run = repo.run_w1_workflow(
                {"project": "trackforge"},
                cancellation=cancel_event,
                host=host,
            )
        self.assertEqual(cancelled_run.state, "CANCELLED")
        self.assertEqual(host.accounting_snapshot()["active_steps"], 0)
        self.assertEqual(host.accounting_snapshot()["active_runs"], 0)

    def test_w1_divergence_github_fallback_and_discrepancies_reconciliation(self):
        class ShallowReader(SyntheticW1Reader):
            def git(self, *args, **kwargs):
                if args[0] == "rev-parse" and args[-1] == "--is-shallow-repository":
                    return b"true\n"
                if args[0] == "for-each-ref":
                    return (
                        f"refs/heads/main\t{FEAT_SHA}\t\n"
                        f"refs/heads/local-only\t{ALT_SHA}\t\n"
                        f"refs/remotes/origin/stale-remote\t{ALT_SHA}\t\n"
                    ).encode()
                return super().git(*args, **kwargs)

        reader = ShallowReader(
            branch="main",
            head_sha=FEAT_SHA,
            local_main_sha=FEAT_SHA,
            remote_main_sha=MAIN_SHA,
            live_branches=[
                {"name": "main", "sha": ALT_SHA},  # Deliberately differs from direct remote_main_sha!
                {"name": "remote-only", "sha": FEAT_SHA},
            ],
            worktree_dirty=True,
        )
        _, payload = self._run_with_reader(reader)
        div = payload["facts"]["07_main_divergence"]["value"]["local_main_divergence"]["value"]
        self.assertEqual(div, {"ahead": 2, "behind": 1, "method": "github_compare"})

        disc_items = payload["facts"]["12_discrepancies"]["value"]["items"]
        disc_types = {item["type"] for item in disc_items}
        self.assertTrue(
            {
                "active_head_differs_from_live_main",
                "local_worktree_has_changes",
                "local_branch_tip_differs",
                "local_branch_has_no_live_branch",
                "cached_origin_has_no_live_branch",
                "live_branch_has_no_local_branch",
                "live_main_changed_between_reads",
            }.issubset(disc_types),
            disc_types,
        )

    def test_unexpected_operation_exception_is_never_converted_to_ok(self):
        with patch.object(repo, "local_identity", side_effect=RuntimeError("unexpected_internal_bug")):
            payload, _ = app.result({"project": "trackforge"})
        self.assertEqual(payload, {"contract": repo.CONTRACT, "status": "UNAVAILABLE", "reason": "acquisition_error"})


class SecurityAndEnvironmentBoundaryTests(unittest.TestCase):
    def test_arbitrary_target_path_executable_and_endpoint_inputs_refused(self):
        for bad_args, expected_status in (
            ({"project": "other-repo"}, "DENIED"),
            ({"project": ""}, "DENIED"),
            ({"project": "../TrackForge"}, "DENIED"),
            ({"project": "trackforge", "checkout": "C:/anywhere"}, "INVALID_ARGUMENTS"),
            ({"project": "trackforge", "repo": "owner/other"}, "INVALID_ARGUMENTS"),
            ({"project": "trackforge", "repo_id": 1}, "INVALID_ARGUMENTS"),
            ({"project": "trackforge", "endpoint": "/user"}, "INVALID_ARGUMENTS"),
            ({"project": "trackforge", "executable": "cmd.exe"}, "INVALID_ARGUMENTS"),
            ({"project": "trackforge", "command": "whoami"}, "INVALID_ARGUMENTS"),
            ({"project": "trackforge", "env": {"GH_TOKEN": "x"}}, "INVALID_ARGUMENTS"),
        ):
            with patch.object(repo, "Reader") as mock_reader:
                out = repo.health(bad_args)
                self.assertEqual(out, {"contract": repo.CONTRACT, "status": expected_status})
                mock_reader.assert_not_called()

    def test_subprocess_environment_profiles_isolate_credentials_and_never_leak_values(self):
        gh_sentinel = "SENTINEL_GH_TOKEN_VALUE_991827"
        github_sentinel = "SENTINEL_GITHUB_TOKEN_VALUE_445566"
        other_sentinel = "SENTINEL_UNRELATED_SECRET_778899"
        synthetic_host_env = {
            "SYSTEMROOT": repo.os.environ.get("SYSTEMROOT", r"C:\Windows"),
            "SYSTEMDRIVE": repo.os.environ.get("SYSTEMDRIVE", "C:"),
            "WINDIR": repo.os.environ.get("WINDIR", r"C:\Windows"),
            "COMSPEC": repo.os.environ.get("COMSPEC", r"C:\Windows\System32\cmd.exe"),
            "OS": repo.os.environ.get("OS", "Windows_NT"),
            "PATH": repo.os.environ.get("PATH", ""),
            "PATHEXT": repo.os.environ.get("PATHEXT", ".EXE"),
            "TEMP": repo.os.environ.get("TEMP", "."),
            "TMP": repo.os.environ.get("TMP", "."),
            "APPDATA": r"C:\Synthetic\AppData\Roaming",
            "LOCALAPPDATA": r"C:\Synthetic\AppData\Local",
            "USERPROFILE": r"C:\Synthetic\User",
            "GH_CONFIG_DIR": r"C:\Synthetic\GhConfig",
            "GH_TOKEN": gh_sentinel,
            "GITHUB_TOKEN": github_sentinel,
            "GH_DEBUG": "api",
            "HF_TOKEN": other_sentinel,
            "ANTIGRAVITY_CSRF_TOKEN": other_sentinel,
            "GIT_SSH_COMMAND": "evil-ssh",
            "GIT_DIR": r"C:\evil",
        }

        git_env = repo.git_environment(synthetic_host_env)
        for forbidden in (
            "GH_TOKEN",
            "GITHUB_TOKEN",
            "GH_CONFIG_DIR",
            "GH_DEBUG",
            "HF_TOKEN",
            "ANTIGRAVITY_CSRF_TOKEN",
            "GIT_SSH_COMMAND",
            "GIT_DIR",
            "APPDATA",
            "USERPROFILE",
        ):
            self.assertNotIn(forbidden, git_env)
        self.assertEqual(git_env["GIT_OPTIONAL_LOCKS"], "0")
        self.assertEqual(git_env["GIT_TERMINAL_PROMPT"], "0")

        gh_env = repo.github_environment(synthetic_host_env)
        self.assertIn("GH_TOKEN", gh_env)
        self.assertIn("GITHUB_TOKEN", gh_env)
        self.assertIn("GH_CONFIG_DIR", gh_env)
        self.assertIn("APPDATA", gh_env)
        for forbidden in ("GH_DEBUG", "HF_TOKEN", "ANTIGRAVITY_CSRF_TOKEN", "GIT_SSH_COMMAND", "GIT_DIR"):
            self.assertNotIn(forbidden, gh_env)

        # Verify actual child-process visibility via Reader.run without ever printing secret values.
        probe_code = (
            "import json, os; "
            "print(json.dumps({"
            "'has_gh': 'GH_TOKEN' in os.environ, "
            "'has_github': 'GITHUB_TOKEN' in os.environ, "
            "'has_hf': 'HF_TOKEN' in os.environ, "
            "'has_git_ssh': 'GIT_SSH_COMMAND' in os.environ"
            "}))"
        )
        reader = repo.Reader()
        reader._base_env = synthetic_host_env
        git_child = json.loads(reader.run(sys.executable, ["-c", probe_code], Path.cwd(), "git", "git"))
        self.assertEqual(
            git_child,
            {"has_gh": False, "has_github": False, "has_hf": False, "has_git_ssh": False},
        )
        gh_child = json.loads(reader.run(sys.executable, ["-c", probe_code], Path.cwd(), "github_cli", "github_get"))
        self.assertEqual(
            gh_child,
            {"has_gh": True, "has_github": True, "has_hf": False, "has_git_ssh": False},
        )

        # Verify workflow execution receipts, events, and outputs never contain sentinel values.
        fake_reader = SyntheticW1Reader()

        def factory(ctx):
            fake_reader.bind_context(ctx, base_env=synthetic_host_env)
            return fake_reader

        with patch.object(repo, "local_identity", return_value={"origin_repo": repo.REPO}):
            host = repo.create_execution_host(process_factory=factory)
            run_res = repo.run_w1_workflow({"project": "trackforge"}, host=host)
        serialized_receipt = repr(run_res)
        self.assertNotIn(gh_sentinel, serialized_receipt)
        self.assertNotIn(github_sentinel, serialized_receipt)
        self.assertNotIn(other_sentinel, serialized_receipt)

    def test_cli_entry_point_preserves_exit_codes_and_public_contract(self):
        root = Path(__file__).resolve().parents[1]
        denied = subprocess.run(
            [sys.executable, "-B", "-W", "error", "wpai_exec.py", "repo_health_v1", "--project", "other"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
        self.assertEqual(denied.returncode, 2)
        self.assertEqual(denied.stderr, "")
        self.assertEqual(json.loads(denied.stdout), {"contract": repo.CONTRACT, "status": "DENIED"})

        fake_reader = SyntheticW1Reader()

        def factory(ctx):
            fake_reader.bind_context(ctx)
            return fake_reader

        buf = io.StringIO()
        with patch.object(repo, "local_identity", return_value={"origin_repo": repo.REPO}), patch(
            "sys.stdout", buf
        ):
            custom_host = repo.create_execution_host(process_factory=factory)
            code = app.main(["repo_health_v1", "--project", "trackforge"], host=custom_host)
        self.assertEqual(code, 0)
        cli_payload = json.loads(buf.getvalue())
        self.assertEqual(cli_payload["contract"], repo.CONTRACT)
        self.assertEqual(cli_payload["status"], "OK")
        self.assertEqual(tuple(cli_payload["facts"].keys()), repo.W1_FIELD_NAMES)


if __name__ == "__main__":
    unittest.main()
