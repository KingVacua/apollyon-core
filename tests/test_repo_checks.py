"""Guard tests for the repository's CI workflow and README."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class RepositoryChecks(unittest.TestCase):
    def setUp(self) -> None:
        self.ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.readme = (ROOT / "README.md").read_text(encoding="utf-8")

    def test_ci_keeps_safe_settings_and_pinned_actions(self) -> None:
        self.assertIn("permissions:\n  contents: read\n", self.ci)
        self.assertIn("timeout-minutes: 10", self.ci)
        self.assertRegex(self.ci, r"(?m)^jobs:\n  check:\s*$")
        uses = re.findall(r"(?m)^\s*-?\s*uses:\s*(\S+)", self.ci)
        self.assertGreaterEqual(len(uses), 2)
        for item in uses:
            self.assertRegex(
                item,
                r"@[0-9a-f]{40}$",
                f"action is not pinned to a full commit SHA: {item}",
            )

    def test_ci_runs_the_test_suite_step(self) -> None:
        # Guard test: fails if the dedicated test step goes missing.
        self.assertRegex(
            self.ci,
            r"(?ms)^\s*- name:\s*Run the test suite\s*\n"
            r"\s*run:\s*python3 -m unittest discover -s tests -p 'test_\*\.py'",
        )
        self.assertIn("Check the pre-push audit hook syntax", self.ci)
        self.assertIn("Check the files this repository holds", self.ci)

    def test_ci_triggers_on_main_push_and_pull_request(self) -> None:
        self.assertRegex(self.ci, r"(?m)^\s{2}push:\s*$")
        self.assertRegex(self.ci, r"(?m)^\s{4}branches:\s*\[main\]\s*$")
        self.assertRegex(self.ci, r"(?m)^\s{2}pull_request:\s*$")

    def test_readme_names_real_hook_and_does_not_claim_empty_repo(self) -> None:
        self.assertIn("hooks/pre-push-audit.sh", self.readme)
        self.assertIn("ApollyonCore", self.readme)
        self.assertIn("tests/", self.readme)
        self.assertNotIn("There is no code here yet", self.readme)
        self.assertNotIn("nothing else", self.readme)
        self.assertNotIn("**Status: empty placeholder", self.readme)


if __name__ == "__main__":
    unittest.main()
