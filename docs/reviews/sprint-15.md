# Sprint 15 review: foundations

26 December 2026 · Branch `sprint-15-foundations`

**Goal:** anyone can install it, and every change is checked.

| Deliverable | Result | Evidence |
|---|---|---|
| D6 One-command setup | `python scripts/setup.py` takes a fresh checkout to passing tests on Windows and Linux | CI job `setup`; `scripts/setup.py` |
| D7 Automated checks | Lint, types, tests, secret, dependency and code scans, and the API image built and tested, on every pull request | `.github/workflows/ci.yml`, `scripts/check.py`, `scripts/check_image.py` |

## Before and after

| | Before | After |
|---|---|---|
| Setup | 5 manual steps, Python 3.13 assumed | 1 command |
| API image | 1.39 GB, every modelling library, never built in CI | 562 MB, 11 checks in CI |
| Code-scan warnings (medium) | 14 unreviewed | 0 open: fixed, or safe with a reason on the line |
| Published results on Python 3.13 | Not compared | Model metrics within 0.00002 of the published ones; every other figure the same |

## Found on the way

- A folder name with an apostrophe would have broken the pipeline, because paths went into SQL unescaped. Fixed and tested.
- `pa opm --start` and `--end` went into SQL unchecked. Only a real month is accepted now.

## Choices

- **A git hook instead of the pre-commit framework.** It does the same three checks with no extra tool, and runs the same script as CI.
- **One Python script instead of one per operating system,** so the two cannot drift apart.
- **A fake key was planted** in a test checkout: the commit was blocked. A test repeats this on every run.

## Not done

- The base image is pinned to a version (`python:3.13-slim`), not to a digest, so it receives security updates when rebuilt. The operating-system packages in
  it are not scanned.
