"""Mac worker: makes outbound HTTPS requests only, never opens a listening socket."""

import argparse
import json
import multiprocessing
import shutil
import subprocess
import os
import stat
from pathlib import Path
import time
from urllib.parse import urlsplit
import httpx
from .adapter import ResolveAdapter
from .protocol import Job, MAX_BODY, MAX_RESULT
from .edits import Plan, prepare
from .editor import Editor, EditPolicy


def validate_url(url, allow_loopback_http=False):
    parsed = urlsplit(url)
    if (
        parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in ("", "/")
        or not parsed.hostname
    ):
        raise ValueError(
            "Relay must be an origin URL without credentials, path or query"
        )
    if parsed.scheme != "https" and not (
        allow_loopback_http
        and parsed.scheme == "http"
        and parsed.hostname == "127.0.0.1"
    ):
        raise ValueError("HTTPS required (explicit loopback HTTP is for tests only)")
    return url.rstrip("/")


def _read(operation, sender, payload, policy):
    try:
        if operation == "edit" and not policy.enabled:
            raise PermissionError("edits_disabled")
        if operation == "prepare":
            sender.send(dict(ok=True, result=prepare(payload)))
            return
        adapter = ResolveAdapter.connect()
        if operation == "edit":
            result = Editor(adapter.resolve, policy).execute(
                Plan.model_validate(payload)
            )
        elif operation == "inspect":
            result = adapter.inspect(payload)
        else:
            result = adapter.execute(operation)
        encoded = json.dumps(result, allow_nan=False).encode()
        if len(encoded) > MAX_RESULT:
            raise ValueError("too_large")
        sender.send(dict(ok=True, result=result))
    except Exception as exc:
        code = str(exc)
        if code not in {
            "resolve_unavailable",
            "edits_disabled",
            "too_large",
            "unsupported_operation",
        }:
            code = "operation_failed"
        sender.send(
            dict(
                ok=False,
                result={
                    "error": code,
                    "mutation_outcome": "unknown_or_partial_do_not_retry"
                    if operation == "edit"
                    else "not_applicable",
                },
            )
        )
    finally:
        sender.close()


def read_bounded(operation, timeout, payload=None, policy=None):
    """A stuck native scripting call cannot wedge the network worker indefinitely."""
    ctx = multiprocessing.get_context("spawn")
    receiver, sender = ctx.Pipe(duplex=False)
    process = ctx.Process(
        target=_read, args=(operation, sender, payload or {}, policy or EditPolicy())
    )
    process.start()
    sender.close()
    try:
        if not receiver.poll(timeout):
            return dict(
                ok=False,
                result={
                    "error": "resolve_timeout",
                    "mutation_outcome": "unknown_or_partial_do_not_retry"
                    if operation == "edit"
                    else "not_applicable",
                },
            )
        return receiver.recv()
    except EOFError:
        return dict(
            ok=False,
            result={
                "error": "resolve_unavailable",
                "mutation_outcome": "unknown_or_partial_do_not_retry"
                if operation == "edit"
                else "not_applicable",
            },
        )
    finally:
        receiver.close()
        process.join(timeout=0.2)
        if process.is_alive():
            process.terminate()
            process.join(timeout=1)
        if process.is_alive():
            process.kill()
            process.join()



def resolve_process_running():
    """True when DaVinci Resolve itself is running, not the Connector or Review apps."""
    pgrep = shutil.which("pgrep")
    if not pgrep:
        return False
    try:
        exact = subprocess.run(
            [pgrep, "-x", "Resolve"], capture_output=True, timeout=2
        )
        if exact.returncode == 0:
            return True
        path = subprocess.run(
            [pgrep, "-f", "/Applications/DaVinci Resolve/DaVinci Resolve.app"],
            capture_output=True,
            timeout=2,
        )
        return path.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _notify_presence(worker, online):
    method = getattr(worker, "set_presence", None)
    if callable(method):
        method(online)


def run_while_resolve_open(worker, is_running=resolve_process_running, sleep=time.sleep):
    """Poll the relay only while Resolve is running; return when it quits."""
    try:
        if not is_running():
            print("Resolve is not running; worker stopping.", flush=True)
            return
        _notify_presence(worker, True)
        while is_running():
            try:
                worker.run_once()
                sleep(5)
            except httpx.HTTPStatusError as e:
                if e.response.status_code in (401, 403):
                    raise SystemExit(
                        "Worker authorization rejected; check provisioning"
                    ) from None
                print("Relay rejected request; retrying in 5 seconds", flush=True)
                sleep(5)
            except (httpx.TransportError, ValueError):
                print(
                    "Relay unavailable or invalid job; retrying in 5 seconds",
                    flush=True,
                )
                sleep(5)
        print("Resolve closed; worker stopping.", flush=True)
    finally:
        _notify_presence(worker, False)


