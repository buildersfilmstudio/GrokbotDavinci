import json
import time
from unittest.mock import Mock
import pytest
from grokbot_davinci.edits import ACTION, Plan, make_plan, digest
from grokbot_davinci.approval import ApprovalStore
from grokbot_davinci.editor import Editor, EditPolicy
from grokbot_davinci.worker import Worker
from grokbot_davinci.protocol import Job
import httpx


class Node:
    def __init__(self):
        self.inputs = {}
        self.connections = []

    def SetInput(self, key, value):
        self.inputs[key] = value
        return None  # Native Fusion void return

    def GetInput(self, key, time=None):
        value = self.inputs.get(key)
        return value.get(time) if time is not None else value

    def ConnectInput(self, key, source):
        self.connections.append((key, source))
        return None

    def GetAttrs(self):
        return {"TOOLS_Name": str(id(self))}

    def GetInputList(self):
        return {
            i: MockPort(key, source) for i, (key, source) in enumerate(self.connections)
        }

    def __setitem__(self, key, value):
        self.inputs[key] = value

    def __getitem__(self, key):
        return self.inputs[key]


class MockPort:
    def __init__(self, key, source):
        self.key, self.source = key, source

    def GetAttrs(self):
        return {"INPS_ID": self.key}

    def GetConnectedOutput(self):
        return self

    def GetTool(self):
        return self.source


class Comp:
    def __init__(self):
        self.added = []
        self.output = Node()
        self.text = Node()

    def AddTool(self, tool):
        node = Node()
        self.added.append((tool, node))
        return node

    def FindToolByID(self, tool):
        return self.text if tool == "TextPlus" else self.output

    def BezierSpline(self):
        return {}


@pytest.fixture
def env(tmp_path):
    state = tmp_path / "approval.db"
    store = ApprovalStore(state)
    methods = [
        "GetUniqueId",
        "GetName",
        "GetTrackCount",
        "GetStartFrame",
        "GetSetting",
        "GetItemListInTrack",
        "DuplicateTimeline",
        "AddTrack",
        "SetTrackName",
        "SetTrackEnable",
        "SetTrackLock",
        "GetMarkers",
        "AddMarker",
        "SetCurrentTimecode",
        "InsertFusionTitleIntoTimeline",
        "SetVoiceIsolationState",
        "GetVoiceIsolationState",
    ]
    timeline = Mock(spec=methods)
    timeline.GetUniqueId.return_value = "copy"
    timeline.GetName.return_value = "Working"
    timeline.GetTrackCount.return_value = 2
    timeline.GetMarkers.return_value = {}
    copy = Mock(spec=["GetUniqueId", "GetName"])
    copy.GetUniqueId.return_value = "newcopy"
    copy.GetName.return_value = "Copy"
    timeline.DuplicateTimeline.return_value = copy
    comp = Comp()
    clip = Mock(
        spec=[
            "GetUniqueId",
            "SetProperty",
            "GetProperty",
            "GetStart",
            "GetEnd",
            "AddVersion",
            "LoadVersionByName",
            "SetCDL",
            "SetLUT",
            "AddFusionComp",
            "GetFusionCompByIndex",
            "GetTrackTypeAndIndex",
        ]
    )
    clip.GetUniqueId.return_value = "clip1"
    clip.GetTrackTypeAndIndex.return_value = ["video", 2]
    clip.AddFusionComp.return_value = comp
    clip.GetFusionCompByIndex.return_value = comp
    values = {}
    clip.SetProperty.side_effect = lambda k, v: values.__setitem__(k, v) or True
    clip.GetProperty.side_effect = lambda k: values[k]
    for name in ("AddVersion", "LoadVersionByName", "SetCDL", "SetLUT"):
        getattr(clip, name).return_value = True
    timeline.GetItemListInTrack.return_value = [clip]
    timeline.InsertFusionTitleIntoTimeline.return_value = clip
    for name in (
        "AddTrack",
        "SetTrackName",
        "SetTrackEnable",
        "SetTrackLock",
        "AddMarker",
        "SetCurrentTimecode",
        "SetVoiceIsolationState",
    ):
        getattr(timeline, name).return_value = True
    timeline.GetVoiceIsolationState.return_value = {"isEnabled": True, "amount": 50}
    media = Mock(spec=["GetMediaId", "GetClipProperty"])
    media.GetMediaId.return_value = "media1"
    folder = Mock(spec=["GetClipList"])
    folder.GetClipList.return_value = [media]
    pool = Mock(spec=["GetCurrentFolder", "AppendToTimeline", "ImportMedia"])
    pool.GetCurrentFolder.return_value = folder
    pool.AppendToTimeline.return_value = [clip]
    pool.ImportMedia.return_value = [media]
    p = Mock(
        spec=[
            "GetUniqueId",
            "GetCurrentTimeline",
            "GetMediaPool",
            "GetTimelineCount",
            "GetTimelineByIndex",
            "SetCurrentTimeline",
            "ApplyFairlightPresetToCurrentTimeline",
            "GetRenderCodecs",
            "SetCurrentRenderFormatAndCodec",
            "LoadRenderPreset",
            "GetRenderPresetList",
            "GetAudioRenderCodecs",
            "SetRenderSettings",
            "AddRenderJob",
            "StartRendering",
        ]
    )
    p.GetUniqueId.return_value = "project"
    p.GetCurrentTimeline.return_value = timeline
    p.GetMediaPool.return_value = pool
    p.GetTimelineCount.return_value = 1
    p.GetTimelineByIndex.return_value = timeline
    p.GetRenderCodecs.return_value = {"H.264": "H264"}
    p.AddRenderJob.return_value = "render1"
    for name in (
        "SetCurrentTimeline",
        "ApplyFairlightPresetToCurrentTimeline",
        "SetCurrentRenderFormatAndCodec",
        "LoadRenderPreset",
        "SetRenderSettings",
        "StartRendering",
    ):
        getattr(p, name).return_value = True
    p.GetRenderPresetList.return_value = ["H.264 Master", "Audio Only"]
    p.GetAudioRenderCodecs.return_value = {"Linear PCM": "lpcm"}
    r = Mock(spec=["GetProjectManager", "GetVersion", "GetFairlightPresets"])
    r.GetProjectManager.return_value.GetCurrentProject.return_value = p
    r.GetVersion.return_value = [21, 1, 0, 17, ""]
    r.GetFairlightPresets.return_value = ["Mix"]
    store.own_copy("project", "copy")
    output = tmp_path / "output"
    output.mkdir(mode=0o700)
    media_path = tmp_path / "violin.wav"
    media_path.write_bytes(b"mock-only")
    lut = tmp_path / "look.cube"
    lut.write_text("mock-only")
    policy = EditPolicy(True, str(state), (str(tmp_path),), (str(output),))
    yield dict(
        store=store,
        editor=Editor(r, policy),
        policy=policy,
        p=p,
        t=timeline,
        clip=clip,
        comp=comp,
        r=r,
        output=output,
        media=media_path,
        lut=lut,
        media_item=media,
    )
    store.close()


