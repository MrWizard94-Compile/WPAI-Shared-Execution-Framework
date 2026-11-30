"""Stage 2.3 second genuine workflow: W2 release, manifest, CI supply-chain, archive, and link integrity audit."""

from __future__ import annotations

import hashlib
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
from types import MappingProxyType
from typing import Any
import zipfile

from execution_backends import ManagedCommandSpec, run_managed_subprocess
from execution_contracts import OperationDescriptor, ResourceBounds
from execution_core import (
    DependencySpec,
    ExecutionContext,
    PrerequisiteUnavailableError,
    STEP_DISPOSITION_SCHEMA,
    StepDispositionRef,
    StepOutputRef,
    WorkflowBudget,
    WorkflowDefinition,
    WorkflowInputRef,
    WorkflowStep,
)
from shared_primitives import (
    FACT_ENVELOPE_SCHEMA,
    FACT_SCHEMA,
    SHA,
    Unavailable,
    display_facts,
    fact,
    git_environment,
    parse_git_porcelain_v2_counts,
    utc_now,
)


W2_TOOL_NAME = "release_integrity_v1"
W2_CONTRACT = "wpai.release_integrity.v1"
W2_WORKFLOW_ID = "wpai.w2.release_integrity"
W2_WORKFLOW_VERSION = "1.0.0"
W2_OPERATION_VERSION = "1.0.0"
W2_DEFAULT_TARGET = "sef_repository"

W2_FIELD_NAMES = (
    "01_target_identity",
    "02_git_posture",
    "03_ci_supply_chain",
    "04_sha256_manifests",
    "05_zip_distributions",
    "06_doc_link_closure",
    "07_policy_findings",
    "08_release_verdict",
)

W2_FACTS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": list(W2_FIELD_NAMES),
    "properties": {name: FACT_SCHEMA for name in W2_FIELD_NAMES},
}

W2_WORKFLOW_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["target"],
    "properties": {"target": {"type": "string", "minLength": 2, "maxLength": 128}},
}

W2_WORKFLOW_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["contract", "status", "target", "facts"],
    "properties": {
        "contract": {"type": "string", "const": W2_CONTRACT},
        "status": {"type": "string", "enum": ["OK", "PARTIAL"]},
        "target": {"type": "string", "minLength": 2, "maxLength": 128},
        "facts": W2_FACTS_SCHEMA,
    },
}

_USES_RE = re.compile(r"^\s*-?\s*uses:\s*['\"]?([^'\"#\s]+)['\"]?", re.MULTILINE)
_PINNED_ACTION_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@[0-9a-f]{40}\Z")
_FENCED_CODE_RE = re.compile(r"(?ms)^(`{3,}|~{3,})[^\n]*\n.*?\n\1[ \t]*$")
_MD_LINK_RE = re.compile(r"(?<!!)\[[^\]\n]+\]\(([^)\n]+)\)")
_MANIFEST_LINE_RE = re.compile(r"^([0-9a-f]{64})\s\s([^\r\n]+)\Z")

MAX_WORKFLOW_FILES = 32
MAX_MANIFEST_ENTRIES = 512
MAX_ZIP_ARCHIVES = 16
MAX_ZIP_MEMBERS = 256
MAX_MARKDOWN_FILES = 64
MAX_FINDINGS = 64


def _safe_contained_path(root: Path, rel_posix: str) -> Path | None:
    if not rel_posix or "\\" in rel_posix or rel_posix.startswith("/") or ":" in rel_posix:
        return None
    parts = PurePosixPath(rel_posix).parts
    if any(p in ("", ".", "..") for p in parts):
        return None
    candidate = root / Path(*parts)
    current = candidate
    # Walk ancestors up to root to ensure no symlink escapes root.
    while True:
        if current.is_symlink():
            return None
        if current == root:
            break
        if current.parent == current:
            return None
        current = current.parent
    try:
        resolved = candidate.resolve()
    except OSError:
        return None
    if not resolved.is_relative_to(root):
        return None
    return resolved


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# W2 Operation Handlers
# ---------------------------------------------------------------------------

def _op_verify_target_root(ctx: ExecutionContext, inp: dict[str, Any]) -> dict[str, Any]:
    target_id = inp["target"]
    try:
        target_desc = ctx.resolve_target(target_id)
    except Exception as exc:
        raise PrerequisiteUnavailableError("target_not_registered") from exc
    if target_desc.local_root is None:
        raise PrerequisiteUnavailableError("target_has_no_local_root")
    raw_root = target_desc.local_root
    if raw_root.is_symlink() or not raw_root.is_dir():
        raise PrerequisiteUnavailableError("target_directory_missing")
    resolved = raw_root.resolve()
    has_git = (resolved / ".git").exists()
    has_readme = (resolved / "README.md").is_file()
    if not has_git and not has_readme:
        raise PrerequisiteUnavailableError("target_marker_missing")
    return {
        "target_id": target_id,
        "has_git_metadata": has_git,
        "fact": fact(
            "local_target_registry",
            target_id,
            {
                "target_id": target_id,
                "read_only": True,
                "data_class": target_desc.data_class,
                "has_git_metadata": has_git,
                "has_readme": has_readme,
            },
            now_fn=ctx.now_utc,
        ),
    }


def _resolve_git_executable() -> Path:
    found = shutil.which("git")
    if not found:
        raise Unavailable("git_executable_missing")
    return Path(found).resolve()


