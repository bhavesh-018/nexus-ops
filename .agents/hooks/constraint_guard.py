"""PreToolUse hook for write_file/edit_file: enforces secret & No-Kubernetes guardrails."""

from __future__ import annotations

import json
import re
import sys
from typing import Any

K8S_PATH_PATTERN = re.compile(
    r"(^|/)(k8s|kubernetes|helm|charts)(/|$)|(^|/)chart\.ya?ml$", re.IGNORECASE
)
K8S_CONTENT_PATTERN = re.compile(
    r"apiVersion:\s*(apps/v1|v1|networking\.k8s\.io/|batch/v1).*?kind:\s*"
    r"(Deployment|StatefulSet|DaemonSet|Ingress|Pod|Service|ConfigMap|Secret|CronJob)\b",
    re.DOTALL,
)


def evaluate(payload: dict[str, Any]) -> dict[str, str]:
    args = payload.get("toolCall", {}).get("args", {})
    raw_path = str(args.get("Path") or args.get("TargetFile") or "")
    content = str(
        args.get("Content") or args.get("Replacement") or args.get("CodeContent") or ""
    )
    norm_path = raw_path.replace("\\", "/")
    lower_path = norm_path.lower()
    filename = lower_path.rsplit("/", 1)[-1]

    # Never block editing the hook/skill definitions themselves.
    if "/.agents/" in lower_path or lower_path.startswith(".agents/"):
        return {"decision": "allow"}

    # Guard local secret files (allow .env.example freely).
    if filename != ".env.example" and (
        filename == ".env"
        or filename.startswith(".env.")
        or filename.endswith((".pem", ".key", ".tfvars", ".tfstate"))
    ):
        return {
            "decision": "force_ask",
            "reason": f"Writing sensitive file '{filename}'. Confirm before modifying local secrets.",
        }

    # Enforce NexusOps hard constraint: No Kubernetes.
    is_doc = "/docs/" in lower_path or lower_path.startswith("docs/") or filename.endswith(".md")
    if not is_doc:
        if K8S_PATH_PATTERN.search(lower_path):
            return {
                "decision": "deny",
                "reason": "NexusOps hard constraint: No Kubernetes. Use Docker Compose locally and Terraform (EC2/RDS/S3/Lambda) on AWS.",
            }
        if filename.endswith((".yml", ".yaml")) and K8S_CONTENT_PATTERN.search(content):
            return {
                "decision": "deny",
                "reason": "NexusOps hard constraint: Kubernetes manifest detected. Use Docker Compose instead.",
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