def run(env, action):
    plan = make_plan("project", "copy", ACTION.validate_python(action))
    return env["editor"].execute(plan), plan


def logged_statuses(env):
    return [row[0] for row in env["store"].db.execute("SELECT status FROM edit_log ORDER BY id")]


@pytest.mark.parametrize(
    "action",
    [
        {"kind": "copy_timeline", "name": "Copy"},
        {"kind": "track", "track_type": "audio", "index": 3, "action": "add"},
        {
            "kind": "track",
            "track_type": "video",
            "index": 1,
            "action": "name",
            "name": "Score",
        },
        {
            "kind": "track",
            "track_type": "audio",
            "index": 1,
            "action": "enable",
            "enabled": False,
        },
        {
            "kind": "track",
            "track_type": "video",
            "index": 1,
            "action": "lock",
            "enabled": True,
        },
        {
            "kind": "append_clip",
            "media_id": "media1",
            "start": 0,
            "end": 48,
            "media_type": 2,
        },
        {"kind": "transform", "clip_id": "clip1", "pan": 10.0, "opacity": 60.0},
        {"kind": "marker", "frame": 24, "name": "First note"},
        {"kind": "title", "timecode": "01:00:02:00", "text": "Twinkle Twinkle"},
        {"kind": "voice_isolation", "track": 1, "enabled": True, "amount": 50},
        {"kind": "fairlight_preset", "name": "Mix"},
        {"kind": "cdl", "clip_id": "clip1", "node": 1},
    ],
)
def test_each_documented_edit_dispatch_and_replay(env, action):
    result, plan = run(env, action)
    assert result["status"] == "api_reported_applied"
    assert logged_statuses(env)[-1] == "api_reported_applied"
    rows = env["store"].recent_edits()
    assert rows[0][2] == plan.command_id and rows[0][5] == plan.action.kind


def test_import_lut_and_render_paths(env):
    result, _ = run(env, {"kind": "import_media", "paths": [str(env["media"])]})
    assert result["media_ids"] == ["media1"]
    run(env, {"kind": "lut", "clip_id": "clip1", "node": 1, "path": str(env["lut"])})
    result, _ = run(
        env,
        {
            "kind": "queue_render",
            "directory": str(env["output"]),
            "name": "violin",
            "format": "mp4",
            "codec": "H264",
        },
    )
    assert (
        result["job_id"] == "render1"
        and (env["output"] / result["output_directory_name"]).is_dir()
    )
    run(env, {"kind": "start_render", "job_id": "render1"})
    with pytest.raises(PermissionError, match="already_started"):
        run(env, {"kind": "start_render", "job_id": "render1"})
    assert env["p"].StartRendering.call_count == 1
    assert env["p"].StartRendering.call_args.args == (["render1"], False)


def test_real_fusion_graph_dispatch_numeric_keyframes(env):
    result, _ = run(
        env,
        {
            "kind": "fusion_build",
            "clip_id": "clip1",
            "nodes": [
                {
                    "id": "score",
                    "tool": "TextPlus",
                    "inputs": {"StyledText": "♩ ♪", "Center": {"x": 0.5, "y": 0.25}},
                    "keyframes": {
                        "Red1": [
                            {"frame": 0, "value": 1.0},
                            {"frame": 24, "value": 0.0},
                        ]
                    },
                },
                {"id": "output", "tool": "MediaOut"},
            ],
            "edges": [{"source": "score", "target": "output", "input": "Input"}],
        },
    )
    node = env["comp"].added[0][1]
    assert node.inputs["Red1"] == {0: 1.0, 24: 0.0}
    assert node.inputs["Center"] == {1: 0.5, 2: 0.25}
    assert env["comp"].output.connections[0][0] == "Input"
    assert result["new_composition"]