def _op_git_worktree_posture(ctx: ExecutionContext, inp: dict[str, Any]) -> dict[str, Any]:
    """Class B constrained subprocess operation inspecting local Git HEAD and worktree cleanliness inside a Job Object."""
    target_id = inp["target_id"]
    if not inp["has_git_metadata"]:
        return {"fact": fact("local_git_worktree", target_id, reason="git_metadata_absent", now_fn=ctx.now_utc)}

    target_root = ctx.resolve_target(target_id).local_root
    assert target_root is not None
    root = target_root.resolve()
    try:
        git_exe = _resolve_git_executable()
    except Unavailable as exc:
        return {"fact": fact("local_git_worktree", target_id, reason=str(exc), now_fn=ctx.now_utc)}

    env_map = MappingProxyType(git_environment())

    def run_git_args(*git_args: str, allow_rc_one: bool = False) -> tuple[bytes, bool]:
        outcome = run_managed_subprocess(
            ctx,
            ManagedCommandSpec(
                executable=git_exe,
                args=("-C", str(root), *git_args),
                cwd=root,
                env_profile_name="git",
                env=env_map,
                runtime_timeout_seconds=min(4.0, ctx.budget.command_deadline_seconds),
            ),
        )
        if outcome.cancelled:
            raise Unavailable("request_cancelled")
        if outcome.timed_out:
            raise Unavailable("command_deadline")
        if not outcome.verified_tree_cleanup:
            raise RuntimeError("unverified_class_b_cleanup")
        allowed = (0, 1) if allow_rc_one else (0,)
        if outcome.returncode not in allowed or outcome.stdout_truncated:
            raise Unavailable("git_command_failed")
        return outcome.stdout, outcome.verified_tree_cleanup

    try:
        head_raw, _ = run_git_args("rev-parse", "--verify", "HEAD")
        head_sha = head_raw.decode("ascii", errors="replace").strip()
        if not SHA.fullmatch(head_sha):
            raise Unavailable("invalid_head_sha")
        branch_raw, _ = run_git_args("symbolic-ref", "--quiet", "--short", "HEAD", allow_rc_one=True)
        branch = branch_raw.decode("utf-8", errors="replace").strip() or None
        status_raw, _ = run_git_args("status", "--porcelain=v2", "-z", "-uall", "--ignored=no")
        counts = parse_git_porcelain_v2_counts(status_raw)
        clean_tracked = counts["staged"] == 0 and counts["unstaged"] == 0 and counts["conflicted"] == 0
        return {
            "fact": fact(
                "local_git_worktree",
                target_id,
                {
                    "head_sha": head_sha,
                    "branch": branch,
                    "counts": counts,
                    "clean_tracked": clean_tracked,
                    "clean_all": clean_tracked and counts["untracked"] == 0,
                },
                now_fn=ctx.now_utc,
            )
        }
    except Unavailable as exc:
        if ctx.is_cancelled():
            raise
        return {"fact": fact("local_git_worktree", target_id, reason=str(exc), now_fn=ctx.now_utc)}


def _audit_ci_files(root: Path) -> dict[str, Any]:
    wf_dir = root / ".github" / "workflows"
    if not wf_dir.exists():
        return {
            "workflow_files": 0,
            "action_uses_total": 0,
            "unpinned_actions": [],
            "missing_persist_credentials_false": [],
            "broad_permissions": [],
            "truncated": False,
        }
    if wf_dir.is_symlink() or not wf_dir.is_dir():
        raise Unavailable("unsafe_workflows_directory")

    candidates = sorted(
        [p for p in wf_dir.iterdir() if p.suffix in (".yml", ".yaml")],
        key=lambda p: p.name,
    )
    truncated = len(candidates) > MAX_WORKFLOW_FILES
    files = candidates[:MAX_WORKFLOW_FILES]

    total_uses = 0
    unpinned: list[dict[str, str]] = []
    missing_persist_false: list[str] = []
    broad_perms: list[str] = []

    for wf_path in files:
        if wf_path.is_symlink() or not wf_path.is_file():
            raise Unavailable("unsafe_workflow_file")
        raw = wf_path.read_bytes()
        if len(raw) > 256 * 1024:
            truncated = True
            continue
        text = raw.decode("utf-8", errors="replace")
        rel_name = f".github/workflows/{wf_path.name}"

        # Check permissions block
        if not re.search(r"(?m)^permissions:\s*", text):
            broad_perms.append(f"{rel_name}:missing_permissions_block")
        elif re.search(r"(?mi)^\s*(?:permissions:\s*write-all|[a-z_-]+:\s*write)\b", text):
            broad_perms.append(f"{rel_name}:write_permission_declared")

        for match in _USES_RE.finditer(text):
            ref = match.group(1)
            total_uses += 1
            if ref.startswith("./"):
                continue
            if not _PINNED_ACTION_RE.fullmatch(ref):
                unpinned.append({"workflow": rel_name, "uses": ref[:160]})
            if ref.startswith("actions/checkout@"):
                window = text[match.end() : match.end() + 320]
                if not re.search(r"persist-credentials:\s*false\b", window):
                    missing_persist_false.append(rel_name)

    return {
        "workflow_files": len(files),
        "action_uses_total": total_uses,
        "unpinned_actions": unpinned[:MAX_FINDINGS],
        "missing_persist_credentials_false": sorted(set(missing_persist_false))[:MAX_FINDINGS],
        "broad_permissions": broad_perms[:MAX_FINDINGS],
        "truncated": truncated,
    }


