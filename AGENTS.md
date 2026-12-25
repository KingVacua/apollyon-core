# AGENTS.md - KingVacua/apollyon-core

## Process rules

- Work on a branch; never commit to `main`.
- Open a pull request; merge only when every job passed (green). Never merge red.
- Never weaken, skip or remove a check, a rule, a guard or a gate count.
- Leave deploy workflows, other workflows and branch protection alone unless the task names them.
- This repository has no `plans/knowledge/ci-causes.md`; add every CI cause to `plans/knowledge/ci-causes.md` in `KingVacua/pre-push-audit` instead, with the repo name in the heading.
- No bypass, no token in argv, no force-push, no `--no-verify` in CI, no `|| true` on a push.

## Local checks before push

- Hook syntax: `bash -n hooks/pre-push-audit.sh`.
- Tests: `python3 -m unittest discover -s tests -p 'test_*.py'`.
- Local audit: `hooks/pre-push-audit.sh --check`.

## When a job fails

- Read the failing job log and the matching K entry in `KingVacua/pre-push-audit/plans/knowledge/ci-causes.md`.
- Reproduce locally with the commands above, fix the cause, never silence the job, then push and wait for every job to pass.

## Required checks on main

- `check` (`.github/workflows/ci.yml`).
