#!/usr/bin/env python3
"""Linux evidence for uvicorn under gunicorn (EMHASS #1220).

Evidence harness for a preflight branch. It is not part of the upstream change.

Runs the repository's own ``gunicorn.conf.py`` with ``uvicorn.workers.UvicornWorker`` and checks:
start-up, forwarded-header trust, WebSocket handshakes, SIGHUP reload, worker termination and
respawn, the max_requests restart (#698) and a SIGTERM shutdown. Every outcome is recorded as PASS
or FAIL, with the observed values, in ``results.json``. Nothing is skipped silently.

Limits: EMHASS has no WebSocket route, so the WebSocket checks exercise the handshake gate only
(``require_api_token_websocket``), not a real WebSocket conversation. There is no ``tini`` as
PID 1 and no Home Assistant Supervisor, so ingress is exercised from loopback, a peer that must be
refused. The trust-control check starts a server that trusts every forwarder, to show that the
spoof used by the forwarded-header checks is detectable when trust is wrong.
"""

from __future__ import annotations

import asyncio
import http.client
import importlib.metadata as md
import json
import os
import pathlib
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time

REPO = pathlib.Path(__file__).resolve().parents[2]
OUT = pathlib.Path(os.environ.get("EVIDENCE_DIR", REPO / "evidence_out"))
OUT.mkdir(parents=True, exist_ok=True)
API_PORT, INGRESS_PORT = 15000, 18099
SUPERVISOR = "172.30.32.2"  # DEFAULT_INGRESS_PEERS in emhass.api_auth
# Log lines that mean the process misbehaved. "was sent SIGKILL" is gunicorn's message when a
# worker is killed from outside, so it is expected only after the deliberate SIGKILL check.
BAD = re.compile(
    r"Traceback|CRITICAL|WORKER TIMEOUT|was sent SIGKILL|Unhandled|AttributeError|SIGCHLD"
)
TOKEN = secrets.token_urlsafe(32)
results: list[dict] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    results.append({"check": name, "result": "PASS" if ok else "FAIL", "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}", flush=True)


def http_status(port, path, headers=None, method="GET", timeout=10):
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
        conn.request(method, path, headers=headers or {})
        status = conn.getresponse().status
        conn.close()
        return status
    except Exception:  # noqa: BLE001 - a refused or reset connection is an observation, not a crash
        return None


async def ws_handshake(port, headers=None):
    from websockets.asyncio.client import connect
    from websockets.exceptions import InvalidStatus

    try:
        async with connect(
            f"ws://127.0.0.1:{port}/api/v1/last-run",
            additional_headers=headers or {},
            open_timeout=10,
        ):
            return 101
    except InvalidStatus as exc:
        return exc.response.status_code
    except Exception as exc:  # noqa: BLE001
        return f"error:{type(exc).__name__}"


class Server:
    def __init__(
        self, label: str, extra_env: dict | None = None, extra_args: list[str] | None = None
    ):
        self.label = label
        self.data = pathlib.Path(tempfile.mkdtemp(prefix="emhass-data-"))
        for name in ("long_train_data.pkl", "opt_res_latest.csv"):  # what the container copies
            shutil.copy(REPO / "data" / name, self.data)
        self.log_path = OUT / f"server-{label}.log"
        env = {
            **os.environ,
            "PORT": str(API_PORT),
            "IP": "127.0.0.1",
            "EMHASS_INGRESS_PORT": str(INGRESS_PORT),
            "DATA_PATH": f"{self.data}/",
            "EMHASS_API_TOKEN": TOKEN,
            "LOG_LEVEL": "info",
            "WEB_CONCURRENCY": "1",
            "PYTHONUNBUFFERED": "1",
            **(extra_env or {}),
        }
        self.log = open(self.log_path, "wb")  # noqa: SIM115 - lives as long as the server
        self.proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "gunicorn",
                "emhass.web_server:app",
                "-c",
                "gunicorn.conf.py",
                "-k",
                "uvicorn.workers.UvicornWorker",
                *(extra_args or []),
            ],
            cwd=REPO,
            env=env,
            stdout=self.log,
            stderr=subprocess.STDOUT,
        )

    def text(self) -> str:
        self.log.flush()
        return self.log_path.read_text(errors="replace")

    def workers(self) -> list[int]:
        out = subprocess.run(["pgrep", "-P", str(self.proc.pid)], capture_output=True, text=True)
        return sorted(int(p) for p in out.stdout.split())

    def wait_ready(self, timeout=240) -> tuple[bool, float]:
        start = time.monotonic()
        while time.monotonic() - start < timeout:
            if self.proc.poll() is not None:
                return False, time.monotonic() - start
            if (
                http_status(API_PORT, "/healthz") in (200, 503)
                and "Full initialization completed" in self.text()
            ):
                return True, time.monotonic() - start
            time.sleep(1)
        return False, time.monotonic() - start

    def wait_healthy(self, timeout=60) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if http_status(API_PORT, "/healthz") in (200, 503):
                return True
            time.sleep(0.5)
        return False

    def stop(self, timeout=45) -> tuple[int | None, float]:
        start = time.monotonic()
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
        try:
            code = self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            code = None
        return code, time.monotonic() - start