def _op_audit_ci_workflows(ctx: ExecutionContext, inp: dict[str, Any]) -> dict[str, Any]:
    target_id = inp["target_id"]
    root = ctx.resolve_target(target_id).local_root
    assert root is not None
    try:
        summary = _audit_ci_files(root.resolve())
        return {
            "fact": fact(
                "local_ci_workflow_audit",
                target_id,
                summary,
                status="partial" if summary["truncated"] else "observed",
                now_fn=ctx.now_utc,
            )
        }
    except Unavailable as exc:
        return {"fact": fact("local_ci_workflow_audit", target_id, reason=str(exc), now_fn=ctx.now_utc)}


def _discover_manifests(root: Path) -> list[tuple[str, Path, Path]]:
    """Return sorted `(rel_manifest_name, manifest_path, base_dir)` tuples within fixed safe locations."""
    found: list[tuple[str, Path, Path]] = []
    candidates = [
        ("MANIFEST.sha256", root / "MANIFEST.sha256", root),
        ("outputs/stage-1.15/historical.sha256", root / "outputs" / "stage-1.15" / "historical.sha256", root),
    ]
    manifests_dir = root / "manifests"
    if manifests_dir.is_dir() and not manifests_dir.is_symlink():
        for p in sorted(manifests_dir.glob("*.sha256"), key=lambda item: item.name):
            if p.is_file() and not p.is_symlink():
                candidates.append((f"manifests/{p.name}", p, root))
    for rel_name, path, base_dir in candidates:
        if path.is_file() and not path.is_symlink() and _safe_contained_path(root, rel_name) is not None:
            found.append((rel_name, path, base_dir))
    return found


def _audit_manifests_on_disk(root: Path) -> dict[str, Any]:
    manifests = _discover_manifests(root)
    entries_verified = 0
    mismatched: list[dict[str, str]] = []
    missing: list[dict[str, str]] = []
    unsafe: list[dict[str, str]] = []
    malformed: list[str] = []
    truncated = False

    for rel_manifest, mpath, base_dir in manifests:
        lines = mpath.read_text(encoding="utf-8", errors="replace").splitlines()
        for line_no, line in enumerate(lines, start=1):
            if not line.strip():
                continue
            if entries_verified + len(mismatched) + len(missing) + len(unsafe) >= MAX_MANIFEST_ENTRIES:
                truncated = True
                break
            m = _MANIFEST_LINE_RE.fullmatch(line)
            if m is None:
                malformed.append(f"{rel_manifest}:{line_no}")
                continue
            expected_sha, target_rel = m.group(1), m.group(2)
            safe_target = _safe_contained_path(base_dir, target_rel)
            if safe_target is None:
                unsafe.append({"manifest": rel_manifest, "path": target_rel[:160]})
                continue
            if not safe_target.is_file():
                missing.append({"manifest": rel_manifest, "path": target_rel[:160]})
                continue
            actual_sha = _sha256_file(safe_target)
            if actual_sha != expected_sha:
                mismatched.append({
                    "manifest": rel_manifest,
                    "path": target_rel[:160],
                    "expected": expected_sha,
                    "actual": actual_sha,
                })
            else:
                entries_verified += 1
        if truncated:
            break

    return {
        "manifests_checked": [m[0] for m in manifests],
        "entries_verified": entries_verified,
        "mismatched_entries": mismatched[:MAX_FINDINGS],
        "missing_entries": missing[:MAX_FINDINGS],
        "unsafe_paths": unsafe[:MAX_FINDINGS],
        "malformed_lines": malformed[:MAX_FINDINGS],
        "truncated": truncated,
    }


def _op_audit_sha256_manifests(ctx: ExecutionContext, inp: dict[str, Any]) -> dict[str, Any]:
    target_id = inp["target_id"]
    root = ctx.resolve_target(target_id).local_root
    assert root is not None
    summary = _audit_manifests_on_disk(root.resolve())
    return {
        "fact": fact(
            "local_sha256_manifest_audit",
            target_id,
            summary,
            status="partial" if summary["truncated"] else "observed",
            now_fn=ctx.now_utc,
        )
    }