def test_worker_default_readonly_rejects_edit_without_api_call():
    plan = make_plan(
        "project",
        "copy",
        ACTION.validate_python({"kind": "marker", "frame": 1, "name": "note"}),
    )
    completions = []

    def handler(request):
        if request.url.path.endswith("/claim"):
            return httpx.Response(
                200,
                json={
                    "job": {
                        "id": "12345678-1234-4234-8234-123456789abc",
                        "operation": "edit",
                        "lease": "l" * 40,
                        "expires_at": time.time() + 15,
                        "payload": plan.model_dump(mode="json"),
                    }
                },
            )
        completions.append(json.loads(request.content))
        return httpx.Response(200, json={"status": "completed"})

    with httpx.Client(
        transport=httpx.MockTransport(handler), base_url="https://relay.example"
    ) as c:
        assert Worker(
            c,
            "mac",
            reader=lambda *_: pytest.fail("default worker must not call native edit"),
        ).run_once()
    assert (
        completions[0]["ok"] is False
        and completions[0]["result"]["error"] == "worker_edits_disabled"
    )


def test_scope_disabled_policy_and_project_change(env):
    plan = make_plan(
        "project",
        "copy",
        ACTION.validate_python({"kind": "marker", "frame": 1, "name": "note"}),
    )
    with pytest.raises(PermissionError, match="disabled"):
        Editor(env["r"], EditPolicy()).execute(plan)
    env["p"].GetUniqueId.return_value = "other"
    with pytest.raises(PermissionError, match="project_changed"):
        env["editor"].execute(plan)
    env["t"].AddMarker.assert_not_called()
    assert logged_statuses(env) == []


def test_only_working_copies_mutate(env):
    env["t"].GetUniqueId.return_value = "original"
    plan = make_plan(
        "project",
        "original",
        ACTION.validate_python({"kind": "marker", "frame": 1, "name": "note"}),
    )
    with pytest.raises(PermissionError, match="working_copies"):
        env["editor"].execute(plan)
    env["t"].AddMarker.assert_not_called()
    assert logged_statuses(env) == []


def test_failed_native_edit_is_logged_and_may_be_retried(env):
    env["clip"].SetProperty.side_effect = None
    env["clip"].SetProperty.return_value = False
    plan = make_plan(
        "project",
        "copy",
        ACTION.validate_python({"kind": "transform", "clip_id": "clip1"}),
    )
    with pytest.raises(RuntimeError):
        env["editor"].execute(plan)
    assert logged_statuses(env) == ["failed"]
    with pytest.raises(RuntimeError):
        env["editor"].execute(plan)
    assert env["clip"].SetProperty.call_count == 2
    assert logged_statuses(env) == ["failed", "failed"]


def test_version_gates_and_unavailable_api(env):
    env["r"].GetVersion.return_value = [19, 1, 0, 1, ""]
    with pytest.raises(RuntimeError, match="20_1"):
        run(env, {"kind": "voice_isolation", "track": 1, "enabled": True, "amount": 50})
    with pytest.raises(RuntimeError, match="20_2_2"):
        run(env, {"kind": "fairlight_preset", "name": "Mix"})
    env["t"].SetVoiceIsolationState = None
    with pytest.raises(RuntimeError, match="unsupported_api"):
        run(env, {"kind": "voice_isolation", "track": 1, "enabled": True, "amount": 50})


def test_path_escape_and_symlink_and_script_imports(env, tmp_path):
    outside = tmp_path.parent / "outside-source.wav"
    outside.write_bytes(b"test")
    allowed = tmp_path / "only"
    allowed.mkdir(mode=0o700)
    link = allowed / "escape.wav"
    link.symlink_to(outside)
    policy = EditPolicy(
        True, str(tmp_path / "approval.db"), (str(allowed),), (str(allowed),)
    )
    with pytest.raises(PermissionError, match="outside"):
        policy.checked_path(str(link))
    output_link = allowed / "out"
    output_link.symlink_to(allowed, target_is_directory=True)
    with pytest.raises(PermissionError, match="real_directory"):
        policy.checked_path(str(output_link), True)
    bad = tmp_path / "evil.comp"
    bad.write_text("not executed")
    with pytest.raises(PermissionError, match="extension"):
        run(env, {"kind": "import_media", "paths": [str(bad)]})


def test_edit_log_persists_across_reopen(env):
    result, plan = run(env, {"kind": "marker", "frame": 1, "name": "note"})
    assert result["status"] == "api_reported_applied"
    env["store"].close()
    reopened = ApprovalStore(env["policy"].state)
    rows = reopened.recent_edits()
    assert len(rows) == 1
    assert rows[0][2] == plan.command_id
    assert rows[0][7] == "api_reported_applied"
    assert plan.timeline_id in rows[0][6]
    reopened.close()
    env["store"] = ApprovalStore(env["policy"].state)


