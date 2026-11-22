import json, time
import httpx
import pytest
from grokbot_davinci.worker import Worker, validate_url


def test_url_policy():
    assert validate_url("https://relay.example/") == "https://relay.example"
    for url in [
        "http://relay.example",
        "https://u:p@relay.example",
        "https://relay.example/x",
        "https://relay.example?q=x",
    ]:
        with pytest.raises(ValueError):
            validate_url(url)


def test_worker_retries_receipt_not_execution():
    calls = []
    posts = []

    def handler(request):
        if request.url.path == "/worker/claim":
            return httpx.Response(
                200,
                json={
                    "job": {
                        "id": "12345678-1234-4234-8234-123456789abc",
                        "operation": "version",
                        "lease": "l" * 40,
                        "expires_at": time.time() + 15,
                    }
                },
            )
        posts.append(json.loads(request.content))
        if len(posts) == 1:
            raise httpx.ConnectError("offline")
        return httpx.Response(200, json={"status": "duplicate"})

    with httpx.Client(
        transport=httpx.MockTransport(handler), base_url="https://relay.example"
    ) as c:
        w = Worker(
            c,
            "mac",
            reader=lambda op, timeout: (
                calls.append(op) or {"ok": True, "result": {"version": "21"}}
            ),
        )
        assert w.run_once()
    assert calls == ["version"] and posts[0] == posts[1]


def test_worker_rejects_unrecognized_operation_and_expired_jobs():
    for op, expiry in [("eval", time.time() + 15), ("version", time.time() - 1)]:

        def handler(request):
            return httpx.Response(
                200,
                json={
                    "job": {
                        "id": "12345678-1234-4234-8234-123456789abc",
                        "operation": op,
                        "lease": "l" * 40,
                        "expires_at": expiry,
                    }
                },
            )

        with httpx.Client(
            transport=httpx.MockTransport(handler), base_url="https://relay.example"
        ) as c:
            with pytest.raises(ValueError):
                Worker(
                    c, "mac", reader=lambda *_: pytest.fail("must not execute")
                ).run_once()


def test_worker_does_not_follow_redirects_or_accept_path_injection():
    def handler(request):
        return httpx.Response(
            200,
            json={
                "job": {
                    "id": "../../mcp",
                    "operation": "version",
                    "lease": "l" * 40,
                    "expires_at": time.time() + 15,
                }
            },
        )

    with httpx.Client(
        transport=httpx.MockTransport(handler), base_url="https://relay.example"
    ) as c:
        with pytest.raises(ValueError):
            Worker(
                c, "mac", reader=lambda *_: pytest.fail("must not execute")
            ).run_once()


def test_worker_offline_no_execution():
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"job": None})
        ),
        base_url="https://relay.example",
    ) as c:
        assert not Worker(
            c, "mac", reader=lambda *_: pytest.fail("must not execute")
        ).run_once()


@pytest.mark.parametrize(
    "operation,kind,remaining,expected",
    [
        ("edit", "copy_project", 30, 15),
        ("edit", "relink_media", 30, 8),
        ("prepare", "copy_project", 30, 8),
        ("edit", "copy_project", 5, 4),
    ],
)
def test_only_project_backup_copy_gets_bounded_extension(
    operation, kind, remaining, expected
):
    from grokbot_davinci.editor import EditPolicy

    calls = []
    action = (
        {
            "kind": "copy_project",
            "name": "Protected copy",
            "backup_path": "/safe/backup.drp",
        }
        if kind == "copy_project"
        else {
            "kind": "relink_media",
            "media_id": "media-123",
            "expected_old_path": "/missing/clip.mov",
            "new_path": "/safe/clip.mov",
            "sha256": "a" * 64,
            "size": 100,
            "expected_frames": 139,
            "expected_fps": 23.976,
            "expected_resolution": "1920x1080",
            "expected_codec": "Apple ProRes 4444",
        }
    )
    payload = {
        "project_id": "project-123",
        "timeline_id": "timeline-123",
        "action": action,
    }
    if operation == "edit":
        payload["command_id"] = "abcdef01-1234-4234-8234-123456789abc"

    def handler(request):
        if request.url.path == "/worker/claim":
            return httpx.Response(
                200,
                json={
                    "job": {
                        "id": "12345678-1234-4234-8234-123456789abc",
                        "operation": operation,
                        "lease": "l" * 40,
                        "expires_at": 1000 + remaining,
                        "payload": payload,
                    }
                },
            )
        return httpx.Response(200, json={"status": "completed"})

    with httpx.Client(
        transport=httpx.MockTransport(handler), base_url="https://relay.example"
    ) as client:
        worker = Worker(
            client,
            "mac",
            clock=lambda: 1000,
            policy=EditPolicy(enabled=True),
            reader=lambda op, timeout, *_: (
                calls.append(timeout) or {"ok": True, "result": {}}
            ),
        )
        assert worker.run_once()
    assert calls == [expected]


def test_worker_stops_when_resolve_closes():
    from grokbot_davinci.worker import run_while_resolve_open

    class Fake:
        calls = 0
        presence = []

        def set_presence(self, online):
            self.presence.append(online)

        def run_once(self):
            self.calls += 1
            return False

    ticks = [True, True, True, False]
    slept = []
    worker = Fake()
    run_while_resolve_open(worker, is_running=lambda: ticks.pop(0), sleep=slept.append)
    assert worker.calls == 2 and slept == [5, 5]
    assert worker.presence == [True, False]


def test_worker_does_not_poll_when_resolve_is_closed():
    from grokbot_davinci.worker import run_while_resolve_open

    class Fake:
        presence = []

        def set_presence(self, online):
            self.presence.append(online)

        def run_once(self):
            raise AssertionError("must not poll the relay")

    worker = Fake()
    run_while_resolve_open(worker, is_running=lambda: False, sleep=lambda _: None)
    assert worker.presence == [False]


def test_presence_ignores_older_relays_without_the_route():
    from grokbot_davinci.worker import Worker

    def handler(request):
        assert request.url.path == "/worker/presence"
        return httpx.Response(404)

    with httpx.Client(
        transport=httpx.MockTransport(handler), base_url="https://relay.example"
    ) as client:
        Worker(client, "mac").set_presence(False)


def test_known_resolve_errors_are_not_swallowed(monkeypatch):
    from unittest.mock import Mock
    from grokbot_davinci import worker as module
    from grokbot_davinci.editor import EditPolicy

    class Boom:
        @classmethod
        def connect(cls):
            raise RuntimeError("resolve_unavailable")

    monkeypatch.setattr(module, "ResolveAdapter", Boom)
    sender = Mock()
    module._read("version", sender, {}, EditPolicy())
    result = sender.send.call_args.args[0]
    assert result["ok"] is False and result["result"]["error"] == "resolve_unavailable"