def _audit_zips_on_disk(root: Path) -> dict[str, Any]:
    out_dir = root / "outputs"
    if not out_dir.is_dir() or out_dir.is_symlink():
        return {
            "archives_checked": 0,
            "members_inspected": 0,
            "unsafe_members": [],
            "duplicate_members": [],
            "manifest_mismatches": [],
            "corrupt_archives": [],
            "non_deterministic_timestamps": 0,
            "truncated": False,
        }

    all_zips = sorted(
        [p for p in out_dir.glob("*.zip") if p.is_file() and not p.is_symlink()],
        key=lambda p: p.name,
    )
    truncated = len(all_zips) > MAX_ZIP_ARCHIVES
    zips = all_zips[:MAX_ZIP_ARCHIVES]

    members_inspected = 0
    unsafe_members: list[dict[str, str]] = []
    duplicate_members: list[dict[str, str]] = []
    manifest_mismatches: list[dict[str, str]] = []
    corrupt_archives: list[str] = []
    non_det_ts = 0

    for zpath in zips:
        rel_zip = f"outputs/{zpath.name}"
        try:
            with zipfile.ZipFile(zpath, "r") as zf:
                infos = zf.infolist()
                if len(infos) > MAX_ZIP_MEMBERS:
                    truncated = True
                    infos = infos[:MAX_ZIP_MEMBERS]
                seen_names: set[str] = set()
                member_digests: dict[str, str] = {}
                embedded_manifests: list[tuple[str, str]] = []

                for info in infos:
                    members_inspected += 1
                    name = info.filename
                    if name in seen_names:
                        duplicate_members.append({"archive": rel_zip, "member": name[:160]})
                    seen_names.add(name)

                    if "\\" in name or name.startswith("/") or ":" in name or ".." in PurePosixPath(name).parts:
                        unsafe_members.append({"archive": rel_zip, "member": name[:160]})
                        continue
                    if info.date_time != (1980, 1, 1, 0, 0, 0):
                        non_det_ts += 1
                    if info.is_dir():
                        continue
                    with zf.open(info, "r") as stream:
                        h = hashlib.sha256()
                        while chunk := stream.read(65536):
                            h.update(chunk)
                        digest = h.hexdigest()
                    member_digests[name] = digest
                    if name == "MANIFEST.sha256" or name.endswith("/MANIFEST.sha256"):
                        prefix = name[: -len("MANIFEST.sha256")]
                        text = zf.read(info).decode("utf-8", errors="replace")
                        embedded_manifests.append((prefix, text))

                for prefix, mtext in embedded_manifests:
                    for line in mtext.splitlines():
                        if not line.strip():
                            continue
                        m = _MANIFEST_LINE_RE.fullmatch(line)
                        if m is None:
                            manifest_mismatches.append({"archive": rel_zip, "member": "<malformed_manifest_line>"})
                            continue
                        exp_sha, rel_member = m.group(1), m.group(2)
                        full_member = f"{prefix}{rel_member}"
                        if member_digests.get(full_member) != exp_sha:
                            manifest_mismatches.append({"archive": rel_zip, "member": full_member[:160]})
        except (zipfile.BadZipFile, OSError):
            corrupt_archives.append(rel_zip)

    return {
        "archives_checked": len(zips),
        "members_inspected": members_inspected,
        "unsafe_members": unsafe_members[:MAX_FINDINGS],
        "duplicate_members": duplicate_members[:MAX_FINDINGS],
        "manifest_mismatches": manifest_mismatches[:MAX_FINDINGS],
        "corrupt_archives": corrupt_archives[:MAX_FINDINGS],
        "non_deterministic_timestamps": non_det_ts,
        "truncated": truncated,
    }


def _op_audit_zip_distributions(ctx: ExecutionContext, inp: dict[str, Any]) -> dict[str, Any]:
    target_id = inp["target_id"]
    root = ctx.resolve_target(target_id).local_root
    assert root is not None
    summary = _audit_zips_on_disk(root.resolve())
    return {
        "fact": fact(
            "local_zip_distribution_audit",
            target_id,
            summary,
            status="partial" if summary["truncated"] else "observed",
            now_fn=ctx.now_utc,
        )
    }


def _audit_markdown_links_on_disk(root: Path) -> dict[str, Any]:
    md_files: list[Path] = []
    for top_name in ("AGENTS.md", "README.md"):
        candidate = root / top_name
        if candidate.is_file() and not candidate.is_symlink():
            md_files.append(candidate)
    docs_dir = root / "docs"
    if docs_dir.is_dir() and not docs_dir.is_symlink():
        for doc_path in sorted(docs_dir.glob("*.md"), key=lambda p: p.name):
            if doc_path.is_file() and not doc_path.is_symlink():
                md_files.append(doc_path)

    truncated = len(md_files) > MAX_MARKDOWN_FILES
    selected = md_files[:MAX_MARKDOWN_FILES]
    links_checked = 0
    broken_links: list[dict[str, str]] = []
    escaped_links: list[dict[str, str]] = []

    for md_path in selected:
        raw = md_path.read_bytes()
        if len(raw) > 256 * 1024:
            truncated = True
            continue
        rel_doc = md_path.relative_to(root).as_posix()
        stripped = _FENCED_CODE_RE.sub("", raw.decode("utf-8", errors="replace"))
        for raw_target in _MD_LINK_RE.findall(stripped):
            clean = raw_target.strip().strip("<>").split("#", 1)[0].strip()
            if not clean or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", clean):
                continue
            links_checked += 1
            candidate_target = (md_path.parent / clean).resolve()
            if not candidate_target.is_relative_to(root):
                escaped_links.append({"doc": rel_doc, "target": clean[:160]})
            elif not candidate_target.exists():
                broken_links.append({"doc": rel_doc, "target": clean[:160]})

    return {
        "files_checked": len(selected),
        "links_checked": links_checked,
        "broken_links": broken_links[:MAX_FINDINGS],
        "escaped_links": escaped_links[:MAX_FINDINGS],
        "truncated": truncated,
    }


def _op_audit_markdown_links(ctx: ExecutionContext, inp: dict[str, Any]) -> dict[str, Any]:
    target_id = inp["target_id"]
    root = ctx.resolve_target(target_id).local_root
    assert root is not None
    summary = _audit_markdown_links_on_disk(root.resolve())
    return {
        "fact": fact(
            "local_markdown_link_audit",
            target_id,
            summary,
            status="partial" if summary["truncated"] else "observed",
            now_fn=ctx.now_utc,
        )
    }


def _extract_fact_from_disp(disp: dict[str, Any], fallback_source: str, target_id: str, now_fn) -> dict[str, Any]:
    if disp["state"] == "SUCCEEDED" and isinstance(disp.get("output"), dict) and "fact" in disp["output"]:
        return disp["output"]["fact"]
    reason = disp.get("failure_reason") or f"step_{disp['state'].lower()}"
    return fact(fallback_source, target_id, reason=reason, now_fn=now_fn)