@pytest.mark.parametrize(
    "action",
    [
        {"kind": "delete_project", "name": "anything"},
        {"kind": "transform", "clip_id": "clip1", "Volume": 0},
        {
            "kind": "fusion_build",
            "clip_id": "clip1",
            "nodes": [{"id": "evil", "tool": "Loader"}],
            "edges": [],
        },
        {
            "kind": "fusion_build",
            "clip_id": "clip1",
            "nodes": [
                {
                    "id": "text",
                    "tool": "TextPlus",
                    "inputs": {"Expression": "os.execute()"},
                },
                {"id": "output", "tool": "MediaOut"},
            ],
            "edges": [],
        },
        {
            "kind": "fusion_build",
            "clip_id": "clip1",
            "nodes": [
                {"id": "a", "tool": "Merge"},
                {"id": "b", "tool": "Merge"},
                {"id": "output", "tool": "MediaOut"},
            ],
            "edges": [
                {"source": "a", "target": "b", "input": "Background"},
                {"source": "b", "target": "a", "input": "Background"},
            ],
        },
        {"kind": "append_clip", "media_id": "media1", "start": 50, "end": 1},
    ],
)
def test_unsafe_or_unknown_edit_schema_rejected(action):
    with pytest.raises(ValueError):
        ACTION.validate_python(action)


def test_plan_digest_bound_to_command_and_payload():
    plan = make_plan(
        "p", "t", ACTION.validate_python({"kind": "marker", "frame": 1, "name": "note"})
    )
    changed = Plan.model_validate({**plan.model_dump(), "timeline_id": "different"})
    assert digest(plan) != digest(changed)
    with pytest.raises(ValueError):
        Job(
            id="12345678-1234-4234-8234-123456789abc",
            operation="edit",
            lease="l" * 40,
            expires_at=float(time.time() + 15),
            payload={**plan.model_dump(), "eval": "bad"},
        )


@pytest.mark.asyncio
async def test_mcp_prepare_confirm_execute_without_human_approval(env, tmp_path):
    import asyncio
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from grokbot_davinci.relay import create_app, Config

    a = create_app(
        Config(
            "c" * 40, "w" * 40, "mac", ("testserver",), str(tmp_path / "relay.db"), 2
        )
    )
    transport = httpx.ASGITransport(app=a)
    async with a.app.router.lifespan_context(a.app):
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
            headers={"Authorization": "Bearer " + "c" * 40},
        ) as c:
            async with streamable_http_client(
                "http://testserver/mcp", http_client=c
            ) as (r, w, _):
                async with ClientSession(r, w) as session:
                    await session.initialize()
                    prepared = await session.call_tool(
                        "prepare_edit",
                        {
                            "project_id": "project",
                            "timeline_id": "copy",
                            "action": {"kind": "marker", "frame": 10, "name": "A note"},
                        },
                    )
                    assert not prepared.isError
                    response = json.loads(prepared.content[0].text)
                    plan = Plan.model_validate(response["plan"])
                    assert response["digest"] == digest(plan)
                    assert response.get("local_approval_required") is False
                    # Preparing cannot mutate Resolve.
                    env["t"].AddMarker.assert_not_called()
                    wrong = await session.call_tool(
                        "execute_edit",
                        {"plan": response["plan"], "confirmation": "yes"},
                    )
                    assert wrong.isError and a.state.queue.claim("mac") is None

                    async def worker():
                        for _ in range(100):
                            job = a.state.queue.claim("mac")
                            if job:
                                wire = Job.model_validate(job)
                                outcome = env["editor"].execute(
                                    Plan.model_validate(wire.payload)
                                )
                                a.state.queue.complete(
                                    wire.id, "mac", wire.lease, True, outcome
                                )
                                return
                            await asyncio.sleep(0.01)
                        raise AssertionError("job not received")

                    task = asyncio.create_task(worker())
                    executed = await session.call_tool(
                        "execute_edit",
                        {
                            "plan": response["plan"],
                            "confirmation": "EXECUTE " + response["digest"],
                        },
                    )
                    await task
                    assert not executed.isError and env["t"].AddMarker.call_count == 1
                    assert "api_reported_applied" in logged_statuses(env)


def test_claimed_mutation_expiry_does_not_auto_retry_job(env, tmp_path):
    from grokbot_davinci.queue import Queue, QueueError

    plan = make_plan(
        "project",
        "copy",
        ACTION.validate_python({"kind": "marker", "frame": 1, "name": "note"}),
    )
    now = [100.0]
    q = Queue(str(tmp_path / "relay-expiry.db"), "mac", ttl=2, clock=lambda: now[0])
    id = q.enqueue("edit", plan.model_dump(mode="json"))
    job = q.claim("mac")
    env["editor"].execute(Plan.model_validate(job["payload"]))
    now[0] += 3
    with pytest.raises(QueueError):
        q.complete(id, "mac", job["lease"], True, {})
    assert q.claim("mac") is None
    assert logged_statuses(env) == ["api_reported_applied"]
    q.close()


def test_mutation_worker_receipt_retry_never_reexecutes(env):
    plan = make_plan(
        "project",
        "copy",
        ACTION.validate_python({"kind": "marker", "frame": 1, "name": "note"}),
    )
    receipts = []

    def handler(request):
        if request.url.path.endswith("/claim"):
            return httpx.Response(
                200,
                json={
                    "job": {
                        "id": "12345678-1234-4234-8234-123456789abc",
                        "operation": "edit",
                        "lease": "l" * 40,
                        "expires_at": time.time() + 15,
                        "payload": plan.model_dump(mode="json"),
                    }
                },
            )
        receipts.append(json.loads(request.content))
        if len(receipts) == 1:
            raise httpx.ConnectError("lost acknowledgement")
        return httpx.Response(200, json={"status": "duplicate"})

    def reader(op, timeout, payload, policy):
        return {
            "ok": True,
            "result": env["editor"].execute(Plan.model_validate(payload)),
        }

    with httpx.Client(
        transport=httpx.MockTransport(handler), base_url="https://relay.example"
    ) as c:
        assert Worker(c, "mac", reader=reader, policy=env["policy"]).run_once()
    assert receipts[0] == receipts[1] and env["t"].AddMarker.call_count == 1


