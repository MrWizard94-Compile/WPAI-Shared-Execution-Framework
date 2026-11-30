"""Shared provenance schemas, display normalization, Git status parsing, and named subprocess env profiles."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import re
from typing import Any


SHA = re.compile(r"[a-f0-9]{40}\Z")
SHA_PATTERN = r"[a-f0-9]{40}\Z"
TERMINAL_SEQUENCE = re.compile(
    r"(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]|"
    r"(?:\x1b\]|\x9d)[^\x07\x1b\x9c]*(?:\x07|\x1b\\|\x9c|$)"
)
LINE_SPACING = str.maketrans({char: " " for char in "\t\r\n\u2028\u2029"})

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
    """Remove terminal escape and control characters from untrusted repository/file strings."""
    if isinstance(value, dict):
        return {key: display_facts(item) for key, item in value.items()}
    if isinstance(value, list):
        return [display_facts(item) for item in value]
    if isinstance(value, str):
        return display_text(value)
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


def fact(source: str, target: Any, value: Any = None, *, reason: str | None = None, status: str | None = None, now_fn=utc_now) -> dict[str, Any]:
    if status is None:
        status = "unavailable" if reason else "observed"
    result: dict[str, Any] = {"status": status, "source": source, "target": target, "observed_at": now_fn()}
    if status != "unavailable":
        result["value"] = value
    if reason:
        result["reason"] = reason
    return result


def parse_git_porcelain_v2_counts(raw: bytes) -> dict[str, int]:
    """Parse `git status --porcelain=v2 -z` bytes into staged/unstaged/untracked/conflicted counts."""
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