def _op_reconcile_w2_report(ctx: ExecutionContext, inp: dict[str, Any]) -> dict[str, Any]:
    target_id = inp["target"]
    now_fn = ctx.now_utc

    ident_disp = inp["target_identity"]
    if ident_disp["state"] == "SUCCEEDED" and isinstance(ident_disp.get("output"), dict):
        f_identity = ident_disp["output"]["fact"]
    else:
        f_identity = fact("local_target_registry", target_id, reason=ident_disp.get("failure_reason") or "target_unverified", now_fn=now_fn)

    f_git = _extract_fact_from_disp(inp["git_posture"], "local_git_worktree", target_id, now_fn)
    f_ci = _extract_fact_from_disp(inp["ci_workflows"], "local_ci_workflow_audit", target_id, now_fn)
    f_sha = _extract_fact_from_disp(inp["sha256_manifests"], "local_sha256_manifest_audit", target_id, now_fn)
    f_zip = _extract_fact_from_disp(inp["zip_distributions"], "local_zip_distribution_audit", target_id, now_fn)
    f_doc = _extract_fact_from_disp(inp["markdown_links"], "local_markdown_link_audit", target_id, now_fn)

    findings: list[dict[str, Any]] = []
    if f_ci["status"] != "unavailable":
        ci_val = f_ci["value"]
        for item in ci_val["unpinned_actions"]:
            findings.append({"category": "ci_unpinned_action", "detail": item})
        for wf_name in ci_val["missing_persist_credentials_false"]:
            findings.append({"category": "ci_missing_persist_credentials_false", "workflow": wf_name})
        for perm in ci_val["broad_permissions"]:
            findings.append({"category": "ci_broad_permissions", "detail": perm})

    if f_sha["status"] != "unavailable":
        sha_val = f_sha["value"]
        for item in sha_val["mismatched_entries"]:
            findings.append({"category": "manifest_hash_mismatch", "detail": item})
        for item in sha_val["missing_entries"]:
            findings.append({"category": "manifest_missing_file", "detail": item})
        for item in sha_val["unsafe_paths"]:
            findings.append({"category": "manifest_unsafe_path", "detail": item})
        for item in sha_val["malformed_lines"]:
            findings.append({"category": "manifest_malformed_line", "detail": item})

    if f_zip["status"] != "unavailable":
        zip_val = f_zip["value"]
        for item in zip_val["unsafe_members"]:
            findings.append({"category": "zip_unsafe_member", "detail": item})
        for item in zip_val["duplicate_members"]:
            findings.append({"category": "zip_duplicate_member", "detail": item})
        for item in zip_val["manifest_mismatches"]:
            findings.append({"category": "zip_manifest_mismatch", "detail": item})
        for arc in zip_val["corrupt_archives"]:
            findings.append({"category": "zip_corrupt_archive", "archive": arc})

    if f_doc["status"] != "unavailable":
        doc_val = f_doc["value"]
        for item in doc_val["broken_links"]:
            findings.append({"category": "doc_broken_link", "detail": item})
        for item in doc_val["escaped_links"]:
            findings.append({"category": "doc_escaped_link", "detail": item})

    core_audits = (f_identity, f_ci, f_sha, f_zip, f_doc)
    all_core_observed = all(section["status"] == "observed" for section in core_audits)
    any_core_available = any(section["status"] != "unavailable" for section in core_audits)

    if not any_core_available:
        f_findings = fact("release_integrity_reconciler", target_id, reason="audit_inputs_unavailable", now_fn=now_fn)
        verdict_label = "unavailable"
        f_verdict = fact("release_integrity_reconciler", target_id, reason="audit_inputs_unavailable", now_fn=now_fn)
    else:
        truncated_findings = len(findings) > MAX_FINDINGS
        findings_status = "observed" if all_core_observed and not truncated_findings else "partial"
        f_findings = fact(
            "release_integrity_reconciler",
            target_id,
            {
                "total_findings": len(findings),
                "items": findings[:MAX_FINDINGS],
                "truncated": truncated_findings,
            },
            status=findings_status,
            now_fn=now_fn,
        )
        if findings:
            verdict_label = "findings_present"
        elif all_core_observed:
            verdict_label = "clean"
        else:
            verdict_label = "incomplete_coverage"
        f_verdict = fact(
            "release_integrity_reconciler",
            target_id,
            {
                "verdict": verdict_label,
                "finding_count": len(findings),
                "git_posture_status": f_git["status"],
                "core_audits_complete": all_core_observed,
            },
            status=findings_status,
            now_fn=now_fn,
        )

    facts_out = display_facts({
        "01_target_identity": f_identity,
        "02_git_posture": f_git,
        "03_ci_supply_chain": f_ci,
        "04_sha256_manifests": f_sha,
        "05_zip_distributions": f_zip,
        "06_doc_link_closure": f_doc,
        "07_policy_findings": f_findings,
        "08_release_verdict": f_verdict,
    })
    overall_status = "OK" if all_core_observed and f_identity["status"] == "observed" else "PARTIAL"
    return {
        "contract": W2_CONTRACT,
        "status": overall_status,
        "target": target_id,
        "facts": facts_out,
    }


# ---------------------------------------------------------------------------
# W2 Descriptors, Workflow Definition, and Standalone Independent Oracle
# ---------------------------------------------------------------------------