def bad_since(server: Server, offset: int, allow_sigkill=False) -> list[str]:
    found = BAD.findall(server.text()[offset:])
    return [m for m in found if not (allow_sigkill and m == "was sent SIGKILL")]


def check_startup(server: Server) -> int:
    ready, secs = server.wait_ready()
    record("startup: /healthz answers and initialisation completes", ready, f"{secs:.1f}s")
    baseline = BAD.findall(server.text())
    record("startup: no traceback or worker error in the log", not baseline, f"{baseline[:5]}")
    record("startup: exactly one worker", len(server.workers()) == 1, f"workers={server.workers()}")
    return len(server.text())


def check_forwarded_headers(server: Server) -> None:
    bearer = {"Authorization": f"Bearer {TOKEN}"}
    spoof = {**bearer, "X-Forwarded-For": SUPERVISOR, "X-Forwarded-Proto": "https"}
    spoof2 = {
        **bearer,
        "X-Forwarded-For": f"{SUPERVISOR}, 127.0.0.1",
        "X-Real-IP": SUPERVISOR,
        "Forwarded": f"for={SUPERVISOR};proto=https",
    }
    cases = [
        (
            "ingress port, loopback peer, valid token, no forwarding header",
            INGRESS_PORT,
            bearer,
            403,
        ),
        (
            "ingress port, loopback peer posing as the Supervisor via X-Forwarded-For",
            INGRESS_PORT,
            spoof,
            403,
        ),
        (
            "ingress port, loopback peer, chained X-Forwarded-For + X-Real-IP + Forwarded",
            INGRESS_PORT,
            spoof2,
            403,
        ),
        (
            "API port, no credentials, X-Forwarded-For names the Supervisor",
            API_PORT,
            {"X-Forwarded-For": SUPERVISOR},
            401,
        ),
    ]
    for label, port, headers, expected in cases:
        got = http_status(port, "/api/v1/last-run", headers)
        record(
            f"forwarded-header trust: {label}", got == expected, f"expected {expected}, got {got}"
        )
    got = http_status(API_PORT, "/api/v1/last-run", bearer)
    record("sanity: API port accepts the bearer token", got not in (None, 401, 403), f"got {got}")
    got = asyncio.run(ws_handshake(INGRESS_PORT, spoof))
    record(
        "forwarded-header trust: WebSocket on the ingress port posing as the Supervisor",
        got == 403,
        f"expected 403, got {got}",
    )


