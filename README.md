# apollyon-core

**Status: name placeholder for the Apollyon service. No Apollyon service code lives here yet.**

The working Apollyon code is in **[KingVacua/ApollyonCore](https://github.com/KingVacua/ApollyonCore)**:
a governed task kernel with an append-only, hash-chained ledger, a CLI, a demo
and 45 tests. Its `docs/scope.md` lists what is implemented, what is proposed
and what is deferred.

This repository is not a service, a library or a deployment.

## What this repository holds today

- `hooks/pre-push-audit.sh`: a working copy of the canonical VacuaInterval
  pre-push audit hook v1.1.0. It checks merge conflicts, the working tree,
  branch divergence, linters, the local test suite and optional headless Godot
  checks. Run it with `hooks/pre-push-audit.sh --check`.
- `tests/`: standard-library tests for the hook, its refusals and the CI
  guard, plus a test that the README names the real files.
- `.github/workflows/ci.yml`: checks the hook syntax, the repository files and
  runs the test suite.
- `.github/dependabot.yml`, `.github/keepalive.md` and `LICENSE`.

The hook is copied from the VacuaInterval hook family; it is not Apollyon
service code.

## Why this repository exists

It was created as a name placeholder. It is kept so the name does not go to
another account.

## Options

- Add Apollyon service code here: say what belongs here and not in `ApollyonCore`.
- Delete it: nothing depends on it.

Until one of those happens, treat the Apollyon service itself as absent. The
hook and tests in this repository still work.