def build_w2_operations(*, target_scope: str = W2_DEFAULT_TARGET) -> tuple[OperationDescriptor, ...]:
    """Build the 7 statically registered Stage 2.3 operations (including Class B Git posture)."""
    in_verified_target = {
        "type": "object",
        "additionalProperties": False,
        "required": ["target_id"],
        "properties": {"target_id": {"type": "string", "minLength": 2, "maxLength": 128}},
    }
    pure_fs_bounds = ResourceBounds(
        max_input_bytes=4096,
        max_output_bytes=64 * 1024,
        max_duration_seconds=4.0,
        max_subprocesses=0,
        trust_class="class_a_trusted_in_process",
        enforcement_mode="cooperative_in_process",
    )
    class_b_git_bounds = ResourceBounds(
        max_input_bytes=4096,
        max_output_bytes=32 * 1024,
        max_duration_seconds=4.0,
        max_subprocesses=3,
        trust_class="class_b_constrained_subprocess",
        enforcement_mode="hard_enforced_os_subprocess",
    )

    return (
        OperationDescriptor(
            operation_id="wpai.w2.verify_target_root",
            version=W2_OPERATION_VERSION,
            description="Verify registered read-only local repository/release target directory containment and markers.",
            input_schema=W2_WORKFLOW_INPUT_SCHEMA,
            output_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["target_id", "has_git_metadata", "fact"],
                "properties": {
                    "target_id": {"type": "string", "minLength": 2, "maxLength": 128},
                    "has_git_metadata": {"type": "boolean"},
                    "fact": FACT_SCHEMA,
                },
            },
            access_class="read_only_local",
            capabilities=("local.fs.read",),
            target_scope=target_scope,
            resources=pure_fs_bounds,
            handler=_op_verify_target_root,
            error_behavior="prerequisite_gate",
            cancellation_behavior="cooperative_check",
            evidence_behavior="emits_provenance_fact",
            data_class="public_metadata",
        ),
        OperationDescriptor(
            operation_id="wpai.w2.git_worktree_posture",
            version=W2_OPERATION_VERSION,
            description="Inspect local Git HEAD, branch, and porcelain status inside a Class B OS Job Object.",
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["target_id", "has_git_metadata"],
                "properties": {
                    "target_id": {"type": "string", "minLength": 2, "maxLength": 128},
                    "has_git_metadata": {"type": "boolean"},
                },
            },
            output_schema=FACT_ENVELOPE_SCHEMA,
            access_class="read_only_local",
            capabilities=("local.git.read", "process.git.exec"),
            target_scope=target_scope,
            resources=class_b_git_bounds,
            handler=_op_git_worktree_posture,
            error_behavior="fact_disposition",
            cancellation_behavior="os_job_tree_kill",
            evidence_behavior="emits_provenance_fact",
            data_class="public_metadata",
        ),
        OperationDescriptor(
            operation_id="wpai.w2.audit_ci_workflows",
            version=W2_OPERATION_VERSION,
            description="Audit GitHub Actions workflows for full-SHA action pins, read-only permissions, and credential persistence.",
            input_schema=in_verified_target,
            output_schema=FACT_ENVELOPE_SCHEMA,
            access_class="read_only_local",
            capabilities=("local.fs.read",),
            target_scope=target_scope,
            resources=pure_fs_bounds,
            handler=_op_audit_ci_workflows,
            error_behavior="fact_disposition",
            cancellation_behavior="cooperative_check",
            evidence_behavior="emits_provenance_fact",
            data_class="public_metadata",
        ),
        OperationDescriptor(
            operation_id="wpai.w2.audit_sha256_manifests",
            version=W2_OPERATION_VERSION,
            description="Verify SHA-256 manifest files on disk for safe containment, file presence, and byte-exact digests.",
            input_schema=in_verified_target,
            output_schema=FACT_ENVELOPE_SCHEMA,
            access_class="read_only_local",
            capabilities=("local.fs.read",),
            target_scope=target_scope,
            resources=pure_fs_bounds,
            handler=_op_audit_sha256_manifests,
            error_behavior="fact_disposition",
            cancellation_behavior="cooperative_check",
            evidence_behavior="emits_provenance_fact",
            data_class="public_metadata",
        ),
        OperationDescriptor(
            operation_id="wpai.w2.audit_zip_distributions",
            version=W2_OPERATION_VERSION,
            description="Inspect packaged ZIP distributions in memory for member safety, determinism, and embedded manifest parity.",
            input_schema=in_verified_target,
            output_schema=FACT_ENVELOPE_SCHEMA,
            access_class="read_only_local",
            capabilities=("local.fs.read",),
            target_scope=target_scope,
            resources=pure_fs_bounds,
            handler=_op_audit_zip_distributions,
            error_behavior="fact_disposition",
            cancellation_behavior="cooperative_check",
            evidence_behavior="emits_provenance_fact",
            data_class="public_metadata",
        ),
        OperationDescriptor(
            operation_id="wpai.w2.audit_markdown_links",
            version=W2_OPERATION_VERSION,
            description="Verify relative local Markdown links in README, AGENTS, and docs resolve inside the target root.",
            input_schema=in_verified_target,
            output_schema=FACT_ENVELOPE_SCHEMA,
            access_class="read_only_local",
            capabilities=("local.fs.read",),
            target_scope=target_scope,
            resources=pure_fs_bounds,
            handler=_op_audit_markdown_links,
            error_behavior="fact_disposition",
            cancellation_behavior="cooperative_check",
            evidence_behavior="emits_provenance_fact",
            data_class="public_metadata",
        ),
        OperationDescriptor(
            operation_id="wpai.w2.reconcile_release_integrity",
            version=W2_OPERATION_VERSION,
            description="Reconcile parallel W2 audit branches into the canonical 8-field wpai.release_integrity.v1 report.",
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "target",
                    "target_identity",
                    "git_posture",
                    "ci_workflows",
                    "sha256_manifests",
                    "zip_distributions",
                    "markdown_links",
                ],
                "properties": {
                    "target": {"type": "string", "minLength": 2, "maxLength": 128},
                    "target_identity": STEP_DISPOSITION_SCHEMA,
                    "git_posture": STEP_DISPOSITION_SCHEMA,
                    "ci_workflows": STEP_DISPOSITION_SCHEMA,
                    "sha256_manifests": STEP_DISPOSITION_SCHEMA,
                    "zip_distributions": STEP_DISPOSITION_SCHEMA,
                    "markdown_links": STEP_DISPOSITION_SCHEMA,
                },
            },
            output_schema=W2_WORKFLOW_OUTPUT_SCHEMA,
            access_class="pure_transform",
            capabilities=("transform.pure", "evidence.project"),
            target_scope="internal",
            resources=ResourceBounds(
                max_input_bytes=96 * 1024,
                max_output_bytes=96 * 1024,
                max_duration_seconds=2.0,
                max_subprocesses=0,
                trust_class="class_a_trusted_in_process",
                enforcement_mode="cooperative_in_process",
            ),
            handler=_op_reconcile_w2_report,
            error_behavior="strict_fail",
            cancellation_behavior="cooperative_check",
            evidence_behavior="derived_projection",
            data_class="derived_summary",
        ),
    )


