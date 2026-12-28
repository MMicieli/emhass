# DRAFT upstream PR text (not submitted)

**Title:** chore(deps): allow newer uvicorn releases (#1220)

**Summary**
Replaces the exact `uvicorn==0.30.6` pin with `uvicorn>=0.30.6` in `pyproject.toml` and `conda/meta.yaml`. The pin came from #698, where newer Uvicorn broke `ProxyHeadersMiddleware` and where the fix also needed tini and a Gunicorn exclusion. The forwarded-header test now checks behaviour (loopback, `::1` and the Supervisor address keep their own client address and scheme when they send `X-Forwarded-For`/`X-Forwarded-Proto`) instead of asserting Uvicorn's internal `trusted_hosts` set, which broke from 0.34. No production code changes, no new dependency, no upper bound.

**What was tested**
- Linux, real Gunicorn with `uvicorn.workers.UvicornWorker` and the repository's `gunicorn.conf.py`: start-up, forwarded-header spoof refused on the ingress and API ports, SIGHUP reload, worker SIGTERM/SIGKILL respawn, the `max_requests` restart from #698, SIGTERM shutdown. Uvicorn 0.30.6 on Python 3.12, 3.13, 3.14; 0.34.3 and 0.55.0 on 3.12; 0.58.0 on 3.12, 3.13, 3.14. Negative controls confirm the checks detect a trusting server and a restart.
- CI on a fork: full pytest on Python 3.12, 3.13, 3.14 (Linux) and 3.12, 3.14 (Windows) with Uvicorn 0.58.0; AMD64 and ARM64 Docker builds with runtime-import, offline-start and non-root-start checks (images contain 0.58.0).

**Not tested / limits (please read)**
- macOS jobs did not run on the fork (GitHub runner allocation); they are not claimed as passing.
- The full test suite ran only against Uvicorn 0.58.0; older versions ran the lifecycle checks and the Uvicorn-specific tests.
- The conda recipe was not built.
- EMHASS has no WebSocket route, so WebSocket coverage is the handshake gate only. Ingress was tested from loopback, not a real Supervisor.
- One 0.30.6 run saw 1 failed request out of 200 while the worker was being replaced under `MAX_REQUESTS=50` (1 in 1,200 across six 0.30.6 samples; 0 elsewhere): a restart race, not specific to the floor.

**Risk to be aware of**
`uvicorn.workers` is deprecated and emits a `DeprecationWarning` on import. No removal date is announced, so no cap is added. If a release removes it, `tests/test_web_server.py` now fails in Linux CI (the import is no longer inside the skip), and the Docker build would break at build time. A scheduled run of the Gunicorn-gated tests against the latest Uvicorn, or Dependabot with the existing osv-scanner, would catch this early; that is the maintainers' call and is not part of this PR.