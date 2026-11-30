"""W1 repository health operations, static workflow DAG, process profiles, and facade."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
from typing import Any
from urllib.parse import quote, urlencode

from execution_contracts import (
    OperationDescriptor,
    OperationRegistry,
    ResourceBounds,
)
from execution_core import (
    AllOf,
    DependencySpec,
    ExecutionContext,
    ExecutionHost,
    FieldEquals,
    FieldNotEquals,
    FieldPresent,
    LiteralInput,
    PrerequisiteUnavailableError,
    STEP_DISPOSITION_SCHEMA,
    StepDispositionRef,
    StepOutputRef,
    WorkflowBudget,
    WorkflowDefinition,
    WorkflowInputRef,
    WorkflowRunResult,
    WorkflowStep,
)


CONTRACT = "wpai.repo_health.v1"
WORKFLOW_ID = "wpai.w1.repo_health"
WORKFLOW_VERSION = "1.0.0"
OPERATION_VERSION = "1.0.0"
PROJECT = "trackforge"
CHECKOUT = Path("C:/WPAI/Software/TrackForge")
REPO = "MrWizard94-Compile/TrackForge"
REPO_ID = 1351477573
REF_LIMIT = 32
PAGE = 10
MAX_CAPTURE = 512 * 1024
MAX_REPORT_BYTES = 96 * 1024
COMMAND_SECONDS = 4
OPERATION_SECONDS = 24
MAX_ACTIVE_STEPS = 6
FAILURES = {"failure", "timed_out", "startup_failure", "action_required", "cancelled", "stale"}
DIRECT_CAUSES = {"timed_out", "startup_failure", "action_required", "cancelled", "stale"}
SHA = re.compile(r"[a-f0-9]{40}\Z")
SHA_PATTERN = r"[a-f0-9]{40}\Z"
TERMINAL_SEQUENCE = re.compile(
    r"(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]|"
    r"(?:\x1b\]|\x9d)[^\x07\x1b\x9c]*(?:\x07|\x1b\\|\x9c|$)"
)
LINE_SPACING = str.maketrans({char: " " for char in "\t\r\n\u2028\u2029"})

# Reviewed minimal environment allowlists per child executable class (Section 7 / Roadmap 3.5).
GIT_ALLOWED_ENV_KEYS = frozenset({
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "COMSPEC",
    "OS",
    "PATH",
    "PATHEXT",
    "TEMP",
    "TMP",
    "TMPDIR",
})

GITHUB_CLI_ALLOWED_ENV_KEYS = frozenset({
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "COMSPEC",
    "OS",
    "PATH",
    "PATHEXT",
    "TEMP",
    "TMP",
    "TMPDIR",
    "APPDATA",
    "LOCALAPPDATA",
    "USERPROFILE",
    "HOMEDRIVE",
    "HOMEPATH",
    "HOME",
    "USER",
    "LOGNAME",
    "USERNAME",
    "USERDOMAIN",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "GH_CONFIG_DIR",
    "GH_TOKEN",
    "GITHUB_TOKEN",
})

W1_FIELD_NAMES = (
    "01_identity",
    "02_local_head",
    "03_remote_main",
    "04_working_tree",
    "05_change_counts",
    "06_branch_inventory",
    "07_main_divergence",
    "08_recent_commits",
    "09_open_pull_requests",
    "10_applicable_actions",
    "11_failed_checks",
    "12_discrepancies",
)


class Unavailable(Exception):
    """A bounded acquisition failed with a shareable reason."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def display_text(value: str) -> str:
    value = TERMINAL_SEQUENCE.sub("", value).translate(LINE_SPACING)
    return "".join(char for char in value if char.isprintable())


def display_facts(value: Any) -> Any:
    # Keep real identifiers for comparisons and GitHub lookups. Normalize only the report projection.
    if isinstance(value, dict):
        return {key: display_facts(item) for key, item in value.items()}
    if isinstance(value, list):
        return [display_facts(item) for item in value]
    if isinstance(value, str):
        return display_text(value)
    return value


def checked_sha(value: Any) -> str:
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise Unavailable("invalid_sha")
    return value


def _select_allowed_env(allowed_upper: frozenset[str], base_env: dict[str, str] | None = None) -> dict[str, str]:
    source = os.environ if base_env is None else base_env
    selected: dict[str, str] = {}
    for key, value in source.items():
        if isinstance(key, str) and isinstance(value, str) and key.upper() in allowed_upper:
            selected[key] = value
    return selected


