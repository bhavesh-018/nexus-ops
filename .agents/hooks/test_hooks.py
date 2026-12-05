"""Unit tests for NexusOps Antigravity lifecycle hooks."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(HOOKS_DIR))

import constraint_guard
import git_safety_guard


def _cmd_payload(cmd: str) -> dict:
    return {"toolCall": {"name": "run_command", "args": {"CommandLine": cmd}}, "cwd": "."}


def _file_payload(path: str, content: str = "") -> dict:
    return {"toolCall": {"name": "write_file", "args": {"Path": path, "Content": content}}}


class GitSafetyGuardTests(unittest.TestCase):
    def test_denies_commit_on_main(self) -> None:
        res = git_safety_guard.evaluate(_cmd_payload('git commit -m "oops"'), branch_override="main")
        self.assertEqual(res["decision"], "deny")

    def test_allows_commit_on_feature_branch(self) -> None:
        res = git_safety_guard.evaluate(
            _cmd_payload('git commit -m "feat: ok"'), branch_override="feat/sample-microservices"
        )
        self.assertEqual(res["decision"], "allow")

    def test_allows_chained_branch_switch_then_commit(self) -> None:
        res = git_safety_guard.evaluate(
            _cmd_payload('git checkout -b fix/bug; git commit -m "fix"'), branch_override="main"
        )
        self.assertEqual(res["decision"], "allow")

    def test_denies_direct_push_to_main(self) -> None:
        res = git_safety_guard.evaluate(
            _cmd_payload("git push origin main"), branch_override="feat/x"
        )
        self.assertEqual(res["decision"], "deny")

    def test_denies_staging_dotenv_but_allows_example(self) -> None:
        denied = git_safety_guard.evaluate(_cmd_payload("git add .env"), branch_override="feat/x")
        allowed = git_safety_guard.evaluate(
            _cmd_payload("git add .env.example"), branch_override="feat/x"
        )
        self.assertEqual(denied["decision"], "deny")
        self.assertEqual(allowed["decision"], "allow")

    def test_asks_before_destructive_commands(self) -> None:
        for cmd in ("git push --force origin feat/x", "git reset --hard HEAD~1", "docker compose down -v"):
            res = git_safety_guard.evaluate(_cmd_payload(cmd), branch_override="feat/x")
            self.assertEqual(res["decision"], "force_ask", msg=cmd)


class ConstraintGuardTests(unittest.TestCase):
    def test_asks_on_dotenv_but_allows_example(self) -> None:
        self.assertEqual(constraint_guard.evaluate(_file_payload("c:/repo/.env"))["decision"], "force_ask")
        self.assertEqual(
            constraint_guard.evaluate(_file_payload("c:/repo/.env.example"))["decision"], "allow"
        )

    def test_denies_kubernetes_paths_and_manifests(self) -> None:
        by_path = constraint_guard.evaluate(_file_payload("c:/repo/infra/k8s/api.yaml"))
        by_content = constraint_guard.evaluate(
            _file_payload("c:/repo/deploy.yaml", "apiVersion: apps/v1\nkind: Deployment\n")
        )
        self.assertEqual(by_path["decision"], "deny")
        self.assertEqual(by_content["decision"], "deny")

    def test_allows_docker_compose_and_docs(self) -> None:
        compose = constraint_guard.evaluate(
            _file_payload("c:/repo/docker-compose.yml", "services:\n  api:\n    image: python:3.12\n")
        )
        doc = constraint_guard.evaluate(
            _file_payload("c:/repo/docs/notes.md", "apiVersion: apps/v1\nkind: Deployment\n")
        )
        self.assertEqual(compose["decision"], "allow")
        self.assertEqual(doc["decision"], "allow")

    def test_cli_stdin_stdout_contract(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(HOOKS_DIR / "constraint_guard.py")],
            input=json.dumps(_file_payload("c:/repo/k8s/app.yaml")),
            text=True,
            capture_output=True,
            check=True,
        )
        self.assertEqual(json.loads(proc.stdout)["decision"], "deny")


if __name__ == "__main__":
    unittest.main()