def build_w2_workflow_definition(*, allowed_targets: tuple[str, ...] = (W2_DEFAULT_TARGET,)) -> WorkflowDefinition:
    """Construct the 7-step W2 release-integrity DAG with 5 parallel post-identity inspection branches."""
    steps = (
        WorkflowStep(
            step_id="s01_verify_target",
            operation_id="wpai.w2.verify_target_root",
            operation_version=W2_OPERATION_VERSION,
            inputs={"target": WorkflowInputRef("target")},
        ),
        WorkflowStep(
            step_id="s02_git_posture",
            operation_id="wpai.w2.git_worktree_posture",
            operation_version=W2_OPERATION_VERSION,
            depends_on=("s01_verify_target",),
            inputs={
                "target_id": StepOutputRef("s01_verify_target", "target_id"),
                "has_git_metadata": StepOutputRef("s01_verify_target", "has_git_metadata"),
            },
        ),
        WorkflowStep(
            step_id="s03_ci_workflows",
            operation_id="wpai.w2.audit_ci_workflows",
            operation_version=W2_OPERATION_VERSION,
            depends_on=("s01_verify_target",),
            inputs={"target_id": StepOutputRef("s01_verify_target", "target_id")},
        ),
        WorkflowStep(
            step_id="s04_sha256_manifests",
            operation_id="wpai.w2.audit_sha256_manifests",
            operation_version=W2_OPERATION_VERSION,
            depends_on=("s01_verify_target",),
            inputs={"target_id": StepOutputRef("s01_verify_target", "target_id")},
        ),
        WorkflowStep(
            step_id="s05_zip_distributions",
            operation_id="wpai.w2.audit_zip_distributions",
            operation_version=W2_OPERATION_VERSION,
            depends_on=("s01_verify_target",),
            inputs={"target_id": StepOutputRef("s01_verify_target", "target_id")},
        ),
        WorkflowStep(
            step_id="s06_markdown_links",
            operation_id="wpai.w2.audit_markdown_links",
            operation_version=W2_OPERATION_VERSION,
            depends_on=("s01_verify_target",),
            inputs={"target_id": StepOutputRef("s01_verify_target", "target_id")},
        ),
        WorkflowStep(
            step_id="s07_reconcile_integrity",
            operation_id="wpai.w2.reconcile_release_integrity",
            operation_version=W2_OPERATION_VERSION,
            depends_on=(
                DependencySpec("s01_verify_target", mode="settled"),
                DependencySpec("s02_git_posture", mode="settled"),
                DependencySpec("s03_ci_workflows", mode="settled"),
                DependencySpec("s04_sha256_manifests", mode="settled"),
                DependencySpec("s05_zip_distributions", mode="settled"),
                DependencySpec("s06_markdown_links", mode="settled"),
            ),
            inputs={
                "target": WorkflowInputRef("target"),
                "target_identity": StepDispositionRef("s01_verify_target"),
                "git_posture": StepDispositionRef("s02_git_posture"),
                "ci_workflows": StepDispositionRef("s03_ci_workflows"),
                "sha256_manifests": StepDispositionRef("s04_sha256_manifests"),
                "zip_distributions": StepDispositionRef("s05_zip_distributions"),
                "markdown_links": StepDispositionRef("s06_markdown_links"),
            },
        ),
    )

    return WorkflowDefinition(
        workflow_id=W2_WORKFLOW_ID,
        version=W2_WORKFLOW_VERSION,
        description="W2 offline release, manifest, CI supply-chain, archive, and documentation link integrity workflow.",
        input_schema=W2_WORKFLOW_INPUT_SCHEMA,
        output_schema=W2_WORKFLOW_OUTPUT_SCHEMA,
        allowed_targets=allowed_targets,
        target_input_field="target",
        allowed_capabilities=(
            "local.fs.read",
            "local.git.read",
            "process.git.exec",
            "transform.pure",
            "evidence.project",
        ),
        budget=WorkflowBudget(
            deadline_seconds=24.0,
            command_deadline_seconds=4.0,
            cleanup_grace_seconds=2.0,
            max_active_steps=6,
            max_subprocesses=8,
            max_capture_bytes=512 * 1024,
            max_result_bytes=96 * 1024,
        ),
        steps=steps,
        output_step_id="s07_reconcile_integrity",
    )


