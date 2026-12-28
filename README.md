# Qualification evidence: EMHASS #1220 Uvicorn modernisation

Prepared 2026-12-28 17:08 for review from another computer. Nothing here has been submitted upstream.

## What is being qualified
Replace `uvicorn==0.30.6` with `uvicorn>=0.30.6` in `pyproject.toml` and `conda/meta.yaml` (Uvicorn only; no CVXPY change), with regression tests that assert forwarded-header trust by behaviour instead of Uvicorn internals. 4 files, +24/-5. Rebase of fork PR MMicieli/emhass#99.

| Item | Where |
|---|---|
| Candidate, staged on the fork (based on fork master) | MMicieli/emhass PR #139, branch `preflight/chore-1220-relax-uvicorn-pin-7b6f8b0dc662`, commit `7b6f8b0dc6626b39836bfa055512dca95618d227` |
| Candidate, based on upstream master 24a0e522 (for the eventual upstream PR) | branch `candidate/1220-relax-uvicorn-pin`, commit `ea46cdf1a01b518910c6e7e37c6ae4e91a45ed7e`; file contents identical to the staged candidate |
| Temporary evidence harness, never for upstream | MMicieli/emhass PR #140, head `ec374416d1377de3f5e27f16dedc899045a80979`; copy in `harness/` |
| Plain diff of the candidate | `ci_summary/pr139_candidate.diff` |
| Draft upstream PR text | `UPSTREAM_PR_DRAFT.md` |

## Results (all PASS unless stated)
- **Linux lifecycle, final run** (`lifecycle_run4_final_8_rows`): 32/32 checks in each of 8 rows: Python 3.12 x Uvicorn 0.30.6, 0.34.3, 0.55.0, 0.58.0; Python 3.13 and 3.14 x 0.30.6 and 0.58.0. Covers start-up, forwarded-header spoofing refused on the ingress and API ports, WebSocket handshake gate, SIGHUP reload, worker SIGTERM and SIGKILL respawn, max_requests=50 restart (#698), SIGTERM shutdown (exit 0).
- **Controls that show the checks can detect a defect:** a server that trusts every forwarder lets the same spoof through (HTTP 200); under the shipped default (MAX_REQUESTS=0) 200 requests do not replace the worker.
- **Fork CI on #139:** every non-macOS check passed. Linux pytest 13,862 passed / 47 skipped on Python 3.12, 3.13, 3.14 with `uvicorn==0.58.0`; Windows 13,699 passed / 210 skipped; AMD64 and ARM64 Docker builds passed runtime-import, offline-start and non-root-start steps; both images contain uvicorn 0.58.0 (`docker_image_packages`).
- **Local Windows** (`local_windows`): full pytest 13,624 passed / 285 skipped on Python 3.12.14, 3.13.15 and 3.14.7 with Uvicorn 0.58.0. The Gunicorn-gated tests skip on Windows; the Unix-stub runs are indicative only.
- **Independent reviews:** first review (staging) approved with conditions; final review approved with conditions (below). Reviewer reports are reproduced in the session record, not in this folder.

## NOT RUN or not covered (do not read these as passes)
- **macOS jobs (2):** cancelled before any runner was allocated (runner=NONE, 0 steps). NOT_RUN, an infrastructure cancellation, not a test failure. Not rerun.
- `gh pr checks` may label those jobs "fail"; they did not execute.
- Full pytest suite was run only against Uvicorn 0.58.0 (CI resolves the latest). Older versions ran the lifecycle harness and the Uvicorn-specific tests, not the whole suite.
- The conda recipe was never built.
- EMHASS has no WebSocket route: the WebSocket rows test the handshake gate only.
- Ingress was exercised from loopback only (no real Home Assistant Supervisor, no tini as PID 1).
- 0.34.x was tested at 0.34.3 only.
- The 'Full initialization completed' readiness and worker-count checks rely on one worker; any child process EMHASS adds later would need the harness updated.

## Known observation
One Uvicorn 0.30.6 row in run 3 recorded "1 of 200 requests failed during restarts" under MAX_REQUESTS=50 (a worker exits right after start, so a connection queued to it can be dropped). Across six 0.30.6 samples that is 1 failed request in 1,200; every other version, and the final run, had 0. Treated as a restart race inherent to max_requests, not as a floor defect.

## Dependency bound decision
`uvicorn>=0.30.6`, no upper bound, no new worker dependency. Evidence for the floor: lifecycle passes at 0.30.6 on Python 3.12, 3.13 and 3.14. Nothing failed at any tested version, so a higher floor would be arbitrary. No removal of `uvicorn.workers` is announced, so a cap would be arbitrary. Risk accepted: `uvicorn.workers` is deprecated (DeprecationWarning at import in 0.58.0); a future release could remove it or change proxy-header handling, and the Docker build resolves dependencies at build time. What would change the decision: any lifecycle FAIL at a newer Uvicorn, an announced removal of `uvicorn.workers`, a reproduced spoof pass-through, or a failure at 0.30.6.

## Integrity and hygiene
- `SHA256SUMS.txt` lists every other file (LF line endings, no BOM, relative paths). Check with `sha256sum -c SHA256SUMS.txt` from this folder.
- Scrubbed from the Windows logs: the local user path. Removed: a git patch carrying the author email (replaced by a plain diff). A scan found no tokens or credentials; the harness's per-run API token is never recorded.