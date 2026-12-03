"""PreToolUse hook for run_command: enforces NexusOps Git and secret safety rules."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any


def _current_branch(cwd: str | None) -> str | None:
    if not cwd or not Path(cwd).exists():
        return None
    try:
        res = subprocess.run(
            ["git", "branch", "--show-current"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        return res.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def _is_staging_secret(cmd: str) -> str | None:
    if not re.search(r"\bgit\s+add\b", cmd):
        return None
    # Allow .env.example explicitly; block .env, .env.local, *.pem, *.tfstate, *.tfvars.
    tokens = re.findall(r"[^\s;\"'&|]+", cmd)
    for token in tokens:
        norm = token.replace("\\", "/").lower()
        name = norm.rsplit("/", 1)[-1]
        if name == ".env.example":
            continue
        if name == ".env" or name.startswith(".env."):
            return f"Blocked staging secret file '{token}'. Only '.env.example' may be committed."
        if name.endswith((".pem", ".tfvars", ".tfstate")) or ".tfstate." in name:
            return f"Blocked staging sensitive file '{token}'."
    return None


def _switches_off_main(cmd: str) -> bool:
    return bool(
        re.search(r"\bgit\s+(checkout\s+-b|switch\s+-c)\s+(?!main\b)\S+", cmd)
        or re.search(r"\bgit\s+(checkout|switch)\s+(?!main\b|-)\S+", cmd)
    )


def evaluate(payload: dict[str, Any], branch_override: str | None = None) -> dict[str, str]:
    args = payload.get("toolCall", {}).get("args", {})
    cmd = str(args.get("CommandLine", ""))
    if not cmd.strip():
        return {"decision": "allow"}

    secret_reason = _is_staging_secret(cmd)
    if secret_reason:
        return {"decision": "deny", "reason": secret_reason}

    # Block pushing directly to main (or master).
    if re.search(r"\bgit\s+push\b[^\n;|&]*\b(main|master)\b", cmd):
        return {
            "decision": "deny",
            "reason": "Direct push to 'main' is blocked. Push a feature/fix branch and open a PR.",
        }

    # Check destructive operations before general commit/push checks.
    if re.search(r"\bgit\s+push\b[^\n;|&]*(--force\b|--force-with-lease\b|-f\b)", cmd):
        return {
            "decision": "force_ask",
            "reason": "Force-pushing rewrites remote history. Confirm explicitly to proceed.",
        }
    if re.search(r"\bgit\s+reset\s+--hard\b", cmd):
        return {
            "decision": "force_ask",
            "reason": "'git reset --hard' discards uncommitted work. Confirm explicitly to proceed.",
        }
    if re.search(r"\bdocker\s+compose\s+down\b[^\n;|&]*(-v\b|--volumes\b)", cmd):
        return {
            "decision": "force_ask",
            "reason": "'docker compose down -v' wipes Postgres volumes. Confirm explicitly.",
        }

    branch = branch_override if branch_override is not None else _current_branch(payload.get("cwd"))
    if branch in {"main", "master"} and not _switches_off_main(cmd):
        if re.search(r"\bgit\s+commit\b", cmd):
            return {
                "decision": "deny",
                "reason": "Direct commits on 'main' are blocked. Create a feat/, fix/, or chore/ branch first.",
            }
        if re.search(r"\bgit\s+push\b", cmd):
            return {
                "decision": "deny",
                "reason": "Direct push while on 'main' is blocked. Use a feature/fix branch and PR.",
            }

    return {"decision": "allow"}


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        print(json.dumps({"decision": "allow"}))
        return
    print(json.dumps(evaluate(payload)))


if __name__ == "__main__":
    main()