def compute_independent_w2_oracle(root: Path) -> dict[str, Any]:
    """Standalone expected-result oracle for W2 constructed independently of ExecutionHost and step handlers."""
    resolved = root.resolve()
    has_git = (resolved / ".git").exists()

    # 1. Independent CI check
    ci_unpinned = 0
    ci_missing_persist = 0
    ci_broad_perms = 0
    wf_dir = resolved / ".github" / "workflows"
    if wf_dir.is_dir() and not wf_dir.is_symlink():
        for wf in sorted(wf_dir.iterdir(), key=lambda p: p.name)[:MAX_WORKFLOW_FILES]:
            if wf.suffix not in (".yml", ".yaml") or not wf.is_file() or wf.is_symlink():
                continue
            body = wf.read_text(encoding="utf-8", errors="replace")
            if not re.search(r"(?m)^permissions:\s*", body) or re.search(
                r"(?mi)^\s*(?:permissions:\s*write-all|[a-z_-]+:\s*write)\b", body
            ):
                ci_broad_perms += 1
            checkout_missing = False
            for m in _USES_RE.finditer(body):
                ref = m.group(1)
                if not ref.startswith("./") and not _PINNED_ACTION_RE.fullmatch(ref):
                    ci_unpinned += 1
                if ref.startswith("actions/checkout@"):
                    if not re.search(r"persist-credentials:\s*false\b", body[m.end() : m.end() + 320]):
                        checkout_missing = True
            if checkout_missing:
                ci_missing_persist += 1

    # 2. Independent manifest check
    manifest_verified = 0
    manifest_errors = 0
    for _rel, mpath, base in _discover_manifests(resolved):
        for line in mpath.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            m = _MANIFEST_LINE_RE.fullmatch(line)
            if m is None:
                manifest_errors += 1
                continue
            exp, rel_t = m.group(1), m.group(2)
            target_p = _safe_contained_path(base, rel_t)
            if target_p is None or not target_p.is_file() or _sha256_file(target_p) != exp:
                manifest_errors += 1
            else:
                manifest_verified += 1

    # 3. Independent ZIP check
    zip_errors = 0
    zip_checked = 0
    out_dir = resolved / "outputs"
    if out_dir.is_dir() and not out_dir.is_symlink():
        for zp in sorted(out_dir.glob("*.zip"), key=lambda p: p.name)[:MAX_ZIP_ARCHIVES]:
            if not zp.is_file() or zp.is_symlink():
                continue
            zip_checked += 1
            try:
                with zipfile.ZipFile(zp, "r") as zf:
                    names = [i.filename for i in zf.infolist()]
                    if len(names) != len(set(names)):
                        zip_errors += len(names) - len(set(names))
                    digests: dict[str, str] = {}
                    manifests_in_zip: list[tuple[str, str]] = []
                    for info in zf.infolist():
                        nm = info.filename
                        if "\\" in nm or nm.startswith("/") or ":" in nm or ".." in PurePosixPath(nm).parts:
                            zip_errors += 1
                            continue
                        if not info.is_dir():
                            digests[nm] = hashlib.sha256(zf.read(info)).hexdigest()
                            if nm == "MANIFEST.sha256" or nm.endswith("/MANIFEST.sha256"):
                                manifests_in_zip.append((nm[: -len("MANIFEST.sha256")], zf.read(info).decode("utf-8", errors="replace")))
                    for pref, mtxt in manifests_in_zip:
                        for ln in mtxt.splitlines():
                            if not ln.strip():
                                continue
                            mm = _MANIFEST_LINE_RE.fullmatch(ln)
                            if mm is None or digests.get(f"{pref}{mm.group(2)}") != mm.group(1):
                                zip_errors += 1
            except (zipfile.BadZipFile, OSError):
                zip_errors += 1

    # 4. Independent Markdown link check
    doc_errors = 0
    md_list = [resolved / n for n in ("AGENTS.md", "README.md") if (resolved / n).is_file()]
    if (resolved / "docs").is_dir():
        md_list.extend(sorted((resolved / "docs").glob("*.md"), key=lambda p: p.name))
    for mp in md_list[:MAX_MARKDOWN_FILES]:
        stripped = _FENCED_CODE_RE.sub("", mp.read_text(encoding="utf-8", errors="replace"))
        for raw_t in _MD_LINK_RE.findall(stripped):
            clean = raw_t.strip().strip("<>").split("#", 1)[0].strip()
            if not clean or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", clean):
                continue
            tp = (mp.parent / clean).resolve()
            if not tp.is_relative_to(resolved) or not tp.exists():
                doc_errors += 1

    # 5. Optional Git HEAD check
    git_head = None
    if has_git and shutil.which("git"):
        proc = subprocess.run(
            ["git", "-C", str(resolved), "rev-parse", "--verify", "HEAD"],
            capture_output=True,
            text=True,
            env=git_environment(),
            check=False,
        )
        if proc.returncode == 0:
            git_head = proc.stdout.strip()

    total_findings = ci_unpinned + ci_missing_persist + ci_broad_perms + manifest_errors + zip_errors + doc_errors
    return {
        "has_git_metadata": has_git,
        "git_head_sha": git_head,
        "manifest_entries_verified": manifest_verified,
        "zip_archives_checked": zip_checked,
        "total_findings": total_findings,
        "verdict": "findings_present" if total_findings > 0 else "clean",
    }