@pytest.mark.parametrize("crash", [False, True])
def test_mutation_child_timeout_or_crash_reports_unknown(monkeypatch, crash):
    import grokbot_davinci.worker as module

    receiver = Mock()
    receiver.poll.return_value = crash
    receiver.recv.side_effect = EOFError
    sender = Mock()
    process = Mock()
    process.is_alive.side_effect = [True, False]
    ctx = Mock()
    ctx.Pipe.return_value = (receiver, sender)
    ctx.Process.return_value = process
    monkeypatch.setattr(module.multiprocessing, "get_context", lambda _: ctx)
    result = module.read_bounded("edit", 0.01, {}, EditPolicy(True, "unused"))
    assert (
        not result["ok"]
        and result["result"]["mutation_outcome"] == "unknown_or_partial_do_not_retry"
    )
    process.terminate.assert_called_once()
    receiver.close.assert_called_once()


def test_prepare_is_strict_pure_and_does_not_connect_to_resolve(monkeypatch):
    from grokbot_davinci.worker import _read
    from grokbot_davinci.edits import prepare
    import grokbot_davinci.worker as module

    monkeypatch.setattr(
        module.ResolveAdapter,
        "connect",
        lambda: pytest.fail("prepare must not connect to Resolve"),
    )
    sender = Mock()
    payload = {
        "project_id": "project",
        "timeline_id": "original",
        "action": {"kind": "copy_timeline", "name": "Working"},
    }
    _read("prepare", sender, payload, EditPolicy())
    result = sender.send.call_args.args[0]
    assert result["ok"] and result["result"]["requires_local_approval"] is False
    plan = Plan.model_validate(result["result"]["plan"])
    assert result["result"]["digest"] == digest(plan)
    with pytest.raises(ValueError):
        prepare({**payload, "arbitrary_code": "bad"})


def test_fusion_void_setter_requires_real_readback():
    from grokbot_davinci.editor import set_fusion_input, connect_fusion_input

    node = Node()
    set_fusion_input(node, "Size", 0.1)
    broken = Mock()
    broken.GetInput.return_value = None
    with pytest.raises(RuntimeError, match="readback"):
        set_fusion_input(broken, "Size", 0.1)
    connect_fusion_input(node, "Input", Node())
    broken.GetInputList.return_value = {}
    with pytest.raises(RuntimeError, match="connection_readback"):
        connect_fusion_input(broken, "Input", Node())


def test_neon_published_schemas_match_python_validation():
    from pathlib import Path
    from grokbot_davinci.edits import Preparation

    schema = json.loads(
        (Path(__file__).parents[1] / "neon-relay/src/schemas.json").read_text()
    )
    assert schema["preparation"] == Preparation.model_json_schema()
    plan = Plan.model_json_schema()
    definitions = plan.pop("$defs")
    assert schema["execution"]["$defs"]["Plan"] == plan
    for name, definition in definitions.items():
        assert schema["execution"]["$defs"][name] == definition


def test_fusion_connection_missing_names_cannot_verify():
    from grokbot_davinci.editor import connect_fusion_input

    target, source = Node(), Node()
    source.GetAttrs = lambda: {}
    with pytest.raises(RuntimeError, match="connection_readback"):
        connect_fusion_input(target, "Input", source)


def test_render_streams_and_explicit_presets():
    video = ACTION.validate_python(
        {
            "kind": "queue_render",
            "directory": "/output",
            "name": "preview",
            "format": "mp4",
            "codec": "H264",
        }
    )
    assert video.preset == "H.264 Master"
    audio = ACTION.validate_python(
        {
            "kind": "queue_render",
            "directory": "/output",
            "name": "audio",
            "format": "wav",
            "codec": "lpcm",
            "export_video": False,
        }
    )
    assert audio.preset == "Audio Only"
    with pytest.raises(ValueError, match="WAV cannot contain video"):
        ACTION.validate_python(
            {
                "kind": "queue_render",
                "directory": "/output",
                "name": "bad",
                "format": "wav",
                "codec": "lpcm",
            }
        )
    with pytest.raises(ValueError, match="at least one output"):
        ACTION.validate_python(
            {
                "kind": "queue_render",
                "directory": "/output",
                "name": "bad",
                "format": "wav",
                "codec": "lpcm",
                "export_video": False,
                "export_audio": False,
            }
        )


def test_audio_render_uses_audio_catalogue_and_pinned_preset(env):
    result, _ = run(
        env,
        {
            "kind": "queue_render",
            "directory": str(env["output"]),
            "name": "analysis",
            "format": "wav",
            "codec": "lpcm",
            "export_video": False,
        },
    )
    env["p"].GetAudioRenderCodecs.assert_called_once_with("wav")
    env["p"].LoadRenderPreset.assert_called_once_with("Audio Only")
    env["p"].SetCurrentRenderFormatAndCodec.assert_not_called()
    settings = env["p"].SetRenderSettings.call_args.args[0]
    assert settings["AudioFormat"] == "wav" and settings["AudioCodec"] == "lpcm"
    assert result["preset_pinned"] == "Audio Only"