def minimal_process_environment(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Minimal OS-only child environment without Git or GitHub credentials."""
    return _select_allowed_env(GIT_ALLOWED_ENV_KEYS, base_env)


def git_environment(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Named environment profile for read-only local Git child processes."""
    env = _select_allowed_env(GIT_ALLOWED_ENV_KEYS, base_env)
    env.update(
        GIT_OPTIONAL_LOCKS="0",
        GIT_TERMINAL_PROMPT="0",
        GIT_NO_LAZY_FETCH="1",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        LC_ALL="C",
    )
    return env


def github_environment(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Named environment profile for read-only GitHub CLI child processes."""
    env = _select_allowed_env(GITHUB_CLI_ALLOWED_ENV_KEYS, base_env)
    env.pop("GH_DEBUG", None)
    for key in list(env):
        if key.upper() == "GH_DEBUG":
            del env[key]
    env.update(
        GH_PROMPT_DISABLED="1",
        GH_NO_UPDATE_NOTIFIER="1",
        GH_NO_EXTENSION_UPDATE_NOTIFIER="1",
        GH_PAGER="",
        NO_COLOR="1",
    )
    return env


ENV_PROFILES = {
    "minimal": minimal_process_environment,
    "git": git_environment,
    "github_cli": github_environment,
}


class Reader:
    """Host-mediated bounded subprocess service bound to the shared execution context."""

    def __init__(self, cancellation: threading.Event | None = None):
        self._context: ExecutionContext | None = None
        self._clock = time.monotonic
        self._base_env: dict[str, str] | None = None
        self.started = self._clock()
        self.deadline = self.started + OPERATION_SECONDS
        self.cancellation = cancellation or threading.Event()
        self.events: list[str] = []
        self.lock = threading.Lock()
        self.git_exe = shutil.which("git")
        self.gh_exe = shutil.which("gh")

    def bind_context(self, context: ExecutionContext, *, base_env: dict[str, str] | None = None) -> "Reader":
        """Bind this Reader to the single shared ExecutionContext deadline, cancellation, and tracker."""
        self._context = context
        self._clock = context.clock
        self._base_env = base_env
        self.started = context.started_monotonic
        self.deadline = context.deadline_monotonic
        return self

    def _is_cancelled(self) -> bool:
        if self.cancellation.is_set():
            return True
        return self._context is not None and self._context.is_cancelled()

    def _wait_cancelled(self, delay: float) -> bool:
        if self._is_cancelled():
            return True
        if self._context is not None:
            if self.cancellation.wait(0.0):
                self._context.signal_cancel("caller_cancelled")
                return True
            return self._context.wait_cancelled(delay)
        return self.cancellation.wait(delay)

    def _resolve_environment(self, env: str | dict[str, str] | None) -> dict[str, str]:
        if env is None:
            return minimal_process_environment(self._base_env)
        if isinstance(env, str):
            builder = ENV_PROFILES.get(env)
            if builder is None:
                raise ValueError(f"Unknown subprocess environment profile: {env!r}")
            return builder(self._base_env)
        if isinstance(env, dict):
            return dict(env)
        raise TypeError("Subprocess environment must be a profile name, dict, or None")

    def run(self, executable, arguments, cwd, env, kind, *, empty_code=None, input_bytes=None):
        if not executable or not Path(executable).is_absolute():
            raise Unavailable(f"{kind}_unavailable")
        start = float(self._clock())
        cmd_cap = COMMAND_SECONDS
        capture_cap = MAX_CAPTURE
        if self._context is not None:
            cmd_cap = min(cmd_cap, self._context.budget.command_deadline_seconds)
            capture_cap = min(capture_cap, self._context.budget.max_capture_bytes)
        timeout = min(cmd_cap, self.deadline - start)
        if self._is_cancelled():
            raise Unavailable("request_cancelled")
        if timeout <= 0:
            raise Unavailable("operation_deadline")

        resolved_env = self._resolve_environment(env)
        with self.lock:
            self.events.append(kind)
        if self._context is not None:
            try:
                self._context.process_tracker.reserve_launch(
                    kind,
                    max_launches=self._context.budget.max_subprocesses,
                )
            except RuntimeError as exc:
                raise Unavailable("process_budget_exceeded") from exc

        try:
            process = subprocess.Popen(
                [executable, *arguments],
                cwd=cwd,
                env=resolved_env,
                stdin=subprocess.PIPE if input_bytes is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            raise Unavailable(f"{kind}_launch_error") from exc

        step_id = self._context.current_step_id if self._context is not None else None
        if self._context is not None and step_id is not None:
            self._context.process_tracker.mark_started(step_id)

        data = bytearray()
        problems: list[str] = []

        def drain() -> None:
            try:
                while chunk := process.stdout.read1(16 * 1024):
                    if len(data) + len(chunk) > capture_cap:
                        problems.append("capture_limit")
                        process.kill()
                        return
                    data.extend(chunk)
            except OSError:
                problems.append("capture_error")

        output = threading.Thread(target=drain, name=f"sef-drain-{kind}", daemon=True)
        output.start()
        writer = None
        if input_bytes is not None:
            def supply() -> None:
                try:
                    with process.stdin:
                        process.stdin.write(input_bytes)
                except OSError:
                    problems.append("input_pipe_error")

            writer = threading.Thread(target=supply, name=f"sef-stdin-{kind}", daemon=True)
            writer.start()
        try:
            while process.poll() is None:
                delay = start + timeout - float(self._clock())
                if delay <= 0:
                    if float(self._clock()) >= self.deadline:
                        raise Unavailable("operation_deadline")
                    raise Unavailable(f"{kind}_timeout")
                if self._wait_cancelled(min(delay, 0.025)):
                    raise Unavailable("request_cancelled")
        finally:
            terminated_cleanly = True
            try:
                if process.poll() is None:
                    process.kill()
                    try:
                        process.wait(timeout=2.0)
                    except subprocess.TimeoutExpired:
                        terminated_cleanly = False
                output.join(timeout=2.0)
                if output.is_alive():
                    terminated_cleanly = False
                if writer is not None:
                    writer.join(timeout=2.0)
                    if writer.is_alive():
                        terminated_cleanly = False
                if terminated_cleanly and process.stdout is not None:
                    process.stdout.close()
            finally:
                if self._context is not None and step_id is not None:
                    self._context.process_tracker.mark_terminated(step_id, verified=terminated_cleanly)

        if problems:
            raise Unavailable(problems[0])
        if empty_code is not None and process.returncode == empty_code and not data:
            return b""
        if process.returncode:
            raise Unavailable(f"{kind}_exit_{process.returncode}")
        return bytes(data)

    def git(self, *args, config=(), empty_code=None, input_bytes=None):
        return self.run(
            self.git_exe,
            ["--no-pager", "-c", "core.fsmonitor=false", *config, *args],
            CHECKOUT,
            "git",
            "git",
            empty_code=empty_code,
            input_bytes=input_bytes,
        )

    def github(self, endpoint, *, query=None, jq):
        url = f"/repos/{REPO}{endpoint}"
        if query:
            url = f"{url}?{urlencode(query)}"
        data = self.run(
            self.gh_exe,
            ["api", "--hostname", "github.com", "--method", "GET", "--jq", jq, url],
            Path(__file__).resolve().parent,
            "github_cli",
            "github_get",
        )
        return json.loads(data)


def fact(source, target, value=None, *, reason=None, status=None, now_fn=utc_now):
    if status is None:
        status = "unavailable" if reason else "observed"
    result = {"status": status, "source": source, "target": target, "observed_at": now_fn()}
    if status != "unavailable":
        result["value"] = value
    if reason:
        result["reason"] = reason
    return result


def observe(source, target, collect, *, now_fn=utc_now):
    try:
        value = collect()
        return fact(
            source,
            target,
            value,
            status="partial" if isinstance(value, dict) and value.get("truncated") else None,
            now_fn=now_fn,
        )
    except Unavailable as exc:
        return fact(source, target, reason=str(exc), now_fn=now_fn)
    except (KeyError, TypeError, IndexError, ValueError, UnicodeError):
        return fact(source, target, reason="unexpected_source_response", now_fn=now_fn)


def decoded(command: bytes) -> str:
    return command.decode("utf-8", errors="surrogateescape")


def local_identity(reader):
    if not CHECKOUT.is_dir():
        raise Unavailable("checkout_missing")
    root = CHECKOUT.resolve()
    if root != CHECKOUT.absolute():
        raise Unavailable("checkout_relocated")
    paths = decoded(
        reader.git(
            "rev-parse",
            "--show-toplevel",
            "--absolute-git-dir",
            "--path-format=absolute",
            "--git-common-dir",
        )
    ).splitlines()
    if (
        len(paths) != 3
        or Path(paths[0]).resolve() != root
        or any(not Path(path).resolve().is_relative_to(root) for path in paths[1:])
    ):
        raise Unavailable("checkout_identity_mismatch")
    origins = decoded(
        reader.git("config", "--local", "--no-includes", "--get-all", "remote.origin.url", empty_code=1)
    ).splitlines()
    allowed = {
        f"https://github.com/{REPO}",
        f"git@github.com:{REPO}",
        f"ssh://git@github.com/{REPO}",
    }
    if len(origins) != 1 or origins[0].removesuffix(".git").lower() not in {url.lower() for url in allowed}:
        raise Unavailable("checkout_origin_mismatch")
    return {"origin_repo": REPO}


def remote_identity(reader):
    value = reader.github("", jq="{id, full_name, default_branch, private}")
    if value["id"] != REPO_ID or value["full_name"].lower() != REPO.lower() or value["private"] is not True:
        raise Unavailable("remote_repository_identity_mismatch")
    return value


def local_head(reader):
    sha = checked_sha(decoded(reader.git("rev-parse", "--verify", "HEAD")).strip())
    branch = decoded(reader.git("symbolic-ref", "--quiet", "--short", "HEAD", empty_code=1)).rstrip("\r\n")
    return {"branch": branch or None, "sha": sha}


def count_status(raw):
    counts = {"staged": 0, "unstaged": 0, "untracked": 0, "conflicted": 0}
    records = iter(raw.split(b"\0"))
    for record in records:
        if not record:
            continue
        tag = record[:2]
        if tag in (b"1 ", b"2 ", b"u ") and len(record) > 4:
            counts["staged"] += record[2:3] != b"."
            counts["unstaged"] += record[3:4] != b"."
            counts["conflicted"] += tag == b"u "
            if tag == b"2 " and not next(records, b""):
                raise Unavailable("unexpected_status_record")
        elif tag == b"? ":
            counts["untracked"] += 1
        else:
            raise Unavailable("unexpected_status_record")
    return counts


def worktree(reader):
    tracked = reader.git("ls-files", "--cached", "--stage", "-z")
    if any(entry.startswith(b"160000 ") for entry in tracked.split(b"\0")):
        raise Unavailable("submodule_worktree_not_inspected")
    # Probe attributes with Git's indexed paths. No paths or file content leave the operation.
    paths = {entry.split(b"\t", 1)[1]: None for entry in tracked.split(b"\0") if entry}
    settings = decoded(
        reader.git("config", "--name-only", "--get-regexp", r"^filter\..*\.(clean|process|required)$", empty_code=1)
    )
    filters = {name.rsplit(".", 1)[0] for name in settings.splitlines()}
    if any(not re.fullmatch(r"filter\.[A-Za-z0-9_.-]+", name) for name in filters):
        raise Unavailable("unexpected_filter_configuration")
    overrides = [
        item
        for name in sorted(filters)
        for setting in ("clean=", "process=", "required=false")
        for item in ("-c", f"{name}.{setting}")
    ]
    if paths:
        attr_data = reader.git("check-attr", "-z", "--stdin", "filter", input_bytes=b"\0".join(paths) + b"\0")
        attrs = attr_data.split(b"\0")
        if len(attrs) != len(paths) * 3 + 1 or any(value not in (b"unspecified", b"unset") for value in attrs[2::3]):
            raise Unavailable("configured_clean_filter_not_executed")
    raw = reader.git(
        "status", "--porcelain=v2", "-z", "--untracked-files=all", "--ignore-submodules=all", config=overrides
    )
    return count_status(raw)


def local_inventory(reader):
    data = reader.git(
        "for-each-ref",
        f"--count={REF_LIMIT + 1}",
        "--sort=refname",
        "--format=%(refname)%09%(objectname)%09%(symref)",
        "refs/heads",
        "refs/remotes",
    )
    refs = []
    for row in decoded(data).rstrip("\r\n").split("\n") if data else ():
        name, sha, symref = row.split("\t")
        refs.append({"name": name, "sha": checked_sha(sha), "symbolic_target": symref or None})
    return {"items": refs[:REF_LIMIT], "truncated": len(refs) > REF_LIMIT}


def remote_inventory(reader):
    rows = reader.github("/branches", query={"per_page": REF_LIMIT + 1}, jq="map({name, sha: .commit.sha})")
    for row in rows:
        checked_sha(row["sha"])
    return {"items": rows[:REF_LIMIT], "truncated": len(rows) > REF_LIMIT}


def remote_ref(reader, name):
    return checked_sha(reader.github(f"/git/ref/heads/{quote(name, safe='')}", jq=".object.sha | tojson"))


def divergence(reader, local, remote):
    checked_sha(local)
    checked_sha(remote)
    if local == remote:
        return {"ahead": 0, "behind": 0, "method": "equal_shas"}
    if reader.git("rev-parse", "--is-shallow-repository").strip() != b"true":
        try:
            counts = reader.git("rev-list", "--left-right", "--count", f"{remote}...{local}")
            behind, ahead = map(int, counts.split())
            return {"ahead": ahead, "behind": behind, "method": "local_object_graph"}
        except Unavailable:
            pass
    result = reader.github(
        f"/compare/{remote}...{local}",
        query={"per_page": 1},
        jq="{ahead: .ahead_by, behind: .behind_by}",
    )
    return {**result, "method": "github_compare"}


def local_commits(reader, sha):
    rows = decoded(reader.git("log", "-5", "--no-show-signature", "--format=%H%x09%cI%x09%s", sha, "--"))
    commits = []
    for row in rows.rstrip("\r\n").split("\n") if rows else ():
        commit, date, subject = row.split("\t", 2)
        commits.append({"sha": checked_sha(commit), "date": date, "subject": display_text(subject)[:112]})
    return commits


def remote_commits(reader, sha):
    rows = reader.github(
        "/commits",
        query={"sha": sha, "per_page": 5},
        jq='map({sha, date: .commit.committer.date, subject: (.commit.message | split("\n")[0])})',
    )
    return [
        {
            "sha": checked_sha(row["sha"]),
            "date": row["date"],
            "subject": display_text(row["subject"])[:112] if isinstance(row["subject"], str) else None,
        }
        for row in rows
    ]


def pulls(reader):
    rows = reader.github(
        "/pulls",
        query={"state": "open", "per_page": PAGE + 1},
        jq="map({number, draft, destination: .base.ref, head_sha: .head.sha})",
    )
    return {"items": rows[:PAGE], "truncated": len(rows) > PAGE}


def collection(reader, endpoint, key, fields, **query):
    response = reader.github(
        endpoint,
        query={"per_page": PAGE + 1, **query},
        jq=f"{{total: .total_count, items: (.{key} | map({fields}))}}",
    )
    items = response["items"]
    return {
        "items": items[:PAGE],
        "total": response["total"],
        "truncated": max(response["total"], len(items)) > PAGE,
    }


def workflows(reader):
    return collection(reader, "/actions/workflows", "workflows", "{id, name: (.name | .[0:96]), state}")


def runs(reader, branch):
    return collection(
        reader,
        "/actions/runs",
        "workflow_runs",
        "{id, name: (.name | .[0:96]), head_sha, status, conclusion, event, created_at}",
        branch=branch,
    )


def checks(reader, sha):
    return collection(
        reader,
        f"/commits/{sha}/check-runs",
        "check_runs",
        "{id, name: (.name | .[0:96]), status, conclusion}",
        filter="latest",
    )


def statuses(reader, sha):
    rows = reader.github(
        f"/commits/{sha}/status",
        query={"per_page": PAGE + 1},
        jq="{total: .total_count, items: (.statuses | map({context: (.context | .[0:96]), state}))}",
    )
    return {
        "items": rows["items"][:PAGE],
        "total": rows["total"],
        "truncated": max(rows["total"], len(rows["items"])) > PAGE,
    }


def jobs(reader, run_id):
    return collection(
        reader,
        f"/actions/runs/{int(run_id)}/jobs",
        "jobs",
        '{id, conclusion, name: (.name | .[0:96]), failed_steps: '
        '([.steps[]? | select(.conclusion != "success" and .conclusion != "skipped") '
        '| {number, name: (.name | .[0:96]), conclusion}] | .[0:5])}',
    )


def annotate_failure(item, evidence):
    reason = item.get("conclusion", item.get("state"))
    detail = {"status": "unavailable", "reason": "provider_did_not_establish_root_cause"}
    if reason in DIRECT_CAUSES:
        detail = {"status": "observed", "provider_conclusion": reason}
    return {"evidence": evidence, "item": item, "cause": detail}


def select_failed_run_ids(applicable: dict[str, dict[str, Any]]) -> tuple[list[int], list[str]]:
    """Select up to three failed workflow run IDs in deterministic order and list capped IDs."""
    selected: list[int] = []
    seen: set[int] = set()
    overflow: list[str] = []
    for name, record in applicable.items():
        value = record.get("value")
        if value is None:
            continue
        for item in value["items"]:
            state = item.get("conclusion", item.get("state"))
            if state not in FAILURES and state != "error":
                continue
            if name.startswith("runs_"):
                run_id = int(item["id"])
                if run_id not in seen:
                    if len(selected) < 3:
                        selected.append(run_id)
                        seen.add(run_id)
                    else:
                        overflow.append(f"jobs:{run_id}")
    return selected, overflow


def project_failed_checks(
    applicable: dict[str, dict[str, Any]],
    job_findings: dict[int, dict[str, Any]],
    *,
    now_fn=utc_now,
) -> dict[str, Any]:
    """Assemble field `11_failed_checks` from collected CI facts and scheduler-supplied job facts."""
    failures = []
    incomplete = []
    selected_ids, overflow_incomplete = select_failed_run_ids(applicable)
    incomplete.extend(overflow_incomplete)
    targets = list(applicable)
    for name, record in applicable.items():
        value = record.get("value")
        if value is None or value["truncated"]:
            incomplete.append(name)
        if value is None:
            continue
        for item in value["items"]:
            state = item.get("conclusion", item.get("state"))
            if state not in FAILURES and state != "error":
                continue
            failures.append(annotate_failure(item, name))
    for failure in failures:
        evidence = failure["evidence"]
        if evidence.startswith("runs_"):
            run_id = int(failure["item"]["id"])
            if run_id in selected_ids:
                scopes = job_findings.get(run_id)
                if scopes is not None:
                    failure["job_evidence"] = scopes
                    if scopes["status"] != "observed" or scopes["value"]["truncated"]:
                        incomplete.append(f"jobs:{scopes['target']}")
                else:
                    incomplete.append(f"jobs:{run_id}")
    if not any("value" in record for record in applicable.values()):
        return fact("github_ci", targets, reason="applicable_ci_unavailable", now_fn=now_fn)
    if len(failures) > 12:
        incomplete.append("failure_detail_limit")
    return fact(
        "github_ci",
        targets,
        {"items": failures[:12], "incomplete": sorted(set(incomplete))},
        status="partial" if incomplete else "observed",
        now_fn=now_fn,
    )


def failed_results(reader, applicable):
    """Compatibility helper evaluating <=3 job lookups sequentially without nested pools."""
    selected_ids, _ = select_failed_run_ids(applicable)
    findings = {
        run_id: observe("github_actions_jobs", run_id, lambda rid=run_id: jobs(reader, rid))
        for run_id in selected_ids
    }
    return project_failed_checks(applicable, findings)


def unavailable(source, target, prerequisite, *, now_fn=utc_now):
    return fact(source, target, reason=f"{prerequisite}_unavailable", now_fn=now_fn)


def combined(source, target, parts, *, now_fn=utc_now):
    observed = sum(part["status"] == "observed" for part in parts.values())
    if not any("value" in part for part in parts.values()):
        return fact(
            source,
            target,
            reason="no_sources_available",
            status="partial" if parts else "unavailable",
            value=parts,
            now_fn=now_fn,
        )
    return fact(source, target, parts, status="observed" if observed == len(parts) else "partial", now_fn=now_fn)


def discrepancies(head, main, local_refs, live_refs, working, *, now_fn=utc_now):
    result = []
    compared = []
    if head and main:
        compared.append("active_head_vs_live_main")
        if head["sha"] != main:
            result.append({"type": "active_head_differs_from_live_main", "branch": head["branch"]})
    if working is not None:
        compared.append("worktree_vs_index_and_head")
        if any(working.values()):
            result.append({"type": "local_worktree_has_changes", "counts": working})
    if local_refs is not None and live_refs is not None:
        compared.append("local_refs_vs_live_branches")
        live = {item["name"]: item["sha"] for item in live_refs["items"]}
        if main:
            live["main"] = main
        for ref in local_refs["items"]:
            name = ref["name"]
            if ref["symbolic_target"]:
                continue
            for prefix, classification in (
                ("refs/remotes/origin/", "cached_origin"),
                ("refs/heads/", "local_branch"),
            ):
                if name.startswith(prefix):
                    branch = name.removeprefix(prefix)
                    current = live.get(branch)
                    if current and current != ref["sha"]:
                        result.append(
                            {
                                "type": f"{classification}_tip_differs",
                                "branch": branch,
                                "local_sha": ref["sha"],
                                "live_sha": current,
                            }
                        )
                    elif not current and not live_refs["truncated"]:
                        result.append({"type": f"{classification}_has_no_live_branch", "branch": branch})
        local_heads = {
            item["name"].removeprefix("refs/heads/")
            for item in local_refs["items"]
            if item["name"].startswith("refs/heads/")
        }
        if not local_refs["truncated"]:
            result.extend(
                {"type": "live_branch_has_no_local_branch", "branch": branch}
                for branch in live
                if branch not in local_heads
            )
        if local_refs["truncated"] or live_refs["truncated"]:
            compared.remove("local_refs_vs_live_branches")
            compared.append("bounded_ref_samples")
        listed_main = next((item["sha"] for item in live_refs["items"] if item["name"] == "main"), None)
        if listed_main and main and listed_main != main:
            result.append(
                {
                    "type": "live_main_changed_between_reads",
                    "listed_sha": listed_main,
                    "direct_sha": main,
                }
            )
    status = "observed" if len(compared) == 3 and "bounded_ref_samples" not in compared else "partial"
    if not compared:
        return fact("git_and_github_cross_check", REPO, reason="comparison_inputs_unavailable", now_fn=now_fn)
    return fact(
        "git_and_github_cross_check",
        REPO,
        {"checks": compared, "items": result[:32], "truncated": len(result) > 32},
        status="partial" if len(result) > 32 else status,
        now_fn=now_fn,
    )


# ---------------------------------------------------------------------------
# Closed JSON Schemas for W1 Built-In Operations and Workflow
# ---------------------------------------------------------------------------

FACT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["status", "source", "target", "observed_at"],
    "properties": {
        "status": {"type": "string", "enum": ["observed", "partial", "unavailable"]},
        "source": {"type": "string", "minLength": 1, "maxLength": 128},
        "target": {
            "anyOf": [
                {"type": "string", "minLength": 1, "maxLength": 256},
                {"type": "integer"},
                {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1, "maxLength": 256},
                    "maxItems": 16,
                },
            ]
        },
        "observed_at": {"type": "string", "minLength": 1, "maxLength": 64},
        "value": {"type": "json_value"},
        "reason": {"type": "string", "minLength": 1, "maxLength": 128},
    },
}

FACT_ENVELOPE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["fact"],
    "properties": {"fact": FACT_SCHEMA},
}

COUNTS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["staged", "unstaged", "untracked", "conflicted"],
    "properties": {
        "staged": {"type": "integer", "minimum": 0},
        "unstaged": {"type": "integer", "minimum": 0},
        "untracked": {"type": "integer", "minimum": 0},
        "conflicted": {"type": "integer", "minimum": 0},
    },
}

W1_FACTS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": list(W1_FIELD_NAMES),
    "properties": {field_name: FACT_SCHEMA for field_name in W1_FIELD_NAMES},
}

W1_WORKFLOW_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["project"],
    "properties": {"project": {"type": "string", "maxLength": 1024}},
}

W1_WORKFLOW_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["facts"],
    "properties": {"facts": W1_FACTS_SCHEMA},
}


def _run_prerequisite(source: str, target: Any, collect, *, now_fn) -> Any:
    try:
        return collect()
    except Unavailable as exc:
        reason = str(exc)
        raise PrerequisiteUnavailableError(
            reason,
            evidence={"fact": fact(source, target, reason=reason, now_fn=now_fn)},
        ) from exc
    except (KeyError, TypeError, IndexError, ValueError, UnicodeError) as exc:
        raise PrerequisiteUnavailableError(
            "unexpected_source_response",
            evidence={"fact": fact(source, target, reason="unexpected_source_response", now_fn=now_fn)},
        ) from exc


# ---------------------------------------------------------------------------
# Registered W1 Operation Handlers
# ---------------------------------------------------------------------------

def _op_local_identity(ctx: ExecutionContext, _inputs: dict[str, Any]) -> dict[str, Any]:
    value = _run_prerequisite("git_origin", PROJECT, lambda: local_identity(ctx.process), now_fn=ctx.now_utc)
    origin = value.get("origin_repo", REPO) if isinstance(value, dict) else REPO
    return {
        "fact": fact("git_origin", PROJECT, value, now_fn=ctx.now_utc),
        "origin_repo": origin,
    }


def _op_remote_identity(ctx: ExecutionContext, _inputs: dict[str, Any]) -> dict[str, Any]:
    value = _run_prerequisite("github_repository", REPO, lambda: remote_identity(ctx.process), now_fn=ctx.now_utc)
    return {
        "fact": fact("github_repository", REPO, value, now_fn=ctx.now_utc),
        "repo_id": int(value["id"]),
        "full_name": REPO,
    }


def _op_local_head(ctx: ExecutionContext, _inputs: dict[str, Any]) -> dict[str, Any]:
    value = _run_prerequisite("git_head", PROJECT, lambda: local_head(ctx.process), now_fn=ctx.now_utc)
    return {
        "fact": fact("git_head", PROJECT, value, now_fn=ctx.now_utc),
        "sha": value["sha"],
        "branch": value["branch"],
    }


def _op_local_worktree(ctx: ExecutionContext, _inputs: dict[str, Any]) -> dict[str, Any]:
    observed = observe("git_status_porcelain_v2", PROJECT, lambda: worktree(ctx.process), now_fn=ctx.now_utc)
    return {"fact": observed, "counts": observed.get("value")}


def _op_local_branch_inventory(ctx: ExecutionContext, _inputs: dict[str, Any]) -> dict[str, Any]:
    return {
        "fact": observe(
            "git_local_and_cached_remote_refs",
            PROJECT,
            lambda: local_inventory(ctx.process),
            now_fn=ctx.now_utc,
        )
    }


def _op_local_ref_sha(ctx: ExecutionContext, inputs: dict[str, Any]) -> dict[str, Any]:
    ref_name = inputs["ref"]
    sha = _run_prerequisite(
        "git_local_ref",
        ref_name,
        lambda: checked_sha(decoded(ctx.process.git("rev-parse", "--verify", ref_name)).strip()),
        now_fn=ctx.now_utc,
    )
    return {"fact": fact("git_local_ref", ref_name, sha, now_fn=ctx.now_utc), "sha": sha}


def _op_local_recent_commits(ctx: ExecutionContext, inputs: dict[str, Any]) -> dict[str, Any]:
    sha = inputs["sha"]
    return {"fact": observe("git_log", sha, lambda: local_commits(ctx.process, sha), now_fn=ctx.now_utc)}


def _op_github_branch_ref(ctx: ExecutionContext, inputs: dict[str, Any]) -> dict[str, Any]:
    branch = inputs["branch"]
    target_label = inputs["target_label"]
    sha = _run_prerequisite(
        "github_live_ref",
        target_label,
        lambda: remote_ref(ctx.process, branch),
        now_fn=ctx.now_utc,
    )
    return {"fact": fact("github_live_ref", target_label, sha, now_fn=ctx.now_utc), "sha": sha}


def _op_github_branch_inventory(ctx: ExecutionContext, _inputs: dict[str, Any]) -> dict[str, Any]:
    observed = observe("github_live_branches", REPO, lambda: remote_inventory(ctx.process), now_fn=ctx.now_utc)
    val = observed.get("value")
    return {
        "fact": observed,
        "truncated": True if val is None else bool(val["truncated"]),
        "available": val is not None,
    }


def _op_github_open_pulls(ctx: ExecutionContext, _inputs: dict[str, Any]) -> dict[str, Any]:
    return {"fact": observe("github_open_pulls", REPO, lambda: pulls(ctx.process), now_fn=ctx.now_utc)}


def _op_github_workflows(ctx: ExecutionContext, _inputs: dict[str, Any]) -> dict[str, Any]:
    return {"fact": observe("github_actions_workflows", REPO, lambda: workflows(ctx.process), now_fn=ctx.now_utc)}


def _op_github_workflow_runs(ctx: ExecutionContext, inputs: dict[str, Any]) -> dict[str, Any]:
    branch = inputs["branch"]
    return {"fact": observe("github_actions_runs", branch, lambda: runs(ctx.process, branch), now_fn=ctx.now_utc)}


def _op_github_recent_commits(ctx: ExecutionContext, inputs: dict[str, Any]) -> dict[str, Any]:
    sha = inputs["sha"]
    return {"fact": observe("github_commits", sha, lambda: remote_commits(ctx.process, sha), now_fn=ctx.now_utc)}


def _op_github_check_runs(ctx: ExecutionContext, inputs: dict[str, Any]) -> dict[str, Any]:
    sha = inputs["sha"]
    return {"fact": observe("github_check_runs", sha, lambda: checks(ctx.process, sha), now_fn=ctx.now_utc)}


def _op_github_commit_statuses(ctx: ExecutionContext, inputs: dict[str, Any]) -> dict[str, Any]:
    sha = inputs["sha"]
    return {"fact": observe("github_commit_statuses", sha, lambda: statuses(ctx.process, sha), now_fn=ctx.now_utc)}


def _op_commit_divergence(ctx: ExecutionContext, inputs: dict[str, Any]) -> dict[str, Any]:
    local_sha = inputs["local_sha"]
    remote_sha = inputs["remote_sha"]
    return {
        "fact": observe(
            "git_or_github_commit_graph",
            [local_sha, remote_sha],
            lambda: divergence(ctx.process, local_sha, remote_sha),
            now_fn=ctx.now_utc,
        )
    }


def _op_resolve_active_branch_sha(_ctx: ExecutionContext, inputs: dict[str, Any]) -> dict[str, Any]:
    branch = inputs["branch"]
    live_refs_fact = inputs["live_refs_fact"]
    remote_active_disp = inputs["remote_active"]
    remote_main_sha = inputs["remote_main_sha"]

    live_items = (live_refs_fact.get("value") or {}).get("items", [])
    listed = next((row["sha"] for row in live_items if row["name"] == branch), None)
    if remote_active_disp["state"] == "SUCCEEDED" and remote_active_disp["output"] is not None:
        active = remote_active_disp["output"]["sha"]
    else:
        active = listed

    if remote_active_disp["state"] == "FAILED" and not active:
        raise PrerequisiteUnavailableError("active_remote_sha", evidence={"branch": branch})

    checkable = active if (active and active != remote_main_sha) else None
    return {"branch": branch, "active_sha": active, "checkable_sha": checkable}


def _op_plan_failed_run_jobs(_ctx: ExecutionContext, inputs: dict[str, Any]) -> dict[str, Any]:
    applicable: dict[str, dict[str, Any]] = {"runs_main": inputs["runs_main_fact"]}
    runs_active_disp = inputs["runs_active"]
    if runs_active_disp["state"] == "SUCCEEDED" and runs_active_disp["output"] is not None:
        applicable["runs_active"] = runs_active_disp["output"]["fact"]
    selected, _ = select_failed_run_ids(applicable)
    padded: list[int | None] = [*selected, None, None, None][:3]
    return {"run_id_0": padded[0], "run_id_1": padded[1], "run_id_2": padded[2]}


def _op_github_run_jobs(ctx: ExecutionContext, inputs: dict[str, Any]) -> dict[str, Any]:
    run_id = int(inputs["run_id"])
    return {
        "run_id": run_id,
        "fact": observe("github_actions_jobs", run_id, lambda: jobs(ctx.process, run_id), now_fn=ctx.now_utc),
    }


def _extract_fact_from_disposition(
    disp: dict[str, Any],
    *,
    blocked_source: str,
    blocked_target: Any,
    blocked_prerequisite: str,
    now_fn,
) -> dict[str, Any]:
    if disp["state"] == "SUCCEEDED" and disp["output"] is not None:
        return disp["output"]["fact"]
    if disp["state"] == "FAILED" and isinstance(disp.get("evidence"), dict) and "fact" in disp["evidence"]:
        return disp["evidence"]["fact"]
    return unavailable(blocked_source, blocked_target, blocked_prerequisite, now_fn=now_fn)


def _bound_w1_facts_size(facts: dict[str, Any], *, now_fn) -> dict[str, Any]:
    # Reserve 512 bytes for the outer wpai.repo_health.v1 envelope fields so the total report stays <= 96 KiB.
    envelope_probe = {
        "contract": CONTRACT,
        "status": "OK",
        "project": PROJECT,
        "opened_at": "2026-01-01T00:00:00.000Z",
        "closed_at": "2026-01-01T00:00:00.000Z",
        "facts": facts,
        "measurements": {
            "elapsed_ms": 0.0,
            "git_process_attempts": 0,
            "github_get_process_attempts": 0,
            "provider_usage": "unavailable",
        },
    }
    if len(compact(envelope_probe)) <= MAX_REPORT_BYTES:
        return facts
    bounded = dict(facts)
    envelope_probe["facts"] = bounded
    largest = sorted(bounded, key=lambda key: len(compact(bounded[key])), reverse=True)
    for key in largest:
        current = bounded[key]
        bounded[key] = fact(current["source"], PROJECT, reason="field_size_limit", now_fn=now_fn)
        if len(compact(envelope_probe)) <= MAX_REPORT_BYTES:
            break
    return bounded


def _op_reconcile_report(ctx: ExecutionContext, inputs: dict[str, Any]) -> dict[str, Any]:
    now_fn = ctx.now_utc
    local_id_fact = _extract_fact_from_disposition(
        inputs["local_identity"],
        blocked_source="git_origin",
        blocked_target=PROJECT,
        blocked_prerequisite="local_identity",
        now_fn=now_fn,
    )
    remote_id_fact = _extract_fact_from_disposition(
        inputs["remote_identity"],
        blocked_source="github_repository",
        blocked_target=REPO,
        blocked_prerequisite="remote_identity",
        now_fn=now_fn,
    )
    identity = {"local": local_id_fact, "remote": remote_id_fact}

    head_fact = _extract_fact_from_disposition(
        inputs["local_head"],
        blocked_source="git_head",
        blocked_target=PROJECT,
        blocked_prerequisite="local_identity",
        now_fn=now_fn,
    )
    working_fact = _extract_fact_from_disposition(
        inputs["local_worktree"],
        blocked_source="git_status_porcelain_v2",
        blocked_target=PROJECT,
        blocked_prerequisite="local_identity",
        now_fn=now_fn,
    )
    local_refs_fact = _extract_fact_from_disposition(
        inputs["local_refs"],
        blocked_source="git_local_and_cached_remote_refs",
        blocked_target=PROJECT,
        blocked_prerequisite="local_identity",
        now_fn=now_fn,
    )
    local_main_fact = _extract_fact_from_disposition(
        inputs["local_main"],
        blocked_source="git_local_ref",
        blocked_target="refs/heads/main",
        blocked_prerequisite="local_identity",
        now_fn=now_fn,
    )
    remote_main_fact = _extract_fact_from_disposition(
        inputs["remote_main"],
        blocked_source="github_live_ref",
        blocked_target="refs/heads/main",
        blocked_prerequisite="remote_identity",
        now_fn=now_fn,
    )
    live_refs_fact = _extract_fact_from_disposition(
        inputs["live_refs"],
        blocked_source="github_live_branches",
        blocked_target=REPO,
        blocked_prerequisite="remote_identity",
        now_fn=now_fn,
    )
    pulls_fact = _extract_fact_from_disposition(
        inputs["open_pulls"],
        blocked_source="github_open_pulls",
        blocked_target=REPO,
        blocked_prerequisite="remote_identity",
        now_fn=now_fn,
    )
    workflows_fact = _extract_fact_from_disposition(
        inputs["workflows"],
        blocked_source="github_actions_workflows",
        blocked_target=REPO,
        blocked_prerequisite="remote_identity",
        now_fn=now_fn,
    )
    runs_main_fact = _extract_fact_from_disposition(
        inputs["runs_main"],
        blocked_source="github_actions_runs",
        blocked_target="main",
        blocked_prerequisite="remote_identity",
        now_fn=now_fn,
    )

    head = head_fact.get("value")
    main = remote_main_fact.get("value")
    local_main = local_main_fact.get("value")
    working = working_fact.get("value")
    live_refs = live_refs_fact.get("value")

    local_commits_fact = _extract_fact_from_disposition(
        inputs["local_commits"],
        blocked_source="git_log",
        blocked_target=PROJECT,
        blocked_prerequisite="head",
        now_fn=now_fn,
    )
    remote_commits_fact = _extract_fact_from_disposition(
        inputs["remote_commits"],
        blocked_source="github_commits",
        blocked_target="main",
        blocked_prerequisite="remote_main",
        now_fn=now_fn,
    )
    checks_main_fact = _extract_fact_from_disposition(
        inputs["checks_main"],
        blocked_source="github_check_runs",
        blocked_target="main",
        blocked_prerequisite="remote_main",
        now_fn=now_fn,
    )
    statuses_main_fact = _extract_fact_from_disposition(
        inputs["statuses_main"],
        blocked_source="github_commit_statuses",
        blocked_target="main",
        blocked_prerequisite="remote_main",
        now_fn=now_fn,
    )

    local_div_disp = inputs["local_main_divergence"]
    active_div_disp = inputs["active_divergence"]
    local_div_fact = (
        local_div_disp["output"]["fact"]
        if local_div_disp["state"] == "SUCCEEDED" and local_div_disp["output"] is not None
        else unavailable("git_or_github_commit_graph", REPO, "required_sha", now_fn=now_fn)
    )
    if active_div_disp["state"] == "SUCCEEDED" and active_div_disp["output"] is not None:
        active_div_fact = active_div_disp["output"]["fact"]
    elif main and head and head["sha"] == local_main:
        active_div_fact = local_div_fact
    else:
        active_div_fact = unavailable("git_or_github_commit_graph", REPO, "required_sha", now_fn=now_fn)
    compare = {"local_main_divergence": local_div_fact, "active_divergence": active_div_fact}

    ci: dict[str, dict[str, Any]] = {
        "runs_main": runs_main_fact,
        "checks_main": checks_main_fact,
        "statuses_main": statuses_main_fact,
    }
    runs_active_disp = inputs["runs_active"]
    if runs_active_disp["state"] == "SUCCEEDED" and runs_active_disp["output"] is not None:
        ci["runs_active"] = runs_active_disp["output"]["fact"]
        branch = head["branch"] if head else PROJECT
        resolve_disp = inputs["resolve_active_target"]
        checks_active_disp = inputs["checks_active"]
        statuses_active_disp = inputs["statuses_active"]
        if checks_active_disp["state"] == "SUCCEEDED" and checks_active_disp["output"] is not None:
            ci["checks_active"] = checks_active_disp["output"]["fact"]
        elif resolve_disp["state"] == "FAILED" and resolve_disp.get("failure_reason") == "active_remote_sha":
            ci["checks_active"] = unavailable("github_check_runs", branch, "active_remote_sha", now_fn=now_fn)
        if statuses_active_disp["state"] == "SUCCEEDED" and statuses_active_disp["output"] is not None:
            ci["statuses_active"] = statuses_active_disp["output"]["fact"]
        elif resolve_disp["state"] == "FAILED" and resolve_disp.get("failure_reason") == "active_remote_sha":
            ci["statuses_active"] = unavailable("github_commit_statuses", branch, "active_remote_sha", now_fn=now_fn)

    job_findings: dict[int, dict[str, Any]] = {}
    for slot_key in ("failed_jobs_0", "failed_jobs_1", "failed_jobs_2"):
        slot_disp = inputs[slot_key]
        if slot_disp["state"] == "SUCCEEDED" and slot_disp["output"] is not None:
            job_findings[int(slot_disp["output"]["run_id"])] = slot_disp["output"]["fact"]

    raw_facts = {
        "01_identity": combined("git_origin_and_github_repository", REPO, identity, now_fn=now_fn),
        "02_local_head": head_fact,
        "03_remote_main": remote_main_fact,
        "04_working_tree": (
            fact("git_status_porcelain_v2", PROJECT, "dirty" if any(working.values()) else "clean", now_fn=now_fn)
            if working is not None
            else working_fact
        ),
        "05_change_counts": working_fact,
        "06_branch_inventory": combined(
            "git_local_cache_and_github_live_branches",
            REPO,
            {"local_and_cached": local_refs_fact, "remote_live": live_refs_fact},
            now_fn=now_fn,
        ),
        "07_main_divergence": combined("commit_graph", REPO, compare, now_fn=now_fn),
        "08_recent_commits": combined(
            "git_and_github_commits",
            REPO,
            {"local_head": local_commits_fact, "remote_main": remote_commits_fact},
            now_fn=now_fn,
        ),
        "09_open_pull_requests": pulls_fact,
        "10_applicable_actions": combined(
            "github_actions_checks_and_statuses",
            REPO,
            {"workflows": workflows_fact, **ci},
            now_fn=now_fn,
        ),
        "11_failed_checks": project_failed_checks(ci, job_findings, now_fn=now_fn),
        "12_discrepancies": discrepancies(
            head, main, local_refs_fact.get("value"), live_refs, working, now_fn=now_fn
        ),
    }
    normalized = display_facts(raw_facts)
    return {"facts": _bound_w1_facts_size(normalized, now_fn=now_fn)}


# ---------------------------------------------------------------------------
# Static Built-In Operation Descriptors and W1 Workflow Definition
# ---------------------------------------------------------------------------

def build_builtin_operations() -> tuple[OperationDescriptor, ...]:
    """Construct the reviewed, statically registered built-in operation descriptors."""
    subproc_bounds = lambda count: ResourceBounds(
        max_input_bytes=16 * 1024,
        max_output_bytes=96 * 1024,
        max_duration_seconds=float(COMMAND_SECONDS * max(1, count)),
        max_subprocesses=count,
        trust_class="trusted_builtin_in_process",
        enforcement_mode="cooperative_in_process_with_os_bounded_subprocess",
    )
    pure_bounds = ResourceBounds(
        max_input_bytes=64 * 1024,
        max_output_bytes=64 * 1024,
        max_duration_seconds=4.0,
        max_subprocesses=0,
        trust_class="trusted_builtin_in_process",
        enforcement_mode="cooperative_in_process",
    )
    reconcile_bounds = ResourceBounds(
        max_input_bytes=384 * 1024,
        max_output_bytes=MAX_REPORT_BYTES,
        max_duration_seconds=4.0,
        max_subprocesses=0,
        trust_class="trusted_builtin_in_process",
        enforcement_mode="cooperative_in_process",
    )

    origin_in = {
        "type": "object",
        "additionalProperties": False,
        "required": ["origin_repo"],
        "properties": {"origin_repo": {"type": "string", "const": REPO}},
    }
    repo_id_in = {
        "type": "object",
        "additionalProperties": False,
        "required": ["repo_id"],
        "properties": {"repo_id": {"type": "integer", "const": REPO_ID}},
    }
    repo_sha_in = {
        "type": "object",
        "additionalProperties": False,
        "required": ["repo_id", "sha"],
        "properties": {
            "repo_id": {"type": "integer", "const": REPO_ID},
            "sha": {"type": "string", "pattern": SHA_PATTERN},
        },
    }

    reconcile_props = {
        name: STEP_DISPOSITION_SCHEMA
        for name in (
            "local_identity",
            "remote_identity",
            "local_head",
            "local_worktree",
            "local_refs",
            "local_main",
            "remote_main",
            "live_refs",
            "open_pulls",
            "workflows",
            "runs_main",
            "local_commits",
            "remote_commits",
            "checks_main",
            "statuses_main",
            "local_main_divergence",
            "active_divergence",
            "runs_active",
            "remote_active",
            "resolve_active_target",
            "checks_active",
            "statuses_active",
            "failed_jobs_0",
            "failed_jobs_1",
            "failed_jobs_2",
        )
    }

    return (
        OperationDescriptor(
            operation_id="wpai.w1.local_identity",
            version=OPERATION_VERSION,
            description="Verify fixed TrackForge local Git checkout path, containment, and origin URL.",
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["project"],
                "properties": {"project": {"type": "string", "const": PROJECT}},
            },
            output_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["fact", "origin_repo"],
                "properties": {
                    "fact": FACT_SCHEMA,
                    "origin_repo": {"type": "string", "const": REPO},
                },
            },
            access_class="read_only_local",
            capabilities=("git.read.trackforge",),
            target_scope=PROJECT,
            resources=subproc_bounds(2),
            handler=_op_local_identity,
            error_behavior="prerequisite_gate",
            cancellation_behavior="cooperative_context_and_subprocess_kill",
            evidence_behavior="emits_provenance_fact",
        ),
        OperationDescriptor(
            operation_id="wpai.w1.remote_identity",
            version=OPERATION_VERSION,
            description="Verify fixed TrackForge GitHub repository ID, name, and private visibility.",
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["project"],
                "properties": {"project": {"type": "string", "const": PROJECT}},
            },
            output_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["fact", "repo_id", "full_name"],
                "properties": {
                    "fact": FACT_SCHEMA,
                    "repo_id": {"type": "integer", "const": REPO_ID},
                    "full_name": {"type": "string", "const": REPO},
                },
            },
            access_class="read_only_remote",
            capabilities=("github.read.trackforge",),
            target_scope=PROJECT,
            resources=subproc_bounds(1),
            handler=_op_remote_identity,
            error_behavior="prerequisite_gate",
            cancellation_behavior="cooperative_context_and_subprocess_kill",
            evidence_behavior="emits_provenance_fact",
        ),
        OperationDescriptor(
            operation_id="wpai.w1.local_head",
            version=OPERATION_VERSION,
            description="Acquire local HEAD commit SHA and symbolic branch name.",
            input_schema=origin_in,
            output_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["fact", "sha", "branch"],
                "properties": {
                    "fact": FACT_SCHEMA,
                    "sha": {"type": "string", "pattern": SHA_PATTERN},
                    "branch": {"type": ["string", "null"], "maxLength": 256},
                },
            },
            access_class="read_only_local",
            capabilities=("git.read.trackforge",),
            target_scope=PROJECT,
            resources=subproc_bounds(2),
            handler=_op_local_head,
            error_behavior="prerequisite_gate",
            cancellation_behavior="cooperative_context_and_subprocess_kill",
            evidence_behavior="emits_provenance_fact",
        ),
        OperationDescriptor(
            operation_id="wpai.w1.local_worktree",
            version=OPERATION_VERSION,
            description="Acquire filter-safe and submodule-safe local working-tree change counts.",
            input_schema=origin_in,
            output_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["fact", "counts"],
                "properties": {
                    "fact": FACT_SCHEMA,
                    "counts": {"anyOf": [{"type": "null"}, COUNTS_SCHEMA]},
                },
            },
            access_class="read_only_local",
            capabilities=("git.read.trackforge",),
            target_scope=PROJECT,
            resources=subproc_bounds(4),
            handler=_op_local_worktree,
            error_behavior="fact_disposition",
            cancellation_behavior="cooperative_context_and_subprocess_kill",
            evidence_behavior="emits_provenance_fact",
        ),
        OperationDescriptor(
            operation_id="wpai.w1.local_branch_inventory",
            version=OPERATION_VERSION,
            description="Sample up to 32 local and cached-origin Git references.",
            input_schema=origin_in,
            output_schema=FACT_ENVELOPE_SCHEMA,
            access_class="read_only_local",
            capabilities=("git.read.trackforge",),
            target_scope=PROJECT,
            resources=subproc_bounds(1),
            handler=_op_local_branch_inventory,
            error_behavior="fact_disposition",
            cancellation_behavior="cooperative_context_and_subprocess_kill",
            evidence_behavior="emits_provenance_fact",
        ),
        OperationDescriptor(
            operation_id="wpai.w1.local_ref_sha",
            version=OPERATION_VERSION,
            description="Resolve exact commit SHA for an allowlisted local Git ref.",
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["origin_repo", "ref"],
                "properties": {
                    "origin_repo": {"type": "string", "const": REPO},
                    "ref": {"type": "string", "const": "refs/heads/main"},
                },
            },
            output_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["fact", "sha"],
                "properties": {
                    "fact": FACT_SCHEMA,
                    "sha": {"type": "string", "pattern": SHA_PATTERN},
                },
            },
            access_class="read_only_local",
            capabilities=("git.read.trackforge",),
            target_scope=PROJECT,
            resources=subproc_bounds(1),
            handler=_op_local_ref_sha,
            error_behavior="prerequisite_gate",
            cancellation_behavior="cooperative_context_and_subprocess_kill",
            evidence_behavior="emits_provenance_fact",
        ),
        OperationDescriptor(
            operation_id="wpai.w1.local_recent_commits",
            version=OPERATION_VERSION,
            description="Acquire five recent local commits from a verified HEAD SHA.",
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["origin_repo", "sha"],
                "properties": {
                    "origin_repo": {"type": "string", "const": REPO},
                    "sha": {"type": "string", "pattern": SHA_PATTERN},
                },
            },
            output_schema=FACT_ENVELOPE_SCHEMA,
            access_class="read_only_local",
            capabilities=("git.read.trackforge",),
            target_scope=PROJECT,
            resources=subproc_bounds(1),
            handler=_op_local_recent_commits,
            error_behavior="fact_disposition",
            cancellation_behavior="cooperative_context_and_subprocess_kill",
            evidence_behavior="emits_provenance_fact",
        ),
        OperationDescriptor(
            operation_id="wpai.w1.github_branch_ref",
            version=OPERATION_VERSION,
            description="Resolve live GitHub branch head SHA for a verified repository.",
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["repo_id", "branch", "target_label"],
                "properties": {
                    "repo_id": {"type": "integer", "const": REPO_ID},
                    "branch": {"type": "string", "minLength": 1, "maxLength": 256},
                    "target_label": {"type": "string", "minLength": 1, "maxLength": 256},
                },
            },
            output_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["fact", "sha"],
                "properties": {
                    "fact": FACT_SCHEMA,
                    "sha": {"type": "string", "pattern": SHA_PATTERN},
                },
            },
            access_class="read_only_remote",
            capabilities=("github.read.trackforge",),
            target_scope=PROJECT,
            resources=subproc_bounds(1),
            handler=_op_github_branch_ref,
            error_behavior="prerequisite_gate",
            cancellation_behavior="cooperative_context_and_subprocess_kill",
            evidence_behavior="emits_provenance_fact",
        ),
        OperationDescriptor(
            operation_id="wpai.w1.github_branch_inventory",
            version=OPERATION_VERSION,
            description="Sample up to 32 live GitHub branches for TrackForge.",
            input_schema=repo_id_in,
            output_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["fact", "truncated", "available"],
                "properties": {
                    "fact": FACT_SCHEMA,
                    "truncated": {"type": "boolean"},
                    "available": {"type": "boolean"},
                },
            },
            access_class="read_only_remote",
            capabilities=("github.read.trackforge",),
            target_scope=PROJECT,
            resources=subproc_bounds(1),
            handler=_op_github_branch_inventory,
            error_behavior="fact_disposition",
            cancellation_behavior="cooperative_context_and_subprocess_kill",
            evidence_behavior="emits_provenance_fact",
        ),
        OperationDescriptor(
            operation_id="wpai.w1.github_open_pulls",
            version=OPERATION_VERSION,
            description="Acquire bounded open pull requests for TrackForge.",
            input_schema=repo_id_in,
            output_schema=FACT_ENVELOPE_SCHEMA,
            access_class="read_only_remote",
            capabilities=("github.read.trackforge",),
            target_scope=PROJECT,
            resources=subproc_bounds(1),
            handler=_op_github_open_pulls,
            error_behavior="fact_disposition",
            cancellation_behavior="cooperative_context_and_subprocess_kill",
            evidence_behavior="emits_provenance_fact",
        ),
        OperationDescriptor(
            operation_id="wpai.w1.github_workflows",
            version=OPERATION_VERSION,
            description="Acquire bounded GitHub Actions workflow definitions for TrackForge.",
            input_schema=repo_id_in,
            output_schema=FACT_ENVELOPE_SCHEMA,
            access_class="read_only_remote",
            capabilities=("github.read.trackforge",),
            target_scope=PROJECT,
            resources=subproc_bounds(1),
            handler=_op_github_workflows,
            error_behavior="fact_disposition",
            cancellation_behavior="cooperative_context_and_subprocess_kill",
            evidence_behavior="emits_provenance_fact",
        ),
        OperationDescriptor(
            operation_id="wpai.w1.github_workflow_runs",
            version=OPERATION_VERSION,
            description="Acquire bounded GitHub Actions workflow runs for a branch.",
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["repo_id", "branch"],
                "properties": {
                    "repo_id": {"type": "integer", "const": REPO_ID},
                    "branch": {"type": "string", "minLength": 1, "maxLength": 256},
                },
            },
            output_schema=FACT_ENVELOPE_SCHEMA,
            access_class="read_only_remote",
            capabilities=("github.read.trackforge",),
            target_scope=PROJECT,
            resources=subproc_bounds(1),
            handler=_op_github_workflow_runs,
            error_behavior="fact_disposition",
            cancellation_behavior="cooperative_context_and_subprocess_kill",
            evidence_behavior="emits_provenance_fact",
        ),
        OperationDescriptor(
            operation_id="wpai.w1.github_recent_commits",
            version=OPERATION_VERSION,
            description="Acquire five recent GitHub commits from a verified SHA.",
            input_schema=repo_sha_in,
            output_schema=FACT_ENVELOPE_SCHEMA,
            access_class="read_only_remote",
            capabilities=("github.read.trackforge",),
            target_scope=PROJECT,
            resources=subproc_bounds(1),
            handler=_op_github_recent_commits,
            error_behavior="fact_disposition",
            cancellation_behavior="cooperative_context_and_subprocess_kill",
            evidence_behavior="emits_provenance_fact",
        ),
        OperationDescriptor(
            operation_id="wpai.w1.github_check_runs",
            version=OPERATION_VERSION,
            description="Acquire latest GitHub check-runs for a verified commit SHA.",
            input_schema=repo_sha_in,
            output_schema=FACT_ENVELOPE_SCHEMA,
            access_class="read_only_remote",
            capabilities=("github.read.trackforge",),
            target_scope=PROJECT,
            resources=subproc_bounds(1),
            handler=_op_github_check_runs,
            error_behavior="fact_disposition",
            cancellation_behavior="cooperative_context_and_subprocess_kill",
            evidence_behavior="emits_provenance_fact",
        ),
        OperationDescriptor(
            operation_id="wpai.w1.github_commit_statuses",
            version=OPERATION_VERSION,
            description="Acquire GitHub commit status contexts for a verified commit SHA.",
            input_schema=repo_sha_in,
            output_schema=FACT_ENVELOPE_SCHEMA,
            access_class="read_only_remote",
            capabilities=("github.read.trackforge",),
            target_scope=PROJECT,
            resources=subproc_bounds(1),
            handler=_op_github_commit_statuses,
            error_behavior="fact_disposition",
            cancellation_behavior="cooperative_context_and_subprocess_kill",
            evidence_behavior="emits_provenance_fact",
        ),
        OperationDescriptor(
            operation_id="wpai.w1.commit_divergence",
            version=OPERATION_VERSION,
            description="Compute ahead/behind commit divergence between verified local and remote SHAs.",
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["origin_repo", "repo_id", "local_sha", "remote_sha"],
                "properties": {
                    "origin_repo": {"type": "string", "const": REPO},
                    "repo_id": {"type": "integer", "const": REPO_ID},
                    "local_sha": {"type": "string", "pattern": SHA_PATTERN},
                    "remote_sha": {"type": "string", "pattern": SHA_PATTERN},
                },
            },
            output_schema=FACT_ENVELOPE_SCHEMA,
            access_class="read_only_hybrid",
            capabilities=("git.read.trackforge", "github.read.trackforge"),
            target_scope=PROJECT,
            resources=subproc_bounds(3),
            handler=_op_commit_divergence,
            error_behavior="fact_disposition",
            cancellation_behavior="cooperative_context_and_subprocess_kill",
            evidence_behavior="emits_provenance_fact",
        ),
        OperationDescriptor(
            operation_id="wpai.w1.resolve_active_branch_sha",
            version=OPERATION_VERSION,
            description="Resolve active non-main remote branch SHA from sample or direct ref lookup.",
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["branch", "live_refs_fact", "remote_active", "remote_main_sha"],
                "properties": {
                    "branch": {"type": "string", "minLength": 1, "maxLength": 256},
                    "live_refs_fact": FACT_SCHEMA,
                    "remote_active": STEP_DISPOSITION_SCHEMA,
                    "remote_main_sha": {"type": ["string", "null"], "pattern": SHA_PATTERN},
                },
            },
            output_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["branch", "active_sha", "checkable_sha"],
                "properties": {
                    "branch": {"type": "string", "minLength": 1, "maxLength": 256},
                    "active_sha": {"type": ["string", "null"], "pattern": SHA_PATTERN},
                    "checkable_sha": {"type": ["string", "null"], "pattern": SHA_PATTERN},
                },
            },
            access_class="pure_transform",
            capabilities=("transform.pure",),
            target_scope="internal",
            resources=pure_bounds,
            handler=_op_resolve_active_branch_sha,
            error_behavior="prerequisite_gate",
            cancellation_behavior="cooperative_check",
            evidence_behavior="derived_projection",
        ),
        OperationDescriptor(
            operation_id="wpai.w1.plan_failed_run_jobs",
            version=OPERATION_VERSION,
            description="Select up to three failed workflow run IDs for job-detail inspection.",
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["runs_main_fact", "runs_active"],
                "properties": {
                    "runs_main_fact": FACT_SCHEMA,
                    "runs_active": STEP_DISPOSITION_SCHEMA,
                },
            },
            output_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["run_id_0", "run_id_1", "run_id_2"],
                "properties": {
                    "run_id_0": {"type": ["integer", "null"], "minimum": 1},
                    "run_id_1": {"type": ["integer", "null"], "minimum": 1},
                    "run_id_2": {"type": ["integer", "null"], "minimum": 1},
                },
            },
            access_class="pure_transform",
            capabilities=("transform.pure",),
            target_scope="internal",
            resources=pure_bounds,
            handler=_op_plan_failed_run_jobs,
            error_behavior="strict_fail",
            cancellation_behavior="cooperative_check",
            evidence_behavior="derived_projection",
        ),
        OperationDescriptor(
            operation_id="wpai.w1.github_run_jobs",
            version=OPERATION_VERSION,
            description="Acquire bounded job and failed-step details for one failed workflow run.",
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["repo_id", "run_id"],
                "properties": {
                    "repo_id": {"type": "integer", "const": REPO_ID},
                    "run_id": {"type": "integer", "minimum": 1},
                },
            },
            output_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["run_id", "fact"],
                "properties": {
                    "run_id": {"type": "integer", "minimum": 1},
                    "fact": FACT_SCHEMA,
                },
            },
            access_class="read_only_remote",
            capabilities=("github.read.trackforge",),
            target_scope=PROJECT,
            resources=subproc_bounds(1),
            handler=_op_github_run_jobs,
            error_behavior="fact_disposition",
            cancellation_behavior="cooperative_context_and_subprocess_kill",
            evidence_behavior="emits_provenance_fact",
        ),
        OperationDescriptor(
            operation_id="wpai.w1.reconcile_report",
            version=OPERATION_VERSION,
            description="Reconcile local and remote observations into the twelve-field W1 report.",
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "required": sorted(reconcile_props),
                "properties": reconcile_props,
            },
            output_schema=W1_WORKFLOW_OUTPUT_SCHEMA,
            access_class="pure_transform",
            capabilities=("transform.pure",),
            target_scope=PROJECT,
            resources=reconcile_bounds,
            handler=_op_reconcile_report,
            error_behavior="strict_fail",
            cancellation_behavior="cooperative_check",
            evidence_behavior="derived_projection",
        ),
    )


def build_w1_workflow_definition() -> WorkflowDefinition:
    """Build the static 26-step W1 repository health workflow DAG."""
    non_main_active_cond = AllOf((
        FieldPresent("s03_local_head", "branch"),
        FieldNotEquals(StepOutputRef("s03_local_head", "branch"), LiteralInput("main")),
    ))

    upstream_step_map = {
        "local_identity": "s01_local_identity",
        "remote_identity": "s02_remote_identity",
        "local_head": "s03_local_head",
        "local_worktree": "s04_local_worktree",
        "local_refs": "s05_local_refs",
        "local_main": "s06_local_main",
        "remote_main": "s07_remote_main",
        "live_refs": "s08_live_refs",
        "open_pulls": "s09_open_pulls",
        "workflows": "s10_workflows",
        "runs_main": "s11_runs_main",
        "local_commits": "s12_local_commits",
        "remote_commits": "s13_remote_commits",
        "checks_main": "s14_checks_main",
        "statuses_main": "s15_statuses_main",
        "local_main_divergence": "s16_local_main_divergence",
        "active_divergence": "s17_active_divergence",
        "runs_active": "s18_runs_active",
        "remote_active": "s19_remote_active",
        "resolve_active_target": "s20_resolve_active_target",
        "checks_active": "s21_checks_active",
        "statuses_active": "s22_statuses_active",
        "failed_jobs_0": "s24_failed_jobs_0",
        "failed_jobs_1": "s25_failed_jobs_1",
        "failed_jobs_2": "s26_failed_jobs_2",
    }

    steps = (
        WorkflowStep(
            step_id="s01_local_identity",
            operation_id="wpai.w1.local_identity",
            operation_version=OPERATION_VERSION,
            inputs={"project": WorkflowInputRef("project")},
        ),
        WorkflowStep(
            step_id="s02_remote_identity",
            operation_id="wpai.w1.remote_identity",
            operation_version=OPERATION_VERSION,
            inputs={"project": WorkflowInputRef("project")},
        ),
        WorkflowStep(
            step_id="s03_local_head",
            operation_id="wpai.w1.local_head",
            operation_version=OPERATION_VERSION,
            depends_on=("s01_local_identity",),
            inputs={"origin_repo": StepOutputRef("s01_local_identity", "origin_repo")},
        ),
        WorkflowStep(
            step_id="s04_local_worktree",
            operation_id="wpai.w1.local_worktree",
            operation_version=OPERATION_VERSION,
            depends_on=("s01_local_identity",),
            inputs={"origin_repo": StepOutputRef("s01_local_identity", "origin_repo")},
        ),
        WorkflowStep(
            step_id="s05_local_refs",
            operation_id="wpai.w1.local_branch_inventory",
            operation_version=OPERATION_VERSION,
            depends_on=("s01_local_identity",),
            inputs={"origin_repo": StepOutputRef("s01_local_identity", "origin_repo")},
        ),
        WorkflowStep(
            step_id="s06_local_main",
            operation_id="wpai.w1.local_ref_sha",
            operation_version=OPERATION_VERSION,
            depends_on=("s01_local_identity",),
            inputs={
                "origin_repo": StepOutputRef("s01_local_identity", "origin_repo"),
                "ref": LiteralInput("refs/heads/main"),
            },
        ),
        WorkflowStep(
            step_id="s07_remote_main",
            operation_id="wpai.w1.github_branch_ref",
            operation_version=OPERATION_VERSION,
            depends_on=("s02_remote_identity",),
            inputs={
                "repo_id": StepOutputRef("s02_remote_identity", "repo_id"),
                "branch": LiteralInput("main"),
                "target_label": LiteralInput("refs/heads/main"),
            },
        ),
        WorkflowStep(
            step_id="s08_live_refs",
            operation_id="wpai.w1.github_branch_inventory",
            operation_version=OPERATION_VERSION,
            depends_on=("s02_remote_identity",),
            inputs={"repo_id": StepOutputRef("s02_remote_identity", "repo_id")},
        ),
        WorkflowStep(
            step_id="s09_open_pulls",
            operation_id="wpai.w1.github_open_pulls",
            operation_version=OPERATION_VERSION,
            depends_on=("s02_remote_identity",),
            inputs={"repo_id": StepOutputRef("s02_remote_identity", "repo_id")},
        ),
        WorkflowStep(
            step_id="s10_workflows",
            operation_id="wpai.w1.github_workflows",
            operation_version=OPERATION_VERSION,
            depends_on=("s02_remote_identity",),
            inputs={"repo_id": StepOutputRef("s02_remote_identity", "repo_id")},
        ),
        WorkflowStep(
            step_id="s11_runs_main",
            operation_id="wpai.w1.github_workflow_runs",
            operation_version=OPERATION_VERSION,
            depends_on=("s02_remote_identity",),
            inputs={
                "repo_id": StepOutputRef("s02_remote_identity", "repo_id"),
                "branch": LiteralInput("main"),
            },
        ),
        WorkflowStep(
            step_id="s12_local_commits",
            operation_id="wpai.w1.local_recent_commits",
            operation_version=OPERATION_VERSION,
            depends_on=("s01_local_identity", "s03_local_head"),
            inputs={
                "origin_repo": StepOutputRef("s01_local_identity", "origin_repo"),
                "sha": StepOutputRef("s03_local_head", "sha"),
            },
        ),
        WorkflowStep(
            step_id="s13_remote_commits",
            operation_id="wpai.w1.github_recent_commits",
            operation_version=OPERATION_VERSION,
            depends_on=("s02_remote_identity", "s07_remote_main"),
            inputs={
                "repo_id": StepOutputRef("s02_remote_identity", "repo_id"),
                "sha": StepOutputRef("s07_remote_main", "sha"),
            },
        ),
        WorkflowStep(
            step_id="s14_checks_main",
            operation_id="wpai.w1.github_check_runs",
            operation_version=OPERATION_VERSION,
            depends_on=("s02_remote_identity", "s07_remote_main"),
            inputs={
                "repo_id": StepOutputRef("s02_remote_identity", "repo_id"),
                "sha": StepOutputRef("s07_remote_main", "sha"),
            },
        ),
        WorkflowStep(
            step_id="s15_statuses_main",
            operation_id="wpai.w1.github_commit_statuses",
            operation_version=OPERATION_VERSION,
            depends_on=("s02_remote_identity", "s07_remote_main"),
            inputs={
                "repo_id": StepOutputRef("s02_remote_identity", "repo_id"),
                "sha": StepOutputRef("s07_remote_main", "sha"),
            },
        ),
        WorkflowStep(
            step_id="s16_local_main_divergence",
            operation_id="wpai.w1.commit_divergence",
            operation_version=OPERATION_VERSION,
            depends_on=("s01_local_identity", "s02_remote_identity", "s06_local_main", "s07_remote_main"),
            inputs={
                "origin_repo": StepOutputRef("s01_local_identity", "origin_repo"),
                "repo_id": StepOutputRef("s02_remote_identity", "repo_id"),
                "local_sha": StepOutputRef("s06_local_main", "sha"),
                "remote_sha": StepOutputRef("s07_remote_main", "sha"),
            },
        ),
        WorkflowStep(
            step_id="s17_active_divergence",
            operation_id="wpai.w1.commit_divergence",
            operation_version=OPERATION_VERSION,
            depends_on=(
                DependencySpec("s01_local_identity", mode="succeeded"),
                DependencySpec("s02_remote_identity", mode="succeeded"),
                DependencySpec("s03_local_head", mode="succeeded"),
                DependencySpec("s06_local_main", mode="settled"),
                DependencySpec("s07_remote_main", mode="succeeded"),
            ),
            when=FieldNotEquals(
                StepOutputRef("s03_local_head", "sha"),
                StepOutputRef("s06_local_main", "sha", optional=True),
            ),
            inputs={
                "origin_repo": StepOutputRef("s01_local_identity", "origin_repo"),
                "repo_id": StepOutputRef("s02_remote_identity", "repo_id"),
                "local_sha": StepOutputRef("s03_local_head", "sha"),
                "remote_sha": StepOutputRef("s07_remote_main", "sha"),
            },
        ),
        WorkflowStep(
            step_id="s18_runs_active",
            operation_id="wpai.w1.github_workflow_runs",
            operation_version=OPERATION_VERSION,
            depends_on=("s02_remote_identity", "s03_local_head"),
            when=non_main_active_cond,
            inputs={
                "repo_id": StepOutputRef("s02_remote_identity", "repo_id"),
                "branch": StepOutputRef("s03_local_head", "branch"),
            },
        ),
        WorkflowStep(
            step_id="s19_remote_active",
            operation_id="wpai.w1.github_branch_ref",
            operation_version=OPERATION_VERSION,
            depends_on=("s02_remote_identity", "s03_local_head", "s08_live_refs"),
            when=AllOf((
                FieldPresent("s03_local_head", "branch"),
                FieldNotEquals(StepOutputRef("s03_local_head", "branch"), LiteralInput("main")),
                FieldEquals(StepOutputRef("s08_live_refs", "truncated"), LiteralInput(True)),
            )),
            inputs={
                "repo_id": StepOutputRef("s02_remote_identity", "repo_id"),
                "branch": StepOutputRef("s03_local_head", "branch"),
                "target_label": StepOutputRef("s03_local_head", "branch"),
            },
        ),
        WorkflowStep(
            step_id="s20_resolve_active_target",
            operation_id="wpai.w1.resolve_active_branch_sha",
            operation_version=OPERATION_VERSION,
            depends_on=(
                DependencySpec("s02_remote_identity", mode="succeeded"),
                DependencySpec("s03_local_head", mode="succeeded"),
                DependencySpec("s08_live_refs", mode="succeeded"),
                DependencySpec("s19_remote_active", mode="settled"),
                DependencySpec("s07_remote_main", mode="settled"),
            ),
            when=non_main_active_cond,
            inputs={
                "branch": StepOutputRef("s03_local_head", "branch"),
                "live_refs_fact": StepOutputRef("s08_live_refs", "fact"),
                "remote_active": StepDispositionRef("s19_remote_active"),
                "remote_main_sha": StepOutputRef("s07_remote_main", "sha", optional=True),
            },
        ),
        WorkflowStep(
            step_id="s21_checks_active",
            operation_id="wpai.w1.github_check_runs",
            operation_version=OPERATION_VERSION,
            depends_on=("s02_remote_identity", "s20_resolve_active_target"),
            when=FieldPresent("s20_resolve_active_target", "checkable_sha"),
            inputs={
                "repo_id": StepOutputRef("s02_remote_identity", "repo_id"),
                "sha": StepOutputRef("s20_resolve_active_target", "checkable_sha"),
            },
        ),
        WorkflowStep(
            step_id="s22_statuses_active",
            operation_id="wpai.w1.github_commit_statuses",
            operation_version=OPERATION_VERSION,
            depends_on=("s02_remote_identity", "s20_resolve_active_target"),
            when=FieldPresent("s20_resolve_active_target", "checkable_sha"),
            inputs={
                "repo_id": StepOutputRef("s02_remote_identity", "repo_id"),
                "sha": StepOutputRef("s20_resolve_active_target", "checkable_sha"),
            },
        ),
        WorkflowStep(
            step_id="s23_plan_failed_jobs",
            operation_id="wpai.w1.plan_failed_run_jobs",
            operation_version=OPERATION_VERSION,
            depends_on=(
                DependencySpec("s02_remote_identity", mode="succeeded"),
                DependencySpec("s11_runs_main", mode="succeeded"),
                DependencySpec("s18_runs_active", mode="settled"),
            ),
            inputs={
                "runs_main_fact": StepOutputRef("s11_runs_main", "fact"),
                "runs_active": StepDispositionRef("s18_runs_active"),
            },
        ),
        WorkflowStep(
            step_id="s24_failed_jobs_0",
            operation_id="wpai.w1.github_run_jobs",
            operation_version=OPERATION_VERSION,
            depends_on=("s02_remote_identity", "s23_plan_failed_jobs"),
            when=FieldPresent("s23_plan_failed_jobs", "run_id_0"),
            inputs={
                "repo_id": StepOutputRef("s02_remote_identity", "repo_id"),
                "run_id": StepOutputRef("s23_plan_failed_jobs", "run_id_0"),
            },
        ),
        WorkflowStep(
            step_id="s25_failed_jobs_1",
            operation_id="wpai.w1.github_run_jobs",
            operation_version=OPERATION_VERSION,
            depends_on=("s02_remote_identity", "s23_plan_failed_jobs"),
            when=FieldPresent("s23_plan_failed_jobs", "run_id_1"),
            inputs={
                "repo_id": StepOutputRef("s02_remote_identity", "repo_id"),
                "run_id": StepOutputRef("s23_plan_failed_jobs", "run_id_1"),
            },
        ),
        WorkflowStep(
            step_id="s26_failed_jobs_2",
            operation_id="wpai.w1.github_run_jobs",
            operation_version=OPERATION_VERSION,
            depends_on=("s02_remote_identity", "s23_plan_failed_jobs"),
            when=FieldPresent("s23_plan_failed_jobs", "run_id_2"),
            inputs={
                "repo_id": StepOutputRef("s02_remote_identity", "repo_id"),
                "run_id": StepOutputRef("s23_plan_failed_jobs", "run_id_2"),
            },
        ),
        WorkflowStep(
            step_id="s27_reconcile_report",
            operation_id="wpai.w1.reconcile_report",
            operation_version=OPERATION_VERSION,
            depends_on=tuple(
                DependencySpec(step_id, mode="settled")
                for step_id in upstream_step_map.values()
            ) + (DependencySpec("s23_plan_failed_jobs", mode="settled"),),
            inputs={
                param: StepDispositionRef(step_id)
                for param, step_id in upstream_step_map.items()
            },
        ),
    )

    return WorkflowDefinition(
        workflow_id=WORKFLOW_ID,
        version=WORKFLOW_VERSION,
        description="W1 TrackForge repository health check composed over statically registered operations.",
        input_schema=W1_WORKFLOW_INPUT_SCHEMA,
        output_schema=W1_WORKFLOW_OUTPUT_SCHEMA,
        allowed_targets=(PROJECT,),
        target_input_field="project",
        allowed_capabilities=("git.read.trackforge", "github.read.trackforge", "transform.pure"),
        budget=WorkflowBudget(
            deadline_seconds=float(OPERATION_SECONDS),
            command_deadline_seconds=float(COMMAND_SECONDS),
            cleanup_grace_seconds=2.0,
            max_active_steps=MAX_ACTIVE_STEPS,
            max_subprocesses=64,
            max_capture_bytes=MAX_CAPTURE,
            max_result_bytes=MAX_REPORT_BYTES,
        ),
        steps=steps,
        output_step_id="s27_reconcile_report",
    )


def _default_process_factory(ctx: ExecutionContext) -> Reader:
    # Look up `Reader` dynamically on module so existing tests patching `repo_health.Reader` work seamlessly.
    reader = Reader(ctx._external_cancellation)
    if hasattr(reader, "bind_context"):
        reader.bind_context(ctx)
    return reader


def create_execution_host(
    *,
    max_active_steps: int = MAX_ACTIVE_STEPS,
    max_active_runs: int = 1,
    clock=time.monotonic,
    wall_clock=utc_now,
    process_factory=_default_process_factory,
) -> ExecutionHost:
    """Construct a sealed ExecutionHost populated with built-in W1 operations and workflow."""
    registry = OperationRegistry(build_builtin_operations(), seal=True)
    return ExecutionHost(
        registry=registry,
        workflows=(build_w1_workflow_definition(),),
        max_active_steps=max_active_steps,
        max_active_runs=max_active_runs,
        process_factory=process_factory,
        clock=clock,
        wall_clock=wall_clock,
    )


# Single authoritative ExecutionHost instance for this SEF process.
HOST = create_execution_host()


def run_w1_workflow(
    arguments: Any,
    cancellation: threading.Event | None = None,
    *,
    host: ExecutionHost | None = None,
    caller_context: dict[str, Any] | None = None,
) -> WorkflowRunResult:
    """Execute the W1 workflow through the ExecutionHost and return the full WorkflowRunResult."""
    target_host = HOST if host is None else host
    return target_host.execute_workflow(
        WORKFLOW_ID,
        WORKFLOW_VERSION,
        arguments,
        cancellation=cancellation,
        caller_context=caller_context or {"adapter": "w1_facade"},
        process_factory=_default_process_factory if host is None else None,
    )


def health(arguments, cancellation=None, *, host: ExecutionHost | None = None, caller_context: dict[str, Any] | None = None):
    """Public W1 compatibility facade over the composed `wpai.w1.repo_health` workflow."""
    run_result = run_w1_workflow(arguments, cancellation, host=host, caller_context=caller_context)
    if run_result.state == "REFUSED":
        if run_result.refusal_code == "denied_target":
            return {"contract": CONTRACT, "status": "DENIED"}
        if run_result.refusal_code == "invalid_arguments":
            return {"contract": CONTRACT, "status": "INVALID_ARGUMENTS"}
        raise RuntimeError(f"workflow_refused:{run_result.refusal_code}")

    if run_result.state in ("SUCCEEDED", "PARTIAL") and run_result.output is not None:
        return {
            "contract": CONTRACT,
            "status": "OK",
            "project": PROJECT,
            "opened_at": run_result.opened_at,
            "closed_at": run_result.closed_at,
            "facts": run_result.output["facts"],
            "measurements": {
                "elapsed_ms": run_result.measurements["elapsed_ms"],
                "git_process_attempts": run_result.measurements["git_process_attempts"],
                "github_get_process_attempts": run_result.measurements["github_get_process_attempts"],
                "provider_usage": "unavailable",
            },
        }

    raise RuntimeError(f"workflow_{run_result.state.lower()}")