def check_websocket(server: Server) -> None:
    got = asyncio.run(ws_handshake(API_PORT))
    record(
        "websocket: handshake without a token is refused", got == 401, f"expected 401, got {got}"
    )
    got = asyncio.run(ws_handshake(API_PORT, {"Authorization": f"Bearer {TOKEN}"}))
    record(
        "websocket: handshake with the token is not refused for credentials",
        got not in (401, 403) and not str(got).startswith("error"),
        f"got {got}",
    )
    record("websocket: server healthy afterwards", server.wait_healthy(15))


def check_reload(server: Server) -> None:
    before, offset = server.workers(), len(server.text())
    server.proc.send_signal(signal.SIGHUP)
    end, after = time.monotonic() + 90, server.workers()
    while time.monotonic() < end:
        after = server.workers()
        if len(after) == 1 and set(after) != set(before) and server.wait_healthy(2):
            break
        time.sleep(1)
    record(
        "reload: SIGHUP replaces the worker and the server keeps answering",
        len(after) == 1 and set(after) != set(before) and server.wait_healthy(15),
        f"workers {before} -> {after}",
    )
    bad = bad_since(server, offset)
    record("reload: no traceback or worker error", not bad, f"{bad[:5]}")


def check_worker_death(server: Server, sig: int, name: str) -> None:
    before, offset = server.workers(), len(server.text())
    if not before:
        record(f"worker {name}: a worker existed", False, "no worker found")
        return
    os.kill(before[0], sig)
    end, after = time.monotonic() + 90, []
    while time.monotonic() < end:
        after = server.workers()
        if len(after) == 1 and after[0] != before[0] and server.wait_healthy(2):
            break
        time.sleep(1)
    record(
        f"worker {name}: the master respawns the worker and the server answers again",
        len(after) == 1 and after[0] != before[0] and server.wait_healthy(15),
        f"worker {before} -> {after}",
    )
    bad = bad_since(server, offset, allow_sigkill=(sig == signal.SIGKILL))
    record(f"worker {name}: no unexpected traceback or worker error", not bad, f"{bad[:5]}")


def check_shutdown(server: Server) -> None:
    # An idle keep-alive connection stays open across the signal, as a browser tab would.
    conn = http.client.HTTPConnection("127.0.0.1", API_PORT, timeout=10)
    conn.request("GET", "/healthz")
    conn.getresponse().read()
    offset = len(server.text())
    code, secs = server.stop()
    conn.close()
    text = server.text()[offset:]
    record("shutdown: SIGTERM exits with status 0", code == 0, f"exit={code} after {secs:.1f}s")
    record(
        "shutdown: finished well inside graceful_timeout (60 s)",
        code is not None and secs < 30,
        f"{secs:.1f}s",
    )
    record(
        "shutdown: handled the signal and ran the on_exit hook",
        "Handling signal: term" in text and "EMHASS server is shutting down" in text,
        "Handling signal: term" if "Handling signal: term" in text else "signal line missing",
    )
    bad = BAD.findall(text)
    record("shutdown: no traceback, SIGKILL or worker timeout", not bad, f"{bad[:5]}")


def check_max_requests() -> None:
    server = Server("max-requests", {"MAX_REQUESTS": "50", "MAX_REQUESTS_JITTER": "0"})
    try:
        ready, _ = server.wait_ready()
        record("max_requests (#698): server starts with MAX_REQUESTS=50", ready)
        if not ready:
            return
        before, offset = server.workers(), len(server.text())
        failures = 0
        for _ in range(200):
            if http_status(API_PORT, "/healthz") not in (200, 503):
                failures += 1
                time.sleep(0.2)
        end, seen = time.monotonic() + 60, set(before)
        while time.monotonic() < end and len(seen) < 3:
            seen.update(server.workers())
            time.sleep(0.5)
        record(
            "max_requests (#698): the worker is replaced after the limit",
            len(seen) > len(before),
            f"worker pids seen {sorted(seen)}",
        )
        record(
            "max_requests (#698): the server answers afterwards",
            server.wait_healthy(30),
            f"{failures} of 200 requests failed during restarts",
        )
        bad = bad_since(server, offset)
        record(
            "max_requests (#698): no SIGCHLD, timeout, traceback or AttributeError",
            not bad,
            f"{bad[:5]}",
        )
        code, secs = server.stop()
        record(
            "max_requests (#698): clean shutdown afterwards",
            code == 0,
            f"exit={code} after {secs:.1f}s",
        )
    finally:
        if server.proc.poll() is None:
            server.proc.kill()