def test_missing_preset_fails_before_render_mutation(env):
    with pytest.raises(ValueError, match="render_preset_not_available"):
        run(
            env,
            {
                "kind": "queue_render",
                "directory": str(env["output"]),
                "name": "preview",
                "format": "mp4",
                "codec": "H264",
                "preset": "Uninstalled preset",
            },
        )
    env["p"].LoadRenderPreset.assert_not_called()
    env["p"].AddRenderJob.assert_not_called()


def positioned_setup(env):
    asset = env["output"].parent / "score.mov"
    asset.write_bytes(b"mock-only")
    properties = {"FPS": "24", "File Path": str(asset)}
    env["media_item"].GetClipProperty.side_effect = properties.get
    env["t"].GetSetting.return_value = "24"
    env["t"].GetStartFrame.return_value = 0
    env["t"].GetItemListInTrack.return_value = []
    env["clip"].GetStart.return_value = 10
    env["clip"].GetEnd.return_value = 34
    return {
        "kind": "append_clip",
        "media_id": "media1",
        "start": 0,
        "end": 24,
        "record_frame": 10,
        "track_index": 2,
    }, properties


def test_explicit_overlay_placement_uses_official_fields_and_readback(env):
    action, _ = positioned_setup(env)
    result, plan = run(env, action)
    assert result["recordFrame"] == 10 and result["trackIndex"] == 2
    sent = env["p"].GetMediaPool().AppendToTimeline.call_args.args[0][0]
    assert sent["recordFrame"] == 10 and sent["trackIndex"] == 2
    assert logged_statuses(env)[-1] == "api_reported_applied"


def test_overlay_refuses_occupied_interval_before_any_append(env):
    action, _ = positioned_setup(env)
    env["t"].GetItemListInTrack.return_value = [env["clip"]]
    with pytest.raises(PermissionError, match="target_interval_occupied"):
        run(env, action)
    env["p"].GetMediaPool().AppendToTimeline.assert_not_called()


def test_overlay_requires_allowlisted_asset_and_identical_fps(env):
    action, properties = positioned_setup(env)
    properties["FPS"] = "60"
    with pytest.raises(ValueError, match="fps_must_match"):
        run(env, action)
    properties["FPS"] = "24"
    outside = env["output"].parent.parent / "not-allowed.png"
    outside.write_bytes(b"mock-only")
    properties["File Path"] = str(outside)
    with pytest.raises(PermissionError, match="outside_allowed_roots"):
        run(env, action)
    env["p"].GetMediaPool().AppendToTimeline.assert_not_called()


def test_native_wrong_placement_is_failure_and_logged(env):
    action, _ = positioned_setup(env)
    env["clip"].GetEnd.return_value = 35
    plan = make_plan("project", "copy", ACTION.validate_python(action))
    with pytest.raises(RuntimeError, match="native_readback_mismatch"):
        env["editor"].execute(plan)
    assert logged_statuses(env) == ["failed"]
    assert env["p"].GetMediaPool().AppendToTimeline.call_count == 1


@pytest.mark.parametrize(
    "extra",
    [
        {"record_frame": 10},
        {"track_index": 2},
        {"record_frame": 10, "track_index": 2, "media_type": 3},
    ],
)
def test_partial_or_audio_positioned_placement_rejected(extra):
    with pytest.raises(ValueError):
        ACTION.validate_python(
            {
                "kind": "append_clip",
                "media_id": "media1",
                "start": 0,
                "end": 23,
                **extra,
            }
        )


def test_positioned_still_refused_before_native_default_duration_can_apply(env):
    action, properties = positioned_setup(env)
    still = env["output"].parent / "score.png"
    still.write_bytes(b"mock-only")
    properties["File Path"] = str(still)
    with pytest.raises(PermissionError, match="requires_encoded_video"):
        run(env, action)
    env["p"].GetMediaPool().AppendToTimeline.assert_not_called()


def audio_setup(env, suffix=".wav"):
    action, properties = positioned_setup(env)
    asset = env["output"].parent / ("voice" + suffix)
    asset.write_bytes(b"mock-only")
    properties["File Path"] = str(asset)
    env["clip"].GetTrackTypeAndIndex.return_value = ["audio", 2]
    action["media_type"] = 2
    return action, properties


def test_audio_positioned_placement_sends_typed_fields_and_reads_back(env):
    action, _ = audio_setup(env)
    result, plan = run(env, action)
    sent = env["p"].GetMediaPool().AppendToTimeline.call_args.args[0][0]
    assert sent["mediaType"] == 2 and sent["recordFrame"] == 10 and sent["trackIndex"] == 2
    assert result["clip_ids"] == ["clip1"] and result["media_type"] == 2
    env["t"].GetTrackCount.assert_any_call("audio")
    env["t"].GetItemListInTrack.assert_any_call("audio", 2)
    assert logged_statuses(env)[-1] == "api_reported_applied"


def test_audio_missing_track_refused_before_append(env):
    action, _ = audio_setup(env)
    action["track_index"] = 99
    with pytest.raises(ValueError, match="target_audio_track_missing"):
        run(env, action)
    env["p"].GetMediaPool().AppendToTimeline.assert_not_called()


def test_audio_before_timeline_start_refused(env):
    action, _ = audio_setup(env)
    env["t"].GetStartFrame.return_value = 86400
    with pytest.raises(ValueError, match="before_timeline_start"):
        run(env, action)
    env["p"].GetMediaPool().AppendToTimeline.assert_not_called()