class Worker:
    def __init__(
        self, client, worker_id, reader=read_bounded, clock=time.time, policy=None
    ):
        self.policy = policy or EditPolicy()
        self.client, self.worker_id, self.reader, self.clock = (
            client,
            worker_id,
            reader,
            clock,
        )

    def set_presence(self, online):
        """Tell the relay the session started or ended. Older relays may lack the route."""
        try:
            r = self.client.post(
                "/worker/presence",
                json={"worker_id": self.worker_id, "online": bool(online)},
            )
            if r.status_code in (404, 405):
                return
            r.raise_for_status()
        except (httpx.HTTPStatusError, httpx.TransportError):
            print(
                "Relay did not acknowledge session "
                + ("start." if online else "close."),
                flush=True,
            )

    def run_once(self):
        # Buffered by httpx; reject a misconfigured/hostile relay before JSON processing.
        with self.client.stream(
            "POST", "/worker/claim", json={"worker_id": self.worker_id}
        ) as r:
            r.raise_for_status()
            raw = bytearray()
            for chunk in r.iter_bytes():
                raw.extend(chunk)
                if len(raw) > MAX_BODY:
                    raise ValueError("oversized_claim")
        payload = json.loads(raw)
        if set(payload) != {"job"}:
            raise ValueError("invalid_claim")
        if payload["job"] is None:
            return False
        job = Job.model_validate(payload["job"])
        remaining = job.expires_at - self.clock()
        if remaining <= 1 or remaining > 61:
            raise ValueError("invalid_job_expiry")
        if job.operation == "edit" and not self.policy.enabled:
            result = {"ok": False, "result": {"error": "worker_edits_disabled"}}
        elif job.operation in ("edit", "inspect", "prepare"):
            # Backup + import + readback is one finite, at-most-once operation.
            # Only project copying gets a15s ceiling; every other native call stays8s.
            from .timeline_edits import SLOW_KINDS

            action_kind = (
                job.payload.get("action", {}).get("kind")
                if job.operation == "edit"
                else None
            )
            bound = 15 if action_kind == "copy_project" else SLOW_KINDS.get(action_kind, 8)
            result = self.reader(
                job.operation, min(bound, remaining - 1), job.payload, self.policy
            )
        else:
            result = self.reader(job.operation, min(8, remaining - 1))
        if len(json.dumps(result, allow_nan=False).encode()) > MAX_RESULT:
            result = dict(ok=False, result={"error": "result_too_large"})
        completion = dict(worker_id=self.worker_id, lease=job.lease, **result)
        # One execution only. Transport retry repeats its receipt, never the Resolve call.
        for attempt in range(2):
            try:
                r = self.client.post(f"/worker/jobs/{job.id}/complete", json=completion)
                if r.status_code == 409:
                    return True  # expired/rejected; never replay execution
                r.raise_for_status()
                return True
            except httpx.TransportError:
                if attempt:
                    raise
        return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--relay", required=True)
    parser.add_argument("--token-file", required=True)
    parser.add_argument("--worker-id", default="peters-mac")
    parser.add_argument(
        "--session-file",
        help="Ignored; kept so older launchers do not fail. Sessions no longer expire.",
    )
    parser.add_argument(
        "--allow-edits",
        action="store_true",
        help="Enable typed edits on registered working copies; every edit is logged locally",
    )
    parser.add_argument(
        "--state", help="Owner-only working-copy registry and edit-log SQLite file"
    )
    parser.add_argument("--import-root", action="append", default=[])
    parser.add_argument("--output-root", action="append", default=[])
    args = parser.parse_args()
    policy = EditPolicy(
        args.allow_edits,
        args.state or "",
        tuple(args.import_root),
        tuple(args.output_root),
    )
    if args.allow_edits:
        if not args.state:
            raise SystemExit("--state required with --allow-edits")
        state = Path(args.state)
        state.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if state.parent.stat().st_mode & 0o077:
            raise SystemExit("State directory must be owner-only")
        if state.exists() and state.stat().st_mode & 0o077:
            raise SystemExit("State file must be owner-only")
        os.umask(0o077)
    url = validate_url(args.relay)
    path = Path(args.token_file)
    mode = path.stat().st_mode
    if not stat.S_ISREG(mode) or mode & 0o077:
        raise SystemExit("Token file must be a regular owner-only file (chmod 600)")
    token = path.read_text().strip()
    if not 32 <= len(token) <= 256:
        raise SystemExit("Invalid worker token")
    headers = {"Authorization": "Bearer " + token}
    if args.session_file:
        print(
            "Ignoring --session-file; the worker no longer uses a time-limited session.",
            flush=True,
        )
    with httpx.Client(
        base_url=url,
        headers=headers,
        timeout=12,
        follow_redirects=False,
        trust_env=False,
    ) as client:
        run_while_resolve_open(Worker(client, args.worker_id, policy=policy))