def check_max_requests_control() -> None:
    """Negative control: under the shipped default (MAX_REQUESTS=0) the worker is never replaced.

    Shows the replacement seen with MAX_REQUESTS=50 is caused by the limit and that the check can
    tell a restart from no restart.
    """
    server = Server("max-requests-control")
    try:
        ready, _ = server.wait_ready()
        record("max_requests control: server starts with the shipped default", ready)
        if not ready:
            return
        before = server.workers()
        for _ in range(200):
            http_status(API_PORT, "/healthz")
        time.sleep(3)
        after = server.workers()
        record(
            "max_requests control: no replacement after 200 requests at the default",
            after == before and len(after) == 1,
            f"workers {before} -> {after}",
        )
        server.stop()
    finally:
        if server.proc.poll() is None:
            server.proc.kill()


def check_trust_control() -> None:
    """Negative control: with every forwarder trusted the same spoof must get through.

    gunicorn applies command-line settings after the config file, so ``--forwarded-allow-ips '*'``
    overrides the shipped empty list. If this check fails, the 403 results above prove nothing.
    """
    server = Server("trust-control", extra_args=["--forwarded-allow-ips", "*"])
    try:
        ready, _ = server.wait_ready()
        record("trust control: server that trusts every forwarder starts", ready)
        if not ready:
            return
        bearer = {"Authorization": f"Bearer {TOKEN}"}
        plain = http_status(INGRESS_PORT, "/api/v1/last-run", bearer)
        spoof = http_status(
            INGRESS_PORT, "/api/v1/last-run", {**bearer, "X-Forwarded-For": SUPERVISOR}
        )
        record(
            "trust control: without a forwarding header the loopback peer is still refused",
            plain == 403,
            f"expected 403, got {plain}",
        )
        record(
            "trust control: the same spoof is accepted when forwarders are trusted",
            spoof not in (None, 401, 403),
            f"expected anything but 403, got {spoof}",
        )
        server.stop()
    finally:
        if server.proc.poll() is None:
            server.proc.kill()


def main() -> int:
    versions = {p: md.version(p) for p in ("uvicorn", "gunicorn", "websockets", "h11", "quart")}
    versions["python"] = sys.version.split()[0]
    print("versions:", json.dumps(versions), flush=True)
    server = Server("lifecycle")
    try:
        check_startup(server)
        if server.proc.poll() is None and http_status(API_PORT, "/healthz") in (200, 503):
            check_forwarded_headers(server)
            check_websocket(server)
            check_reload(server)
            check_worker_death(server, signal.SIGTERM, "SIGTERM")
            check_worker_death(server, signal.SIGKILL, "SIGKILL")
            check_shutdown(server)
        else:
            record(
                "lifecycle checks", False, "server did not start; later checks not run (NOT_RUN)"
            )
    finally:
        if server.proc.poll() is None:
            server.proc.kill()
    check_max_requests()
    check_max_requests_control()
    check_trust_control()
    failed = [r for r in results if r["result"] == "FAIL"]
    (OUT / "results.json").write_text(
        json.dumps({"versions": versions, "results": results}, indent=2)
    )
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as fh:
            fh.write(
                f"### uvicorn {versions['uvicorn']} / Python {versions['python']}: "
                f"{len(results) - len(failed)} passed, {len(failed)} failed\n\n"
            )
            fh.write("| result | check | detail |\n|---|---|---|\n")
            for r in results:
                fh.write(f"| {r['result']} | {r['check']} | {r['detail']} |\n")
    print(f"{len(results) - len(failed)} passed, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