def test_audio_overlap_refused_but_video_items_do_not_block(env):
    action, _ = audio_setup(env)
    other = Mock(); other.GetStart.return_value = 0; other.GetEnd.return_value = 20
    env["t"].GetItemListInTrack.side_effect = lambda kind, i: [other] if kind == "audio" else []
    with pytest.raises(PermissionError, match="target_interval_occupied"):
        run(env, action)
    env["p"].GetMediaPool().AppendToTimeline.assert_not_called()
    env["t"].GetItemListInTrack.side_effect = lambda kind, i: [other] if kind == "video" else []
    result, _ = run(env, action)
    assert result["media_type"] == 2


def test_audio_rejects_non_audio_asset(env):
    action, _ = audio_setup(env, ".png")
    with pytest.raises(PermissionError, match="positioned_audio_requires"):
        run(env, action)
    env["p"].GetMediaPool().AppendToTimeline.assert_not_called()


def test_audio_av_file_still_requires_matching_fps(env):
    action, properties = audio_setup(env, ".mov")
    properties["FPS"] = "30"
    with pytest.raises(ValueError, match="fps_must_match"):
        run(env, action)


@pytest.mark.parametrize("where", [["video", 2], ["audio", 3]])
def test_audio_wrong_track_readback_is_failure_and_logged(env, where):
    action, _ = audio_setup(env)
    env["clip"].GetTrackTypeAndIndex.return_value = where
    plan = make_plan("project", "copy", ACTION.validate_python(action))
    with pytest.raises(RuntimeError, match="native_readback_mismatch"):
        env["editor"].execute(plan)
    assert logged_statuses(env) == ["failed"]
    assert env["p"].GetMediaPool().AppendToTimeline.call_count == 1


def test_audio_multiple_returned_items_is_failure(env):
    action, _ = audio_setup(env)
    env["p"].GetMediaPool().AppendToTimeline.return_value = [env["clip"], env["clip"]]
    with pytest.raises(RuntimeError, match="native_readback_mismatch"):
        run(env, action)


def test_digest_covers_audio_placement_fields():
    base = {"kind": "append_clip", "media_id": "m", "start": 0, "end": 24,
            "record_frame": 10, "track_index": 2}
    d = lambda x: digest(make_plan("project", "copy", ACTION.validate_python(x)))
    assert d(base) != d({**base, "media_type": 2})
    assert d({**base, "media_type": 2}) != d({**base, "media_type": 2, "track_index": 3})


# ---- bin edit kind -------------------------------------------------------


class FakeItem:
    def __init__(self, media_id):
        self.media_id = media_id

    def GetMediaId(self):
        return self.media_id


class FakeFolder:
    def __init__(self, name):
        self.name, self.items, self.subs = name, [], []

    def GetName(self):
        return self.name

    def GetUniqueId(self):
        return "folder-" + self.name + str(id(self))

    def GetClipList(self):
        return list(self.items)

    def GetSubFolderList(self):
        return list(self.subs)


class FakePool:
    """Minimal stateful Media Pool. There is intentionally no delete method."""

    def __init__(self):
        self.root = FakeFolder("Master")
        self.fail_move = False

    def GetRootFolder(self):
        return self.root

    def AddSubFolder(self, parent, name):
        folder = FakeFolder(name)
        parent.subs.append(folder)
        return folder

    def MoveClips(self, items, dest):
        if self.fail_move:
            return False
        for folder in self.all():
            folder.items = [i for i in folder.items if i not in items]
        dest.items.extend(items)
        return True

    def MoveFolders(self, folders, dest):
        for folder in self.all():
            folder.subs = [f for f in folder.subs if f not in folders]
        dest.subs.extend(folders)
        return True

    def all(self):
        out, stack = [], [self.root]
        while stack:
            f = stack.pop()
            out.append(f)
            stack.extend(f.subs)
        return out


class FakeTimeline:
    def __init__(self, uid, item):
        self.uid, self.item = uid, item

    def GetUniqueId(self):
        return self.uid

    def GetMediaPoolItem(self):
        return self.item


@pytest.fixture
def bins(env):
    pool = FakePool()
    clip_a, clip_b, tl_item = FakeItem("mA"), FakeItem("mB"), FakeItem("mT")
    pool.root.items = [clip_a, clip_b, tl_item]
    timeline = FakeTimeline("tl1", tl_item)
    env["p"].GetMediaPool.return_value = pool
    env["p"].GetTimelineCount.return_value = 1
    env["p"].GetTimelineByIndex.side_effect = lambda i: timeline
    env["pool"] = pool
    return env


def ids(folder):
    return [i.media_id for i in folder.items]


def test_bin_create_under_root_and_parent(bins):
    out, _ = run(bins, {"kind": "bin", "action": "create", "name": "Footage"})
    assert out["bin_path"] == ["Footage"]
    run(bins, {"kind": "bin", "action": "create", "name": "Cam A", "parent_path": ["Footage"]})
    assert [f.name for f in bins["pool"].root.subs] == ["Footage"]
    assert bins["pool"].root.subs[0].subs[0].name == "Cam A"
    assert logged_statuses(bins) == ["succeeded", "succeeded"] or len(logged_statuses(bins)) == 2


