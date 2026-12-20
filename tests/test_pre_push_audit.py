"""Behaviour tests for hooks/pre-push-audit.sh.

These tests use only the Python standard library.  They run the real hook in
small temporary Git repositories and check what it does today: allow/block
results, summary text, audit log lines, and refusal paths.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks" / "pre-push-audit.sh"


class HookTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="apollyon-audit-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.tmpdir = self.tmp / "tmp"
        self.tmpdir.mkdir()
        self.fake_log = self.tmp / "fake.log"
        self.env = {
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "HOME": str(self.home),
            "TMPDIR": str(self.tmpdir),
            "LC_ALL": "C",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
            "FAKE_LOG": str(self.fake_log),
        }

    # -- helpers ---------------------------------------------------------

    def run_git(self, cwd: Path, *args: object, input: str | None = None):
        proc = subprocess.run(
            ["git", *[str(a) for a in args]],
            cwd=str(cwd),
            env=self.env,
            input=input,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
        )
        if proc.returncode != 0:
            self.fail(
                f"git {' '.join(map(str, args))} failed in {cwd}: "
                f"{proc.stdout}\n{proc.stderr}"
            )
        return proc

    def init_repo(self, name: str = "repo") -> Path:
        repo = self.tmp / name
        repo.mkdir(parents=True, exist_ok=True)
        self.run_git(repo, "init", "-q", "-b", "main")
        return repo

    def write(self, path: Path, content: str | bytes) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
        return path

    def write_exec(self, path: Path, content: str) -> Path:
        self.write(path, content)
        path.chmod(0o755)
        return path

    def exclude(self, repo: Path, pattern: str) -> None:
        info = repo / ".git" / "info"
        info.mkdir(parents=True, exist_ok=True)
        with (info / "exclude").open("a", encoding="utf-8") as fh:
            fh.write(pattern + "\n")

    def commit(self, repo: Path, message: str = "commit") -> None:
        self.run_git(repo, "add", "-A")
        self.run_git(repo, "commit", "-q", "-m", message)

    def make_repo_with_remote(self, name: str = "work"):
        remote = self.tmp / f"{name}.git"
        self.run_git(self.tmp, "init", "-q", "--bare", str(remote))
        self.run_git(remote, "symbolic-ref", "HEAD", "refs/heads/main")
        repo = self.init_repo(name)
        self.run_git(repo, "remote", "add", "origin", str(remote))
        self.write(repo / "base.txt", "base\n")
        self.commit(repo, "base")
        self.run_git(repo, "push", "-q", "-u", "origin", "main")
        return repo, remote

    def clone_repo(self, remote: Path, name: str) -> Path:
        dest = self.tmp / name
        self.run_git(self.tmp, "clone", "-q", str(remote), str(dest))
        return dest

    def run_hook(self, repo: Path, *args: str, stdin: str | None = None,
                 env: dict[str, str] | None = None, timeout: int = 30):
        run_env = self.env.copy()
        if env:
            run_env.update(env)
        return subprocess.run(
            ["bash", str(HOOK), *args],
            cwd=str(repo),
            env=run_env,
            input=stdin,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )

    def fake(self, name: str, body: str) -> Path:
        return self.write_exec(
            self.bin / name,
            "#!/usr/bin/env bash\nset -u\n" + body + "\n",
        )

    def calls(self) -> list[str]:
        if not self.fake_log.exists():
            return []
        return [line for line in self.fake_log.read_text().splitlines() if line]

    def read_log(self, repo: Path) -> list[dict]:
        log = repo / ".git" / "pre-push-audit.log"
        self.assertTrue(log.exists(), "audit log was not written")
        return [json.loads(line) for line in log.read_text().splitlines() if line]

    def assert_allowed(self, proc) -> None:
        self.assertEqual(
            proc.returncode, 0,
            f"expected PUSH ALLOWED\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}",
        )
        self.assertIn("PUSH ALLOWED", proc.stdout)

    def assert_blocked(self, proc) -> None:
        self.assertEqual(
            proc.returncode, 1,
            f"expected PUSH BLOCKED\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}",
        )
        self.assertIn("PUSH BLOCKED", proc.stdout)

    # -- CLI and basic manual/hook mode ---------------------------------

    def test_manual_check_allows_clean_repo(self) -> None:
        """POLICY: no detected test suite warns and still allows the push."""
        repo = self.init_repo()
        self.write(repo / "README.md", "hello\n")
        self.commit(repo)
        proc = self.run_hook(repo, "--check")
        self.assert_allowed(proc)
        self.assertIn("no test suite detected", proc.stdout)
        log = self.read_log(repo)
        self.assertEqual(log[-1]["result"], "allowed")
        self.assertEqual(log[-1]["fails"], [])
        self.assertGreaterEqual(log[-1]["warnings"], 1)

    def test_manual_check_alias_check(self) -> None:
        repo = self.init_repo()
        self.write(repo / "README.md", "hello\n")
        self.commit(repo)
        self.assert_allowed(self.run_hook(repo, "check"))

    def test_extra_argument_is_usage_error(self) -> None:
        repo = self.init_repo()
        proc = self.run_hook(repo, "--check", "extra")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("usage: hooks/pre-push-audit.sh [--check]", proc.stderr)

    def test_unknown_argument_is_usage_error(self) -> None:
        repo = self.init_repo()
        proc = self.run_hook(repo, "--unknown")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("usage: hooks/pre-push-audit.sh [--check]", proc.stderr)

    def test_outside_git_repo_refuses(self) -> None:
        outside = self.tmp / "outside"
        outside.mkdir()
        proc = self.run_hook(outside)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("not inside a git repository", proc.stderr)

    def test_empty_repo_is_allowed_with_clean_tree(self) -> None:
        repo = self.init_repo()
        proc = self.run_hook(repo, "--check")
        self.assert_allowed(proc)
        self.assertIn("clean — nothing staged or unstaged", proc.stdout)
        self.assertIn("not a commit push (tag/object)", proc.stdout)

    def test_hook_mode_accepts_new_remote_ref(self) -> None:
        repo = self.init_repo()
        self.write(repo / "a.txt", "hello\n")
        self.commit(repo)
        sha = self.run_git(repo, "rev-parse", "HEAD").stdout.strip()
        line = f"refs/heads/main {sha} refs/heads/main {'0' * 40}\n"
        proc = self.run_hook(repo, stdin=line)
        self.assert_allowed(proc)
        self.assertIn("new remote ref — nothing to compare", proc.stdout)

    def test_hook_mode_skips_non_commit_local_object(self) -> None:
        repo = self.init_repo()
        self.write(repo / "a.txt", "hello\n")
        self.commit(repo)
        blob = self.run_git(repo, "hash-object", "-w", "a.txt").stdout.strip()
        line = f"refs/heads/main {blob} refs/heads/main {'0' * 40}\n"
        proc = self.run_hook(repo, stdin=line)
        self.assert_allowed(proc)
        self.assertIn("not a commit push (tag/object)", proc.stdout)

    # -- configuration, break-glass and refusal of unsafe config --------

    def test_untracked_safe_config_overrides_gate(self) -> None:
        repo = self.init_repo()
        self.write(repo / "a.txt", "base\n")
        self.commit(repo)
        self.write(repo / "a.txt", "dirty\n")
        self.write(repo / ".pre-push-audit.conf",
                   "BLOCK_UNCOMMITTED=0\nWARN_UNTRACKED=0\n")
        self.exclude(repo, ".pre-push-audit.conf")
        proc = self.run_hook(repo, "--check")
        self.assert_allowed(proc)
        self.assertIn("working tree", proc.stdout)
        self.assertIn("disabled by config", proc.stdout)

    def test_tracked_config_is_ignored(self) -> None:
        repo = self.init_repo()
        self.write(repo / "a.txt", "base\n")
        self.write(repo / ".pre-push-audit.conf",
                   "BLOCK_UNCOMMITTED=0\nWARN_UNTRACKED=0\n")
        self.commit(repo)
        self.write(repo / "a.txt", "dirty\n")
        proc = self.run_hook(repo, "--check")
        self.assert_blocked(proc)
        self.assertIn("ignoring .pre-push-audit.conf", proc.stderr)
        self.assertIn("tracked by git", proc.stderr)
        self.assertIn("uncommitted changes present", proc.stdout)

    def test_world_writable_config_is_ignored(self) -> None:
        repo = self.init_repo()
        self.write(repo / "a.txt", "base\n")
        self.commit(repo)
        self.write(repo / "a.txt", "dirty\n")
        cfg = self.write(repo / ".pre-push-audit.conf",
                         "BLOCK_UNCOMMITTED=0\nWARN_UNTRACKED=0\n")
        self.exclude(repo, ".pre-push-audit.conf")
        cfg.chmod(0o666)
        proc = self.run_hook(repo, "--check")
        self.assert_blocked(proc)
        self.assertIn("ignoring .pre-push-audit.conf", proc.stderr)
        self.assertIn("world-writable", proc.stderr)
        self.assertIn("uncommitted changes present", proc.stdout)

    def test_global_break_glass_env_allows_dirty_repo(self) -> None:
        repo = self.init_repo()
        self.write(repo / "a.txt", "base\n")
        self.commit(repo)
        self.write(repo / "a.txt", "dirty\n")
        proc = self.run_hook(repo, "--check",
                             env={"PRE_PUSH_AUDIT_SKIP": "1"})
        self.assert_allowed(proc)
        self.assertIn("disabled by config", proc.stdout)

    def test_per_gate_skip_envs_disable_each_gate(self) -> None:
        repo = self.init_repo()
        self.write(repo / "a.txt", "base\n")
        self.commit(repo)
        self.write(repo / "a.txt", "dirty\n")
        env = {
            "PRE_PUSH_AUDIT_SKIP_CONFLICTS": "1",
            "PRE_PUSH_AUDIT_SKIP_CLEAN": "1",
            "PRE_PUSH_AUDIT_SKIP_BEHIND": "1",
            "PRE_PUSH_AUDIT_SKIP_LINT": "1",
            "PRE_PUSH_AUDIT_SKIP_TESTS": "1",
            "PRE_PUSH_AUDIT_SKIP_GODOT": "1",
        }
        proc = self.run_hook(repo, "--check", env=env)
        self.assert_allowed(proc)
        self.assertEqual(proc.stdout.count("disabled by config"), 7)
        self.assertNotIn("uncommitted changes present", proc.stdout)
        self.assertNotIn("no test suite detected", proc.stdout)

    # -- gate 1: merge conflicts ----------------------------------------

    def test_conflict_markers_block_push(self) -> None:
        repo = self.init_repo()
        self.write(repo / "a.txt", "base\n")
        self.commit(repo)
        self.write(repo / "a.txt",
                   "<<<<<<< HEAD\nours\n=======\ntheirs\n>>>>>>> branch\n")
        self.commit(repo)
        proc = self.run_hook(repo, "--check")
        self.assert_blocked(proc)
        self.assertIn("leftover conflict markers", proc.stdout)

    def test_conflict_separator_only_blocks_push(self) -> None:
        repo = self.init_repo()
        self.write(repo / "a.txt", b"=======\n")
        self.commit(repo)
        proc = self.run_hook(repo, "--check")
        self.assert_blocked(proc)
        self.assertIn("leftover conflict markers", proc.stdout)

    def test_crlf_conflict_separator_blocks_push(self) -> None:
        repo = self.init_repo()
        self.write(repo / "a.txt", b"=======\r\n")
        self.commit(repo)
        proc = self.run_hook(repo, "--check")
        self.assert_blocked(proc)
        self.assertIn("leftover conflict markers", proc.stdout)

    def test_in_progress_merge_cherry_pick_revert_blocks(self) -> None:
        for state, label in (
            ("MERGE_HEAD", "merge"),
            ("CHERRY_PICK_HEAD", "cherry-pick"),
            ("REVERT_HEAD", "revert"),
        ):
            with self.subTest(state=state):
                repo = self.init_repo(f"repo-{state}")
                self.write(repo / "a.txt", "base\n")
                self.commit(repo)
                self.write(repo / ".git" / state, "deadbeef\n")
                proc = self.run_hook(repo, "--check")
                self.assert_blocked(proc)
                self.assertIn(f"unfinished {label} in progress", proc.stdout)

    def test_unmerged_index_path_blocks_push(self) -> None:
        repo = self.init_repo()
        self.write(repo / "a.txt", "base\n")
        self.commit(repo)
        blob = self.run_git(repo, "rev-parse", "HEAD:a.txt").stdout.strip()
        info = (
            f"100644 {blob} 1\ta.txt\n"
            f"100644 {blob} 2\ta.txt\n"
            f"100644 {blob} 3\ta.txt\n"
        )
        self.run_git(repo, "update-index", "--index-info", input=info)
        proc = self.run_hook(repo, "--check")
        self.assert_blocked(proc)
        self.assertIn("unmerged paths: a.txt", proc.stdout)

    def test_untracked_conflict_marker_warns_but_does_not_block(self) -> None:
        """POLICY: the conflict-marker gate scans tracked files only."""
        repo = self.init_repo()
        self.write(repo / "a.txt", "base\n")
        self.commit(repo)
        self.write(repo / "untracked.txt", "<<<<<<< HEAD\n")
        proc = self.run_hook(repo, "--check")
        self.assert_allowed(proc)
        self.assertIn("untracked file(s)", proc.stdout)
        self.assertIn("PUSH ALLOWED", proc.stdout)

    # -- gate 2: working tree -------------------------------------------

    def test_staged_change_blocks_push(self) -> None:
        repo = self.init_repo()
        self.write(repo / "a.txt", "base\n")
        self.commit(repo)
        self.write(repo / "a.txt", "staged\n")
        self.run_git(repo, "add", "a.txt")
        proc = self.run_hook(repo, "--check")
        self.assert_blocked(proc)
        self.assertIn("uncommitted changes present", proc.stdout)
        self.assertIn("staged changes", proc.stdout)

    def test_unstaged_change_blocks_push(self) -> None:
        repo = self.init_repo()
        self.write(repo / "a.txt", "base\n")
        self.commit(repo)
        self.write(repo / "a.txt", "unstaged\n")
        proc = self.run_hook(repo, "--check")
        self.assert_blocked(proc)
        self.assertIn("uncommitted changes present", proc.stdout)
        self.assertIn("unstaged changes", proc.stdout)

    def test_untracked_file_warns_but_allows(self) -> None:
        """POLICY: untracked files warn by default and do not block."""
        repo = self.init_repo()
        self.write(repo / "a.txt", "base\n")
        self.commit(repo)
        self.write(repo / "new.txt", "new\n")
        proc = self.run_hook(repo, "--check")
        self.assert_allowed(proc)
        self.assertIn("untracked file(s)", proc.stdout)
        log = self.read_log(repo)
        self.assertEqual(log[-1]["result"], "allowed")
        self.assertGreaterEqual(log[-1]["warnings"], 1)

    # -- gate 3: divergence ---------------------------------------------

    def test_up_to_date_branch_allows_push(self) -> None:
        repo, _ = self.make_repo_with_remote()
        proc = self.run_hook(repo, "--check")
        self.assert_allowed(proc)
        self.assertIn("up to date (ahead 0)", proc.stdout)

    def test_ahead_branch_allows_push(self) -> None:
        repo, _ = self.make_repo_with_remote()
        self.write(repo / "ahead.txt", "ahead\n")
        self.commit(repo)
        proc = self.run_hook(repo, "--check")
        self.assert_allowed(proc)
        self.assertIn("up to date (ahead 1)", proc.stdout)

    def test_behind_with_clean_merge_blocks_push(self) -> None:
        repo, remote = self.make_repo_with_remote("a")
        other = self.clone_repo(remote, "b")
        self.write(other / "other.txt", "remote\n")
        self.commit(other, "remote change")
        self.run_git(other, "push", "-q", "origin", "main")
        self.run_git(repo, "fetch", "-q", "origin")
        proc = self.run_hook(repo, "--check")
        self.assert_blocked(proc)
        self.assertIn("behind 1 (merge would be clean)", proc.stdout)
        self.assertIn("behind remote by 1 commit(s)", proc.stdout)

    def test_behind_with_conflicting_merge_blocks_push(self) -> None:
        repo, remote = self.make_repo_with_remote("a")
        self.write(repo / "shared.txt", "base\n")
        self.commit(repo, "shared base")
        self.run_git(repo, "push", "-q", "origin", "main")
        other = self.clone_repo(remote, "b")
        self.write(repo / "shared.txt", "local\n")
        self.commit(repo, "local change")
        self.write(other / "shared.txt", "remote\n")
        self.commit(other, "remote change")
        self.run_git(other, "push", "-q", "origin", "main")
        self.run_git(repo, "fetch", "-q", "origin")
        proc = self.run_hook(repo, "--check")
        self.assert_blocked(proc)
        self.assertIn("behind 1 and trial merge CONFLICTS", proc.stdout)
        self.assertIn("trial merge reports conflicts", proc.stdout)
        self.assertIn("shared.txt", proc.stdout)

    def test_unknown_remote_commit_blocks_push(self) -> None:
        repo, remote = self.make_repo_with_remote("a")
        other = self.clone_repo(remote, "b")
        self.write(other / "remote.txt", "remote\n")
        self.commit(other, "remote change")
        self.run_git(other, "push", "-q", "origin", "main")
        remote_sha = self.run_git(other, "rev-parse", "HEAD").stdout.strip()
        local_sha = self.run_git(repo, "rev-parse", "HEAD").stdout.strip()
        line = f"refs/heads/main {local_sha} refs/heads/main {remote_sha}\n"
        proc = self.run_hook(repo, stdin=line)
        self.assert_blocked(proc)
        self.assertIn("remote has commits you have not fetched", proc.stdout)

    # -- gate 4: linters ------------------------------------------------

    def test_no_applicable_linters_passes(self) -> None:
        """POLICY: missing linter tools are skipped; only applicable ones run."""
        repo, _ = self.make_repo_with_remote()
        self.write(repo / "notes.txt", "changed\n")
        self.commit(repo)
        proc = self.run_hook(repo, "--check")
        self.assert_allowed(proc)
        self.assertIn("no applicable linters for pushed files", proc.stdout)

    def test_npm_lint_passes_and_fails(self) -> None:
        repo, _ = self.make_repo_with_remote()
        self.write(repo / "package.json", '{"scripts":{"lint":"true"}}\n')
        self.commit(repo, "package")
        self.run_git(repo, "push", "-q", "origin", "main")
        self.write(repo / "app.js", "console.log('x');\n")
        self.commit(repo, "change")
        self.fake("npm", 'printf "npm %s\\n" "$*" >> "$FAKE_LOG"; exit "${FAKE_RC:-0}"')
        proc = self.run_hook(repo, "--check", env={"FAKE_RC": "0"})
        self.assert_allowed(proc)
        self.assertIn("npm lint ok", proc.stdout)
        self.assertEqual(self.calls(), ["npm run lint --silent"])
        proc = self.run_hook(repo, "--check", env={"FAKE_RC": "1"})
        self.assert_blocked(proc)
        self.assertIn("npm lint FAILED", proc.stdout)
        self.assertIn("'npm run lint' failed", proc.stdout)

    def test_npm_lint_is_skipped_when_dependencies_are_missing(self) -> None:
        """POLICY: npm lint/test are skipped without node_modules when
        package.json declares dependencies, to avoid spurious failures."""
        repo, _ = self.make_repo_with_remote()
        self.write(
            repo / "package.json",
            '{"scripts":{"lint":"exit 1","test":"exit 1"},'
            '"dependencies":{"left-pad":"1"}}\n',
        )
        self.commit(repo, "package")
        self.run_git(repo, "push", "-q", "origin", "main")
        self.write(repo / "app.js", "console.log('x');\n")
        self.commit(repo, "change")
        self.fake("npm", 'printf "npm %s\\n" "$*" >> "$FAKE_LOG"; exit 1')
        proc = self.run_hook(repo, "--check")
        self.assert_allowed(proc)
        self.assertIn("no applicable linters for pushed files", proc.stdout)
        self.assertEqual(self.calls(), [])

    def test_eslint_and_prettier_pass_and_fail(self) -> None:
        repo, _ = self.make_repo_with_remote()
        self.write(repo / "package.json", '{"scripts":{}}\n')
        self.write_exec(repo / "node_modules/.bin/eslint", "#!/bin/sh\nexit 0\n")
        self.write_exec(repo / "node_modules/.bin/prettier", "#!/bin/sh\nexit 0\n")
        self.commit(repo, "node tools")
        self.run_git(repo, "push", "-q", "origin", "main")
        self.write(repo / "app.js", "console.log('x');\n")
        self.write(repo / "notes.md", "notes\n")
        self.commit(repo, "change")
        self.fake(
            "npx",
            'printf "npx %s\\n" "$*" >> "$FAKE_LOG"\n'
            'if [ "${2:-}" = "eslint" ]; then exit "${FAKE_ESLINT_RC:-0}"; fi\n'
            'if [ "${2:-}" = "prettier" ]; then exit "${FAKE_PRETTIER_RC:-0}"; fi\n'
            'exit 0',
        )
        proc = self.run_hook(repo, "--check", env={
            "FAKE_ESLINT_RC": "0", "FAKE_PRETTIER_RC": "0",
        })
        self.assert_allowed(proc)
        self.assertIn("eslint ok", proc.stdout)
        self.assertIn("prettier ok", proc.stdout)
        self.assertTrue(any(c.startswith("npx --no-install eslint") for c in self.calls()))
        self.assertTrue(any(c.startswith("npx --no-install prettier") for c in self.calls()))
        proc = self.run_hook(repo, "--check", env={
            "FAKE_ESLINT_RC": "1", "FAKE_PRETTIER_RC": "0",
        })
        self.assert_blocked(proc)
        self.assertIn("eslint FAILED", proc.stdout)
        proc = self.run_hook(repo, "--check", env={
            "FAKE_ESLINT_RC": "0", "FAKE_PRETTIER_RC": "1",
        })
        self.assert_blocked(proc)
        self.assertIn("prettier FAILED", proc.stdout)

    def test_ruff_is_preferred_over_flake8_and_blocks_on_failure(self) -> None:
        repo, _ = self.make_repo_with_remote()
        self.write(repo / "pkg.py", "x = 1\n")
        self.commit(repo, "py")
        self.run_git(repo, "push", "-q", "origin", "main")
        self.write(repo / "pkg.py", "x = 2\n")
        self.commit(repo, "change")
        self.fake("ruff", 'printf "ruff %s\\n" "$*" >> "$FAKE_LOG"; exit "${FAKE_RC:-0}"')
        self.fake("flake8", 'printf "flake8 %s\\n" "$*" >> "$FAKE_LOG"; exit 1')
        proc = self.run_hook(repo, "--check", env={"FAKE_RC": "0"})
        self.assert_allowed(proc)
        self.assertIn("ruff ok", proc.stdout)
        self.assertFalse(any(c.startswith("flake8") for c in self.calls()))
        proc = self.run_hook(repo, "--check", env={"FAKE_RC": "1"})
        self.assert_blocked(proc)
        self.assertIn("ruff FAILED", proc.stdout)

    def test_flake8_passes_and_fails_without_ruff(self) -> None:
        repo, _ = self.make_repo_with_remote()
        self.write(repo / "pkg.py", "x = 1\n")
        self.commit(repo, "py")
        self.run_git(repo, "push", "-q", "origin", "main")
        self.write(repo / "pkg.py", "x = 2\n")
        self.commit(repo, "change")
        self.fake("flake8", 'printf "flake8 %s\\n" "$*" >> "$FAKE_LOG"; exit "${FAKE_RC:-0}"')
        proc = self.run_hook(repo, "--check", env={"FAKE_RC": "0"})
        self.assert_allowed(proc)
        self.assertIn("flake8 ok", proc.stdout)
        proc = self.run_hook(repo, "--check", env={"FAKE_RC": "1"})
        self.assert_blocked(proc)
        self.assertIn("flake8 FAILED", proc.stdout)

    def test_go_vet_and_go_test_pass_and_fail(self) -> None:
        repo, _ = self.make_repo_with_remote()
        self.write(repo / "go.mod", "module example.com/demo\n\ngo 1.21\n")
        self.write(repo / "main.go", "package main\n")
        self.commit(repo, "go")
        self.run_git(repo, "push", "-q", "origin", "main")
        self.write(repo / "main.go", "package main\n// changed\n")
        self.commit(repo, "change")
        self.fake(
            "go",
            'printf "go %s\\n" "$*" >> "$FAKE_LOG"\n'
            'if [ "${1:-}" = "vet" ]; then exit "${FAKE_VET_RC:-0}"; fi\n'
            'if [ "${1:-}" = "test" ]; then exit "${FAKE_TEST_RC:-0}"; fi\n'
            'exit 0',
        )
        proc = self.run_hook(repo, "--check", env={
            "FAKE_VET_RC": "0", "FAKE_TEST_RC": "0",
        })
        self.assert_allowed(proc)
        self.assertIn("go vet ok", proc.stdout)
        self.assertIn("go test passed", proc.stdout)
        proc = self.run_hook(repo, "--check", env={
            "FAKE_VET_RC": "1", "FAKE_TEST_RC": "0",
        })
        self.assert_blocked(proc)
        self.assertIn("go vet FAILED", proc.stdout)
        proc = self.run_hook(repo, "--check", env={
            "FAKE_VET_RC": "0", "FAKE_TEST_RC": "1",
        })
        self.assert_blocked(proc)
        self.assertIn("go test exited 1", proc.stdout)

    def test_golangci_lint_is_preferred_over_go_vet(self) -> None:
        repo, _ = self.make_repo_with_remote()
        self.write(repo / "go.mod", "module example.com/demo\n\ngo 1.21\n")
        self.write(repo / "main.go", "package main\n")
        self.commit(repo, "go")
        self.run_git(repo, "push", "-q", "origin", "main")
        self.write(repo / "main.go", "package main\n// changed\n")
        self.commit(repo, "change")
        self.fake("go", 'printf "go %s\\n" "$*" >> "$FAKE_LOG"; exit 0')
        self.fake("golangci-lint", 'printf "golangci-lint %s\\n" "$*" >> "$FAKE_LOG"; exit "${FAKE_RC:-0}"')
        proc = self.run_hook(repo, "--check", env={"FAKE_RC": "0"})
        self.assert_allowed(proc)
        self.assertIn("golangci-lint ok", proc.stdout)
        self.assertFalse(any(c.startswith("go vet") for c in self.calls()))
        proc = self.run_hook(repo, "--check", env={"FAKE_RC": "1"})
        self.assert_blocked(proc)
        self.assertIn("golangci-lint FAILED", proc.stdout)

    def test_shellcheck_passes_and_fails(self) -> None:
        repo, _ = self.make_repo_with_remote()
        self.write(repo / "script.sh", "#!/usr/bin/env bash\n")
        self.commit(repo, "sh")
        self.run_git(repo, "push", "-q", "origin", "main")
        self.write(repo / "script.sh", "#!/usr/bin/env bash\necho hi\n")
        self.commit(repo, "change")
        self.fake("shellcheck", 'printf "shellcheck %s\\n" "$*" >> "$FAKE_LOG"; exit "${FAKE_RC:-0}"')
        proc = self.run_hook(repo, "--check", env={"FAKE_RC": "0"})
        self.assert_allowed(proc)
        self.assertIn("shellcheck ok", proc.stdout)
        proc = self.run_hook(repo, "--check", env={"FAKE_RC": "1"})
        self.assert_blocked(proc)
        self.assertIn("shellcheck FAILED", proc.stdout)

    # -- gate 5: tests --------------------------------------------------

    def test_make_test_passes_and_fails(self) -> None:
        repo = self.init_repo()
        self.write(repo / "Makefile", "test:\n\t@true\n")
        self.commit(repo)
        self.fake("make", 'printf "make %s\\n" "$*" >> "$FAKE_LOG"; exit "${FAKE_RC:-0}"')
        proc = self.run_hook(repo, "--check", env={"FAKE_RC": "0"})
        self.assert_allowed(proc)
        self.assertIn("make test passed", proc.stdout)
        proc = self.run_hook(repo, "--check", env={"FAKE_RC": "1"})
        self.assert_blocked(proc)
        self.assertIn("make test exited 1", proc.stdout)
        self.assertIn("make test failed", proc.stdout)

    def test_unittest_fallback_passes_and_fails(self) -> None:
        repo = self.init_repo()
        test_file = repo / "tests" / "test_sample.py"
        self.write(
            test_file,
            "import unittest\n"
            "class SampleTest(unittest.TestCase):\n"
            "    def test_ok(self):\n"
            "        self.assertTrue(True)\n",
        )
        self.commit(repo, "passing tests")
        proc = self.run_hook(repo, "--check")
        self.assert_allowed(proc)
        self.assertIn("unittest passed", proc.stdout)
        self.write(
            test_file,
            "import unittest\n"
            "class SampleTest(unittest.TestCase):\n"
            "    def test_fails(self):\n"
            "        self.assertTrue(False)\n",
        )
        self.commit(repo, "failing tests")
        proc = self.run_hook(repo, "--check")
        self.assert_blocked(proc)
        self.assertIn("unittest exited 1", proc.stdout)
        self.assertIn("unittest failed", proc.stdout)
        self.assertIn("test_fails", proc.stdout)

    def test_pytest_is_selected_and_failure_blocks(self) -> None:
        repo = self.init_repo()
        self.write(repo / "tests" / "test_sample.py", "def test_ok(): pass\n")
        self.commit(repo)
        self.fake(
            "pytest",
            'printf "pytest %s\\n" "$*" >> "$FAKE_LOG"\n'
            'if [ "${FAKE_RC:-0}" = "1" ]; then\n'
            '  echo "FAILED tests/test_sample.py::test_ok - AssertionError"\n'
            "fi\n"
            'exit "${FAKE_RC:-0}"',
        )
        proc = self.run_hook(repo, "--check", env={"FAKE_RC": "0"})
        self.assert_allowed(proc)
        self.assertIn("pytest passed", proc.stdout)
        self.assertEqual(self.calls(), ["pytest -q"])
        proc = self.run_hook(repo, "--check", env={"FAKE_RC": "1"})
        self.assert_blocked(proc)
        self.assertIn("pytest exited 1", proc.stdout)
        self.assertIn("pytest failed", proc.stdout)

    def test_npm_test_passes_and_fails(self) -> None:
        repo = self.init_repo()
        self.write(repo / "package.json", '{"scripts":{"test":"true"}}\n')
        self.commit(repo)
        self.fake("npm", 'printf "npm %s\\n" "$*" >> "$FAKE_LOG"; exit "${FAKE_RC:-0}"')
        proc = self.run_hook(repo, "--check", env={"FAKE_RC": "0"})
        self.assert_allowed(proc)
        self.assertIn("npm test passed", proc.stdout)
        self.assertEqual(self.calls(), ["npm test --silent"])
        proc = self.run_hook(repo, "--check", env={"FAKE_RC": "1"})
        self.assert_blocked(proc)
        self.assertIn("npm test exited 1", proc.stdout)

    def test_cargo_test_passes_and_fails(self) -> None:
        repo = self.init_repo()
        self.write(repo / "Cargo.toml", "[package]\nname = \"demo\"\nversion = \"0.1.0\"\n")
        self.commit(repo)
        self.fake("cargo", 'printf "cargo %s\\n" "$*" >> "$FAKE_LOG"; exit "${FAKE_RC:-0}"')
        proc = self.run_hook(repo, "--check", env={"FAKE_RC": "0"})
        self.assert_allowed(proc)
        self.assertIn("cargo test passed", proc.stdout)
        proc = self.run_hook(repo, "--check", env={"FAKE_RC": "1"})
        self.assert_blocked(proc)
        self.assertIn("cargo test exited 1", proc.stdout)

    def test_test_timeout_is_reported_and_blocks(self) -> None:
        """POLICY: TEST_TIMEOUT is a limit (default 600s; lowered to 1s here)."""
        repo = self.init_repo()
        self.write(repo / "Makefile", "test:\n\t@true\n")
        self.commit(repo)
        self.write(repo / ".pre-push-audit.conf",
                   "TEST_TIMEOUT=1\nWARN_UNTRACKED=0\n")
        self.exclude(repo, ".pre-push-audit.conf")
        self.fake("make", "sleep 2\nexit 0")
        proc = self.run_hook(repo, "--check")
        self.assert_blocked(proc)
        self.assertIn("make test (timed out after 1s)", proc.stdout)
        self.assertIn("timed out after 1s", proc.stdout)

    # -- gate 6: Godot headless checks ----------------------------------

    def write_godot_checks(self, repo: Path) -> None:
        self.write(repo / "game" / "tests" / "play_through_check.gd", "# play\n")
        self.write(repo / "game" / "tests" / "guide_drift_check.gd", "# guide\n")
        self.commit(repo, "game checks")

    def test_godot_missing_is_skipped(self) -> None:
        """POLICY: Godot checks are skipped when Godot is not on PATH."""
        repo = self.init_repo()
        self.write(repo / "a.txt", "base\n")
        self.commit(repo)
        proc = self.run_hook(repo, "--check")
        self.assert_allowed(proc)
        self.assertIn("godot not found (set GODOT_BIN to run it)", proc.stdout)

    def test_godot_present_without_game_checks_is_skipped(self) -> None:
        repo = self.init_repo()
        self.write(repo / "a.txt", "base\n")
        self.commit(repo)
        self.fake("godot", 'printf "godot %s\\n" "$*" >> "$FAKE_LOG"; exit 0')
        proc = self.run_hook(repo, "--check")
        self.assert_allowed(proc)
        self.assertIn("game checks not found", proc.stdout)
        self.assertEqual(self.calls(), [])

    def test_godot_checks_pass_with_godot_bin(self) -> None:
        repo = self.init_repo()
        self.write(repo / "a.txt", "base\n")
        self.commit(repo)
        self.write_godot_checks(repo)
        godot = self.tmp / "my-godot"
        self.write_exec(
            godot,
            "#!/usr/bin/env bash\n"
            'printf "godot %s\\n" "$*" >> "$FAKE_LOG"\n'
            'case "$*" in\n'
            '  *play_through_check.gd*) echo "PLAY THROUGH OK";;\n'
            '  *guide_drift_check.gd*) echo "GUIDE OK";;\n'
            "esac\n"
            "exit 0\n",
        )
        proc = self.run_hook(repo, "--check", env={"GODOT_BIN": str(godot)})
        self.assert_allowed(proc)
        self.assertIn("play through check passed", proc.stdout)
        self.assertIn("play guide drift check passed", proc.stdout)
        self.assertEqual(len(self.calls()), 2)

    def test_godot_failure_blocks_push(self) -> None:
        repo = self.init_repo()
        self.write(repo / "a.txt", "base\n")
        self.commit(repo)
        self.write_godot_checks(repo)
        self.fake("godot", 'printf "godot %s\\n" "$*" >> "$FAKE_LOG"; echo "failed"; exit 1')
        proc = self.run_hook(repo, "--check")
        self.assert_blocked(proc)
        self.assertIn("godot exited 1", proc.stdout)
        self.assertIn("play through check failed", proc.stdout)

    def test_godot_missing_ok_marker_blocks_push(self) -> None:
        repo = self.init_repo()
        self.write(repo / "a.txt", "base\n")
        self.commit(repo)
        self.write_godot_checks(repo)
        self.fake("godot", 'printf "godot %s\\n" "$*" >> "$FAKE_LOG"; echo "wrong output"; exit 0')
        proc = self.run_hook(repo, "--check")
        self.assert_blocked(proc)
        self.assertIn("play through check failed", proc.stdout)

    def test_godot_timeout_blocks_push(self) -> None:
        """POLICY: GODOT_TIMEOUT is a limit (default 420s; lowered to 1s here)."""
        repo = self.init_repo()
        self.write(repo / "a.txt", "base\n")
        self.commit(repo)
        self.write_godot_checks(repo)
        self.write(repo / ".pre-push-audit.conf",
                   "GODOT_TIMEOUT=1\nWARN_UNTRACKED=0\n")
        self.exclude(repo, ".pre-push-audit.conf")
        self.fake("godot", "sleep 2\nexit 0")
        proc = self.run_hook(repo, "--check")
        self.assert_blocked(proc)
        self.assertIn("timed out after 1s", proc.stdout)

    # -- audit log and summary ------------------------------------------

    def test_audit_log_records_allowed_and_blocked(self) -> None:
        repo = self.init_repo()
        self.write(repo / "a.txt", "base\n")
        self.commit(repo)
        proc = self.run_hook(repo, "--check")
        self.assert_allowed(proc)
        log = self.read_log(repo)
        self.assertEqual(len(log), 1)
        self.assertEqual(log[0]["result"], "allowed")
        self.assertEqual(log[0]["fails"], [])
        self.write(repo / "a.txt", "dirty\n")
        self.run_git(repo, "add", "a.txt")
        proc = self.run_hook(repo, "--check")
        self.assert_blocked(proc)
        log = self.read_log(repo)
        self.assertEqual(len(log), 2)
        self.assertEqual(log[1]["result"], "blocked")
        self.assertIn("working tree ??? uncommitted changes present", log[1]["fails"])
        self.assertEqual(log[1]["warnings"], 1)

    def test_log_disabled_by_config(self) -> None:
        repo = self.init_repo()
        self.write(repo / "a.txt", "base\n")
        self.commit(repo)
        self.write(repo / ".pre-push-audit.conf",
                   "LOG_ENABLED=0\nWARN_UNTRACKED=0\n")
        self.exclude(repo, ".pre-push-audit.conf")
        proc = self.run_hook(repo, "--check")
        self.assert_allowed(proc)
        self.assertFalse((repo / ".git" / "pre-push-audit.log").exists())

    def test_symlink_log_is_ignored(self) -> None:
        repo = self.init_repo()
        self.write(repo / "a.txt", "base\n")
        self.commit(repo)
        target = self.tmp / "target.jsonl"
        target.write_text("", encoding="utf-8")
        link = repo / ".git" / "pre-push-audit.log"
        link.symlink_to(target)
        proc = self.run_hook(repo, "--check")
        self.assert_allowed(proc)
        self.assertIn("ignoring audit log", proc.stderr)
        self.assertIn("symbolic link", proc.stderr)
        self.assertEqual(target.read_text(encoding="utf-8"), "")


if __name__ == "__main__":
    unittest.main()