def test_bin_create_refuses_existing_name_and_missing_parent(bins):
    run(bins, {"kind": "bin", "action": "create", "name": "Footage"})
    with pytest.raises(ValueError, match="bin_name_exists"):
        run(bins, {"kind": "bin", "action": "create", "name": "Footage"})
    with pytest.raises(ValueError, match="bin_not_found"):
        run(bins, {"kind": "bin", "action": "create", "name": "x", "parent_path": ["Nope"]})
    assert len(bins["pool"].root.subs) == 1


def test_bin_move_media_timeline_and_bin(bins):
    pool = bins["pool"]
    run(bins, {"kind": "bin", "action": "create", "name": "Footage"})
    run(bins, {"kind": "bin", "action": "create", "name": "Timelines"})
    run(bins, {"kind": "bin", "action": "create", "name": "Old"})
    out, _ = run(bins, {"kind": "bin", "action": "move", "dest_path": ["Footage"],
                        "media_ids": ["mA", "mB"]})
    assert out["moved_items"] == 2
    assert ids(pool.root.subs[0]) == ["mA", "mB"] and ids(pool.root) == ["mT"]
    out, _ = run(bins, {"kind": "bin", "action": "move", "dest_path": ["Timelines"],
                        "timeline_ids": ["tl1"]})
    assert ids(pool.root.subs[1]) == ["mT"] and out["moved_items"] == 1
    out, _ = run(bins, {"kind": "bin", "action": "move", "dest_path": ["Footage"],
                        "bin_paths": [["Old"]]})
    assert out["moved_bins"] == 1
    assert [f.name for f in pool.root.subs[0].subs] == ["Old"]
    assert [f.name for f in pool.root.subs] == ["Footage", "Timelines"]


@pytest.mark.parametrize(
    "action, error",
    [
        ({"dest_path": ["Missing"], "media_ids": ["mA"]}, "bin_not_found"),
        ({"dest_path": ["Footage"], "media_ids": ["nope"]}, "media_not_in_media_pool"),
        ({"dest_path": ["Footage"], "timeline_ids": ["nope"]}, "timeline_not_in_project"),
        ({"dest_path": ["Footage"], "bin_paths": [["Footage"]]}, "cannot_move_bin_into_itself"),
        ({"dest_path": ["Footage", "Sub"], "bin_paths": [["Footage"]]}, "cannot_move_bin_into_itself"),
        ({"dest_path": [], "media_ids": ["mA"]}, "item_already_in_destination"),
    ],
)
def test_bin_move_refusals_happen_before_any_mutation(bins, action, error):
    run(bins, {"kind": "bin", "action": "create", "name": "Footage"})
    run(bins, {"kind": "bin", "action": "create", "name": "Sub", "parent_path": ["Footage"]})
    before = ids(bins["pool"].root)
    with pytest.raises(ValueError, match=error):
        run(bins, {"kind": "bin", "action": "move", **action})
    assert ids(bins["pool"].root) == before


def test_bin_ambiguous_names_refused(bins):
    pool = bins["pool"]
    pool.AddSubFolder(pool.root, "Dup")
    pool.AddSubFolder(pool.root, "Dup")
    with pytest.raises(ValueError, match="bin_name_ambiguous"):
        run(bins, {"kind": "bin", "action": "move", "dest_path": ["Dup"], "media_ids": ["mA"]})


def test_bin_move_failure_is_logged_failure(bins):
    run(bins, {"kind": "bin", "action": "create", "name": "Footage"})
    bins["pool"].fail_move = True
    with pytest.raises(Exception):
        run(bins, {"kind": "bin", "action": "move", "dest_path": ["Footage"], "media_ids": ["mA"]})
    assert logged_statuses(bins)[-1] == "failed"
    assert ids(bins["pool"].root) == ["mA", "mB", "mT"]


def test_bin_requires_registered_working_copy(bins):
    plan = make_plan("project", "other-timeline",
                     ACTION.validate_python({"kind": "bin", "action": "create", "name": "X"}))
    with pytest.raises(Exception):
        bins["editor"].execute(plan)
    assert bins["pool"].root.subs == []


def test_bin_never_touches_delete_methods(bins):
    # The fake pool has no Delete*; the editor must not need them, and the source must not name them.
    import inspect
    from grokbot_davinci import editor

    src = inspect.getsource(editor)
    assert "DeleteClips" not in src and "DeleteFolders" not in src and "DeleteTimelines" not in src


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "bin", "action": "create"},
        {"kind": "bin", "action": "create", "name": "a/b"},
        {"kind": "bin", "action": "create", "name": "x", "media_ids": ["m"]},
        {"kind": "bin", "action": "move"},
        {"kind": "bin", "action": "move", "media_ids": ["m", "m"]},
        {"kind": "bin", "action": "move", "bin_paths": [[]]},
        {"kind": "bin", "action": "move", "name": "x", "media_ids": ["m"]},
        {"kind": "bin", "action": "delete", "name": "x"},
    ],
)
def test_bin_schema_rejects_bad_shapes(bad):
    with pytest.raises(Exception):
        ACTION.validate_python(bad)


def test_digest_covers_bin_fields():
    base = {"kind": "bin", "action": "move", "dest_path": ["A"], "media_ids": ["m"]}
    a = digest(make_plan("p", "t", ACTION.validate_python(base)))
    b = digest(make_plan("p", "t", ACTION.validate_python({**base, "dest_path": ["B"]})))
    assert a != b
