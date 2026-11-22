"""0.9.0/0.9.1 clip-level edit kinds and read domains, against stateful fakes (no live Resolve)."""

import base64
import json
from unittest.mock import Mock

import pytest

from grokbot_davinci.adapter import ResolveAdapter
from grokbot_davinci.approval import ApprovalStore
from grokbot_davinci.edits import ACTION, digest, make_plan
from grokbot_davinci.editor import Editor, EditPolicy


class FakeEffect:
    def __init__(self, category, ident):
        self.info = {"category": category, "id": ident, "name": ident}
        self.enabled = True

    def GetInfo(self):
        return self.info

    def GetIsEnabled(self):
        return self.enabled

    def SetIsEnabled(self, value):
        self.enabled = value
        return True


class FakeGraph:
    def __init__(self, clip):
        self.clip = clip

    def GetNumNodes(self):
        return self.clip.nodes

    def GetNodeLabel(self, i):
        return f"n{i}"

    def GetNodeEnabled(self, i):
        return True

    def GetToolsInNode(self, i):
        return ["Color Wheels"]

    def GetLUT(self, i):
        return ""

    def ApplyGradeFromDRX(self, path, mode):
        self.clip.drx = (path, mode)
        self.clip.nodes = 3
        return True


class FakeClip:
    def __init__(self, uid, start, end, track=("video", 1), kind="video", left=0, right=0):
        self.id, self.start, self.end, self.track = uid, start, end, track
        self.kind, self.left, self.right = kind, left, right
        self.props = {"AudioVolume": 0.0, "Opacity": 100.0, "ResizeFilter": 0}
        self.fades = {"FadeIn": 0, "FadeOut": 0}
        self.speed = {"Percentage": 100.0, "PitchCorrection": True}
        self.enabled, self.color, self.name, self.flags = True, "", uid, []
        self.effects = {"fusion": [], "ofx": [], "audio": []}
        self.nodes, self.versions, self.transition_made = 1, [], None
        self.comps, self.active_comp, self.fail_tool = {}, None, None
        self.delete_comp_ok = True
        self.copied_to = None
        self.reject = set()

    # identity / geometry
    def GetUniqueId(self):
        return self.id

    def GetName(self):
        return self.name

    def SetName(self, name):
        self.name = name
        return True

    def GetStart(self, *_):
        return self.start

    def GetEnd(self, *_):
        return self.end

    def GetDuration(self, *_):
        return self.end - self.start

    def GetLeftOffset(self, *_):
        return self.left

    def GetRightOffset(self, *_):
        return self.right

    def SetLeftOffset(self, offset, sub=False, linked=True):
        delta = offset - self.left
        self.left, self.end = offset, self.end - delta
        return "SetLeftOffset" not in self.reject or False

    def SetRightOffset(self, offset, sub=False, linked=True):
        delta = offset - self.right
        self.right, self.end = offset, self.end - delta
        return True

    def GetTrackTypeAndIndex(self):
        return list(self.track)

    def GetType(self):
        return self.kind

    # props
    def GetProperties(self):
        return dict(self.props)

    def SetProperties(self, props):
        if "SetProperties" in self.reject:
            return False
        self.props.update(props)
        return True

    def GetFades(self):
        return dict(self.fades)

    def SetFades(self, fades):
        self.fades = dict(fades)
        return True

    def GetSpeed(self):
        return dict(self.speed)

    def SetSpeed(self, speed):
        self.speed.update(speed)
        return True

    # clip state
    def SetClipEnabled(self, value):
        self.enabled = value
        return True

    def GetClipEnabled(self):
        return self.enabled

    def SetClipColor(self, color):
        self.color = color
        return True

    def ClearClipColor(self):
        self.color = ""
        return True

    def GetClipColor(self):
        return self.color

    def AddFlag(self, color):
        self.flags.append(color)
        return True

    def GetFlagList(self):
        return list(self.flags)

    # effects / transitions
    def AddEffect(self, category, ident):
        effect = FakeEffect(category, ident)
        self.effects[category].append(effect)
        return effect

    def GetEffects(self, category):
        return list(self.effects[category])

    def DeleteEffects(self, effects):
        for cat in self.effects:
            self.effects[cat] = [e for e in self.effects[cat] if e not in effects]
        return True

    def AddTransition(self, options):
        if self.left <= 0 and options["position"] == "start":
            return None
        tr = FakeClip(self.id + "-tr", 0, options.get("duration", 12), kind="transition")
        tr.props = {
            "TransitionType": options["type"],
            "TransitionCategory": options["category"],
            "TransitionDuration": options.get("duration", 12),
            "TransitionAlignment": options["alignment"],
        }
        self.transition_made = tr
        return tr

    # grade
    def GetNodeGraph(self, *_):
        return FakeGraph(self)

    def AddVersion(self, name, kind):
        self.versions.append(name)
        return True

    def LoadVersionByName(self, name, kind):
        return name in self.versions

    def CopyGrades(self, targets):
        self.copied_to = [t.id for t in targets]
        return True

    def GetCDL(self, i):
        return {"NodeIndex": i, "Slope": "1 1 1", "Offset": "0 0 0", "Power": "1 1 1", "Saturation": "1"}

    def GetCurrentVersion(self):
        return {"versionName": "Version 1", "versionType": 0}

    def GetVersionNameList(self, kind):
        return list(self.versions)

    @property
    def comp(self):
        """The most recently created comp (what the older sharpen tests inspect)."""
        return list(self.comps.values())[-1] if self.comps else None

    def AddFusionComp(self):
        name = f"Composition {len(self.comps) + 1}"
        while name in self.comps:
            name += "+"
        self.comps[name] = FakeComp(name, self.fail_tool)
        self.active_comp = name
        return self.comps[name]

    def GetFusionCompNameList(self):
        return list(self.comps)

    def GetFusionCompCount(self):
        return len(self.comps)

    def GetFusionCompByIndex(self, index):
        return list(self.comps.values())[index - 1]

    def LoadFusionCompByName(self, name):
        if name not in self.comps:
            return None
        self.active_comp = name
        return self.comps[name]

    def DeleteFusionCompByName(self, name):
        if not self.delete_comp_ok or name not in self.comps:
            return False
        del self.comps[name]
        if self.active_comp == name:
            self.active_comp = None
        return True

    def ExportFrame(self, offset, options):
        return fake_image(options)


def fake_image(options):
    size = options["maxDimension"] * 40
    return {"success": True, "data": "A" * size, "width": options["maxDimension"], "height": 10}


KNOWN_INPUTS = {
    "Sharpen": {"Amount", "Input", "EffectMask"},
    "UnsharpMask": {"XSize", "Gain", "Threshold", "Input", "EffectMask"},
    "RectangleMask": {"Center", "Width", "Height", "SoftEdge", "Invert"},
    "MediaIn": set(),
    "MediaOut": {"Input"},
}


class FakeNode:
    def __init__(self, tool, fail=None):
        self.tool, self.inputs, self.links, self.fail = tool, {}, {}, fail

    def SetInput(self, key, value):
        if self.fail == (self.tool, key):
            return  # value never sticks: readback mismatch
        self.inputs[key] = value

    def GetInput(self, key, time=None):
        return self.inputs.get(key)

    def ConnectInput(self, key, source):
        self.links[key] = source

    def GetAttrs(self):
        return {"TOOLS_Name": f"{self.tool}-{id(self)}"}

    def GetInputList(self):
        class Port:
            def __init__(self, key, source):
                self.key, self.source = key, source

            def GetAttrs(self):
                return {"INPS_ID": self.key}

            def GetConnectedOutput(self):
                return self if self.source is not None else None

            def GetTool(self):
                return self.source

        keys = KNOWN_INPUTS.get(self.tool, set()) | set(self.links)
        return {i: Port(k, self.links.get(k)) for i, k in enumerate(sorted(keys))}


class FakeComp:
    def __init__(self, name="Composition 1", fail=None):
        self.name, self.fail = name, fail
        self.tools = {"MediaIn": FakeNode("MediaIn"), "MediaOut": FakeNode("MediaOut")}
        self.added = []

    def GetAttrs(self):
        return {"COMPS_Name": self.name}

    def GetToolList(self, selected):
        return {i + 1: n for i, n in enumerate(self.added)}

    def FindToolByID(self, tool):
        return self.tools.get(tool)

    def AddTool(self, tool):
        node = FakeNode(tool, self.fail)
        self.added.append(node)
        return node


class FakeTimeline:
    def __init__(self, uid, clips):
        self.uid, self.clips = uid, clips

    def GetUniqueId(self):
        return self.uid

    def GetName(self):
        return "Working"

    def GetStartFrame(self):
        return 0

    def GetTrackCount(self, kind):
        return max([self._track(c)[1] for c in self.clips if self._track(c)[0] == kind] + [2])

    def _track(self, c):
        return c.track if isinstance(getattr(c, "track", None), tuple) else ("video", 1)

    def GetTrackName(self, kind, index):
        return f"{kind}{index}"

    def GetItemListInTrack(self, kind, index):
        return [c for c in self.clips if self._track(c) == (kind, index)]

    def DeleteClips(self, items, ripple=False):
        self.deleted = (list(items), ripple)
        self.clips = [c for c in self.clips if c not in items]
        return True

    def MoveItems(self, items, position, linked=True, sub=False):
        lead = min(items, key=lambda c: c.start)
        delta = position.get("startFrame", lead.start) - lead.start
        for c in items:
            c.start += delta
            c.end += delta
            if "trackIndex" in position:
                c.track = (c.track[0], position["trackIndex"])
        return True

    def GetNormalizeAudioModes(self):
        return ["Sample Peak Program", "ITU-R BS.1770-4"]

    def NormalizeAudioLevel(self, items, options):
        self.normalized = (list(items), options)
        for c in items:
            c.props["AudioVolume"] = -3.5
        return True

    def ExportFrame(self, offset, options):
        return fake_image(options)

    def ExportThumbnails(self, frames, options):
        return fake_image(options)

    def GetIsTrackEnabled(self, kind, index):
        return index != 2

    def GetIsTrackLocked(self, kind, index):
        return False


@pytest.fixture
def env(tmp_path):
    state = tmp_path / "approval.db"
    store = ApprovalStore(state)
    store.own_copy("project", "copy")
    v = FakeClip("v1", 100, 200, left=30, right=30)
    v2 = FakeClip("v2", 200, 300, left=0, right=10)
    a1 = FakeClip("a1", 100, 200, track=("audio", 1), kind="audio", left=20, right=20)
    timeline = FakeTimeline("copy", [v, v2, a1])
    p = Mock()
    p.GetUniqueId.return_value = "project"
    p.GetCurrentTimeline.return_value = timeline
    r = Mock()
    r.GetProjectManager.return_value.GetCurrentProject.return_value = p
    r.GetVersionString.return_value = "21.2.0.6"
    p.GetMediaPool.return_value.GetCurrentFolder.return_value.GetClipList.return_value = []
    r.NORMALIZE_AUDIO_SET_LEVEL_RELATIVE = 7
    r.NORMALIZE_AUDIO_SET_LEVEL_INDEPENDENT = 8
    r.GetEffectsList.side_effect = lambda media="video": (
        [{"category": "audio", "id": "reverb", "name": "Reverb"}]
        if media == "audio"
        else [
            {"category": "ofx", "id": "sharp-ofx", "name": "Sharpen"},
            {"category": "fusion", "id": "fx-glow", "name": "Glow"},
        ]
    )
    drx = tmp_path / "look.drx"
    drx.write_text("mock")
    policy = EditPolicy(True, str(state), (str(tmp_path),), (str(tmp_path),))
    yield dict(
        store=store, editor=Editor(r, policy), t=timeline, v=v, v2=v2, a=a1, r=r, p=p,
        drx=drx, adapter=ResolveAdapter(r),
    )
    store.close()


def run(env, action, timeline_id="copy"):
    plan = make_plan("project", timeline_id, ACTION.validate_python(action))
    return env["editor"].execute(plan), plan


def statuses(env):
    store = ApprovalStore(env["editor"].policy.state)
    try:
        return [row[0] for row in store.db.execute("SELECT status FROM edit_log ORDER BY id")]
    finally:
        store.close()


def test_clip_enable_color_name_flag(env):
    out, _ = run(env, {"kind": "clip", "clip_id": "v1", "enabled": False, "color": "Teal",
                       "name": "Shot", "flag": "Red"})
    v = env["v"]
    assert (v.enabled, v.color, v.name, v.flags) == (False, "Teal", "Shot", ["Red"])
    assert out["status"] == "api_reported_applied"
    run(env, {"kind": "clip", "clip_id": "v1", "color": "none"})
    assert env["v"].color == ""


def test_delete_clips_working_copy_only_and_verifies(env):
    out, _ = run(env, {"kind": "delete_clips", "clip_ids": ["v2"], "ripple": True})
    assert out["deleted"] == 1 and env["t"].deleted[1] is True
    assert [c.id for c in env["t"].clips] == ["v1", "a1"]


def test_every_new_kind_refused_on_an_original_timeline(env):
    cases = [
        {"kind": "delete_clips", "clip_ids": ["v1"]},
        {"kind": "trim", "clip_id": "v1", "head_frames": 2},
        {"kind": "move", "clip_ids": ["v1"], "start_frame": 5},
        {"kind": "fades", "clip_id": "a1", "fade_in": 3},
        {"kind": "sharpen", "clip_id": "v1"},
        {"kind": "grade", "action": "copy", "source_clip_id": "v1", "clip_ids": ["v2"]},
    ]
    before = [c.id for c in env["t"].clips]
    for case in cases:
        with pytest.raises(PermissionError):
            run(env, case, timeline_id="original")
    assert [c.id for c in env["t"].clips] == before


def test_delete_missing_clip_refused_before_mutation(env):
    with pytest.raises(ValueError, match="clip_not_in_scoped_timeline"):
        run(env, {"kind": "delete_clips", "clip_ids": ["v1", "ghost"]})
    assert len(env["t"].clips) == 3


def test_delete_readback_failure_is_logged(env):
    env["t"].DeleteClips = lambda items, ripple=False: True  # claims success, deletes nothing
    with pytest.raises(RuntimeError, match="delete_readback_mismatch"):
        run(env, {"kind": "delete_clips", "clip_ids": ["v1"]})
    assert statuses(env)[-1] == "failed"


def test_trim_head_and_tail_and_extend(env):
    out, _ = run(env, {"kind": "trim", "clip_id": "v1", "head_frames": 10, "tail_frames": 5})
    assert out["after"]["duration"] == 85 and out["before"]["duration"] == 100
    run(env, {"kind": "trim", "clip_id": "v1", "head_frames": -4})
    assert env["v"].GetDuration() == 89


def test_trim_refusals(env):
    for bad, error in [
        ({"head_frames": 100}, "trim_would_remove_whole_clip"),
        ({"head_frames": -31}, "head_extension_exceeds_available_handle"),
        ({"tail_frames": -31}, "tail_extension_exceeds_available_handle"),
        ({"head_frames": 60, "tail_frames": 40}, "trim_would_remove_whole_clip"),
    ]:
        with pytest.raises(ValueError, match=error):
            run(env, {"kind": "trim", "clip_id": "v1", **bad})
    assert env["v"].GetDuration() == 100


def test_trim_readback_mismatch_fails(env):
    env["v"].SetLeftOffset = lambda *a: True  # no change at all
    with pytest.raises(RuntimeError, match="trim_readback_mismatch"):
        run(env, {"kind": "trim", "clip_id": "v1", "head_frames": 5})


def test_move_group_keeps_relative_offsets_and_track(env):
    out, _ = run(env, {"kind": "move", "clip_ids": ["v1", "v2"], "start_frame": 500})
    assert (env["v"].start, env["v2"].start) == (500, 600)
    run(env, {"kind": "move", "clip_ids": ["v1"], "track_index": 2})
    assert env["v"].track == ("video", 2)


def test_move_refusals(env):
    with pytest.raises(ValueError, match="move_target_track_missing"):
        run(env, {"kind": "move", "clip_ids": ["v1"], "track_index": 9})
    with pytest.raises(ValueError, match="move_track_index_needs_one_track_type"):
        run(env, {"kind": "move", "clip_ids": ["v1", "a1"], "track_index": 2})
    with pytest.raises(Exception):
        ACTION.validate_python({"kind": "move", "clip_ids": ["v1"]})


def test_fades_keep_the_untouched_side(env):
    run(env, {"kind": "fades", "clip_id": "a1", "fade_in": 6})
    out, _ = run(env, {"kind": "fades", "clip_id": "a1", "fade_out": 9})
    assert env["a"].fades == {"FadeIn": 6, "FadeOut": 9}
    assert out["before"] == {"FadeIn": 6, "FadeOut": 0}


def test_audio_props_set_enable_switches_and_read_back(env):
    out, _ = run(env, {"kind": "audio", "clip_id": "a1", "volume_db": -6.5, "pan": 10,
                       "dialogue_leveler_enabled": True})
    props = env["a"].props
    assert props["AudioVolume"] == -6.5 and props["AudioVolumeEnabled"] is True
    assert props["AudioPanEnabled"] is True and props["AudioDialogueLevelerEnabled"] is True
    assert out["readback"]["AudioVolume"] == -6.5


def test_audio_props_refuse_video_clip_and_rejected_set(env):
    with pytest.raises(ValueError, match="audio_properties_need_an_audio_clip"):
        run(env, {"kind": "audio", "clip_id": "v1", "volume_db": -3})
    env["a"].reject.add("SetProperties")
    with pytest.raises(RuntimeError, match="api_rejected"):
        run(env, {"kind": "audio", "clip_id": "a1", "volume_db": -3})


def test_clip_props_enable_sections_and_enum_values(env):
    out, _ = run(env, {"kind": "clip_props", "clip_id": "v1", "resize_filter": 1,
                       "crop_left": 12.0, "opacity": 80})
    props = env["v"].props
    assert props["ResizeFilter"] == 1 and props["RetimeAndScalingEnabled"] is True
    assert props["CroppingEnabled"] is True and props["CompositeEnabled"] is True


def test_transition_needs_handles_and_reads_back(env):
    out, _ = run(env, {"kind": "transition", "clip_id": "v1", "type": "Cross Dissolve",
                       "position": "start", "duration": 12})
    assert out["readback"]["TransitionType"] == "Cross Dissolve"
    assert out["readback"]["TransitionDuration"] == 12
    with pytest.raises(ValueError, match="transition_needs_handle_frames"):
        run(env, {"kind": "transition", "clip_id": "v2", "type": "Cross Dissolve",
                  "position": "start"})


def test_transition_rejected_by_resolve_is_error(env):
    env["v"].AddTransition = lambda options: None
    with pytest.raises(RuntimeError, match="transition_rejected"):
        run(env, {"kind": "transition", "clip_id": "v1", "type": "Nope", "position": "end"})


def test_speed_with_readback(env):
    out, _ = run(env, {"kind": "speed", "clip_id": "v1", "percentage": 50.0})
    assert out["speed"]["Percentage"] == 50.0 and out["before"]["Percentage"] == 100.0


def test_effect_add_remove_enable(env):
    out, _ = run(env, {"kind": "effect", "clip_id": "v1", "action": "add", "category": "ofx",
                       "effect_id": "sharp-ofx"})
    assert out["effect"]["id"] == "sharp-ofx"
    run(env, {"kind": "effect", "clip_id": "v1", "action": "enable", "category": "ofx",
              "index": 1, "enabled": False})
    assert env["v"].effects["ofx"][0].enabled is False
    run(env, {"kind": "effect", "clip_id": "v1", "action": "remove", "category": "ofx", "index": 1})
    assert env["v"].effects["ofx"] == []


def test_effect_must_be_in_catalog_and_index_must_exist(env):
    with pytest.raises(ValueError, match="effect_not_available"):
        run(env, {"kind": "effect", "clip_id": "v1", "action": "add", "category": "ofx",
                  "effect_id": "invented"})
    with pytest.raises(ValueError, match="effect_index_not_found"):
        run(env, {"kind": "effect", "clip_id": "v1", "action": "remove", "category": "ofx",
                  "index": 1})
    for bad in (
        {"action": "add"},
        {"action": "remove", "effect_id": "x", "index": 1},
        {"action": "enable", "index": 1},
    ):
        with pytest.raises(Exception):
            ACTION.validate_python({"kind": "effect", "clip_id": "v", "category": "ofx", **bad})


def test_sharpen_builds_wired_comp_with_values_and_mask(env):
    out, _ = run(env, {"kind": "sharpen", "clip_id": "v1", "tool": "UnsharpMask",
                       "kernel_size": 12.0, "gain": 2.0, "threshold": 0.1,
                       "mask": {"center_x": 0.5, "center_y": 0.6, "width": 0.4, "height": 0.5,
                                "soft_edge": 0.02}})
    comp = env["v"].comp
    tool, mask = comp.added
    assert tool.tool == "UnsharpMask" and mask.tool == "RectangleMask"
    assert tool.inputs == {"XSize": 12.0, "Gain": 2.0, "Threshold": 0.1}
    assert tool.links["Input"] is comp.tools["MediaIn"] and tool.links["EffectMask"] is mask
    assert comp.tools["MediaOut"].links["Input"] is tool
    assert mask.inputs["Center"] == {1: 0.5, 2: 0.6} and out["mask"]["width"] == 0.4


def test_sharpen_plain_amount(env):
    run(env, {"kind": "sharpen", "clip_id": "v1", "amount": 1.5})
    tool = env["v"].comp.added[0]
    assert tool.tool == "Sharpen" and tool.inputs == {"Amount": 1.5}


def test_grade_copy_and_drx_use_fresh_versions(env):
    out, plan = run(env, {"kind": "grade", "action": "copy", "source_clip_id": "v1",
                          "clip_ids": ["v2"]})
    assert env["v"].copied_to == ["v2"] and env["v2"].versions == ["GBD_" + plan.command_id]
    out, plan = run(env, {"kind": "grade", "action": "drx", "clip_ids": ["v1"],
                          "path": str(env["drx"]), "grade_mode": 1})
    assert env["v"].drx == (str(env["drx"]), 1) and out["color_version"].startswith("GBD_")


def test_grade_drx_refuses_wrong_suffix_and_outside_roots(env, tmp_path):
    other = tmp_path / "x.cube"
    other.write_text("x")
    with pytest.raises(PermissionError, match="only_drx"):
        run(env, {"kind": "grade", "action": "drx", "clip_ids": ["v1"], "path": str(other)})
    outside = tmp_path.parent / "outside-roots.drx"
    outside.write_text("x")
    with pytest.raises(PermissionError):
        run(env, {"kind": "grade", "action": "drx", "clip_ids": ["v1"], "path": str(outside)})
    assert env["v"].versions == []


def test_normalize_experimental_mode_checked(env):
    out, _ = run(env, {"kind": "normalize", "clip_ids": ["a1"], "mode": "ITU-R BS.1770-4",
                       "target_loudness": -16.0})
    assert out["experimental"] and out["volume_db_after"] == {"a1": -3.5}
    assert env["t"].normalized[1]["setLevelMode"] == 7
    with pytest.raises(ValueError, match="normalize_mode_not_available"):
        run(env, {"kind": "normalize", "clip_ids": ["a1"], "mode": "Nope"})
    with pytest.raises(ValueError, match="normalize_needs_audio_clips"):
        run(env, {"kind": "normalize", "clip_ids": ["v1"], "mode": "ITU-R BS.1770-4"})


def test_missing_api_fails_closed_before_any_mutation(env):
    class Bare:
        def GetUniqueId(self):
            return "bare"

        def GetStart(self):
            return 0

        def GetEnd(self):
            return 10

        def GetTrackTypeAndIndex(self):
            return ["video", 1]

    env["t"].clips.append(Bare())
    with pytest.raises(RuntimeError, match="unsupported_api"):
        run(env, {"kind": "fades", "clip_id": "bare", "fade_in": 2})


def test_bridge_style_fake_callables_are_not_trusted(env):
    """The Resolve bridge returns a callable for any name; dir() must list real methods."""

    class Bridge:
        _real = {"GetUniqueId", "GetClipEnabled", "GetName", "GetFades"}

        def __dir__(self):
            return sorted(self._real)

        def __getattr__(self, name):
            return lambda *a, **k: True

        def GetUniqueId(self):
            return "bridge"

        def GetStart(self):
            return 0

        def GetEnd(self):
            return 1

    env["t"].clips.append(Bridge())
    with pytest.raises(RuntimeError, match="unsupported_api:SetFades"):
        run(env, {"kind": "fades", "clip_id": "bridge", "fade_in": 2})


def test_digest_covers_new_fields():
    base = {"kind": "fades", "clip_id": "a", "fade_in": 3}
    one = digest(make_plan("p", "t", ACTION.validate_python(base)))
    two = digest(make_plan("p", "t", ACTION.validate_python({**base, "fade_in": 4})))
    assert one != two


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "clip", "clip_id": "a"},
        {"kind": "clip", "clip_id": "a", "color": "Magenta"},
        {"kind": "delete_clips", "clip_ids": []},
        {"kind": "delete_clips", "clip_ids": ["a", "a"]},
        {"kind": "delete_clips", "clip_ids": ["a"] * 51},
        {"kind": "delete_clips", "clip_ids": ["a"], "path": "/x"},
        {"kind": "trim", "clip_id": "a"},
        {"kind": "fades", "clip_id": "a"},
        {"kind": "fades", "clip_id": "a", "fade_in": -1},
        {"kind": "audio", "clip_id": "a"},
        {"kind": "audio", "clip_id": "a", "volume_db": 31},
        {"kind": "clip_props", "clip_id": "a"},
        {"kind": "transition", "clip_id": "a", "type": "x;y", "position": "start"},
        {"kind": "transition", "clip_id": "a", "type": "x", "position": "middle"},
        {"kind": "speed", "clip_id": "a", "percentage": 5000},
        {"kind": "sharpen", "clip_id": "a", "tool": "Blur"},
        {"kind": "sharpen", "clip_id": "a", "mask": {"center_x": 2, "center_y": 0, "width": 1, "height": 1}},
        {"kind": "grade", "action": "copy", "clip_ids": ["a"]},
        {"kind": "grade", "action": "drx", "clip_ids": ["a"]},
        {"kind": "grade", "action": "copy", "source_clip_id": "a", "clip_ids": ["a"]},
        {"kind": "normalize", "clip_ids": ["a"] * 21, "mode": "x"},
        {"kind": "script", "code": "x"},
    ],
)
def test_new_schemas_reject_bad_shapes(bad):
    with pytest.raises(Exception):
        ACTION.validate_python(bad)


def test_only_timeline_edits_module_names_delete_methods():
    import inspect
    from grokbot_davinci import editor, timeline_edits

    assert "DeleteClips" in inspect.getsource(timeline_edits)
    for forbidden in ("DeleteGaps", "RippleDeleteSilence", "DeleteTimelines", "DeleteFolders", "DeleteTrack"):
        assert forbidden not in inspect.getsource(timeline_edits)
        assert forbidden not in inspect.getsource(editor)


def test_slow_kind_gets_longer_bound_only_for_normalize():
    from grokbot_davinci.timeline_edits import SLOW_KINDS

    assert SLOW_KINDS == {"normalize": 20}


# ---- read domains ------------------------------------------------------------------


def test_capabilities_list_new_kinds_and_domains(env):
    caps = env["adapter"].inspect({"domain": "capabilities"})
    for kind in ("sharpen", "delete_clips", "trim", "move", "fades", "audio", "transition",
                 "speed", "effect", "clip", "clip_props", "grade", "normalize"):
        assert kind in caps["edit_kinds"]
    for domain in ("api_probe", "effects", "item", "grade", "frame", "thumbnails"):
        assert domain in caps["read_domains"]


def test_inventory_marks_disabled_clips_and_track_state(env):
    env["v2"].enabled = False
    out = env["adapter"].inspect({"domain": "inventory", "track_type": "video", "track_index": 1})
    rows = {c["id"]: c for c in out["tracks"][0]["clips"]}
    assert rows["v2"]["disabled"] is True and "disabled" not in rows["v1"]
    assert out["tracks"][0]["enabled"] is True
    out = env["adapter"].inspect({"domain": "inventory", "track_type": "video", "track_index": 2})
    assert out["tracks"][0]["enabled"] is False and out["tracks"][0]["locked"] is False


def test_effects_domain_filters_and_pages(env):
    out = env["adapter"].inspect({"domain": "effects", "query": "sharp"})
    assert out["total"] == 1 and out["effects"][0]["id"] == "sharp-ofx"
    out = env["adapter"].inspect({"domain": "effects", "media_type": "audio"})
    assert out["effects"][0]["id"] == "reverb"


def test_item_and_grade_domains(env):
    env["v"].AddEffect("ofx", "sharp-ofx")
    item = env["adapter"].inspect({"domain": "item", "clip_id": "v1"})
    assert item["type"] == "video" and item["enabled"] is True
    assert item["effects"]["ofx"][0]["id"] == "sharp-ofx" and item["fades"]["FadeIn"] == 0
    g = env["adapter"].inspect({"domain": "grade", "clip_id": "v1"})
    assert g["node_count"] == 1 and g["nodes"][0]["cdl"]["Slope"] == "1 1 1"
    json.dumps(item), json.dumps(g)
    with pytest.raises(Exception):
        env["adapter"].inspect({"domain": "item"})


def test_frame_domain_shrinks_to_fit_and_stays_under_cap(env):
    out = env["adapter"].inspect({"domain": "frame", "frame": 10, "max_dimension": 1920,
                                  "quality": 100})
    assert out["base64_chars"] <= 22000 and out["max_dimension"] < 1920
    assert len(json.dumps(out)) < 32768
    base64.b64decode(out["data"])
    clip = env["adapter"].inspect({"domain": "frame", "frame": 5, "clip_id": "v1"})
    assert clip["clip_id"] == "v1" and clip["frame_offset_in_clip"] == 5


def test_frame_domain_failures_are_loud(env):
    env["t"].ExportFrame = lambda f, o: {"success": False, "error": "not on a video page"}
    with pytest.raises(RuntimeError, match="export_failed:not on a video page"):
        env["adapter"].inspect({"domain": "frame", "frame": 1})
    env["t"].ExportFrame = lambda f, o: {"success": True, "data": "A" * 10**6, "width": 1, "height": 1}
    with pytest.raises(ValueError, match="image_too_large"):
        env["adapter"].inspect({"domain": "frame", "frame": 1})
    for bad in ({"domain": "frame"}, {"domain": "thumbnails"},
                {"domain": "thumbnails", "frames": list(range(17))},
                {"domain": "frame", "frame": 1, "max_dimension": 5000}):
        with pytest.raises(Exception):
            env["adapter"].inspect(bad)


def test_thumbnails_domain(env):
    out = env["adapter"].inspect({"domain": "thumbnails", "frames": [0, 10, 20]})
    assert out["frames"] == [0, 10, 20] and out["format"] == "jpg"


def test_api_probe_reports_present_and_missing(env):
    out = env["adapter"].inspect({"domain": "api_probe"})
    assert out["version"] == "21.2.0.6"
    assert "SetFades" in out["probe"]["item"]["present"]
    assert "ExportThumbnails" in out["probe"]["timeline"]["present"]
    assert "DeleteGaps" in out["probe"]["timeline"]["missing"]
    assert out["dir_informative"]["item"] is True


def test_read_domains_never_call_mutating_methods(env):
    seen = []
    for obj in (env["v"], env["t"]):
        for name in dir(obj):
            fn = getattr(obj, name)
            if name.startswith(("Set", "Add", "Delete", "Move", "Normalize", "Apply", "Copy", "Clear", "Load")) and callable(fn):
                setattr(obj, name, lambda *a, _n=name, **k: seen.append(_n))
    adapter = env["adapter"]
    for request in (
        {"domain": "item", "clip_id": "v1"},
        {"domain": "grade", "clip_id": "v1"},
        {"domain": "api_probe"},
        {"domain": "effects"},
        {"domain": "inventory"},
        {"domain": "frame", "frame": 3},
        {"domain": "thumbnails", "frames": [1]},
    ):
        adapter.inspect(request)
    assert seen == []


# ---- 0.9.1: fusion_comp, UnsharpMask ids, sharpen rollback ---------------------------------


def with_comps(env, *names):
    v = env["v"]
    for name in names:
        v.comps[name] = FakeComp(name)
    v.active_comp = names[-1] if names else None
    return v


def test_unsharp_uses_documented_input_ids_not_kernelsize(env):
    run(env, {"kind": "sharpen", "clip_id": "v1", "tool": "UnsharpMask", "kernel_size": 7.5})
    tool = env["v"].comp.added[0]
    assert set(tool.inputs) == {"XSize", "Gain", "Threshold"}
    assert "KernelSize" not in tool.inputs and tool.inputs["XSize"] == 7.5


def test_input_ids_checked_against_the_live_tool(env):
    class Strange(FakeNode):
        def GetInputList(self):
            return {0: type("P", (), {"GetAttrs": lambda s: {"INPS_ID": "Other"},
                                     "GetConnectedOutput": lambda s: None})()}

    from grokbot_davinci.timeline_edits import set_checked_input

    with pytest.raises(RuntimeError, match="fusion_input_unknown:Amount available:Other"):
        set_checked_input(Strange("Sharpen"), "Amount", 1.0)


def test_sharpen_failure_deletes_partial_comp_and_reactivates_previous(env):
    v = with_comps(env, "Composition 1")
    v.fail_tool = ("Sharpen", "Amount")
    with pytest.raises(RuntimeError, match="sharpen_failed_rolled_back:fusion_input_readback_mismatch:Amount"):
        run(env, {"kind": "sharpen", "clip_id": "v1", "amount": 1.0})
    assert v.GetFusionCompNameList() == ["Composition 1"] and v.active_comp == "Composition 1"
    assert statuses(env)[-1] != "api_reported_applied"


def test_sharpen_failure_after_mask_step_also_rolls_back(env):
    v = with_comps(env, "Composition 1")
    v.fail_tool = ("RectangleMask", "Width")
    with pytest.raises(RuntimeError, match="sharpen_failed_rolled_back"):
        run(env, {"kind": "sharpen", "clip_id": "v1",
                  "mask": {"center_x": 0.5, "center_y": 0.5, "width": 0.4, "height": 0.4}})
    assert v.GetFusionCompNameList() == ["Composition 1"] and v.active_comp == "Composition 1"


def test_sharpen_failure_on_clip_without_comps_just_deletes_partial(env):
    v = env["v"]
    v.fail_tool = ("Sharpen", "Amount")
    with pytest.raises(RuntimeError, match="sharpen_failed_rolled_back"):
        run(env, {"kind": "sharpen", "clip_id": "v1"})
    assert v.GetFusionCompNameList() == []


def test_sharpen_reports_incomplete_cleanup_honestly(env):
    v = with_comps(env, "Composition 1")
    v.fail_tool = ("Sharpen", "Amount")
    v.delete_comp_ok = False
    with pytest.raises(RuntimeError, match="sharpen_failed_cleanup_incomplete:.*partial_comp_not_deleted"):
        run(env, {"kind": "sharpen", "clip_id": "v1"})
    assert v.active_comp == "Composition 1"  # previous was still re-activated


def test_sharpen_with_several_comps_needs_restore_comp(env):
    v = with_comps(env, "Composition 1", "Composition 2")
    with pytest.raises(ValueError, match="ambiguous_active_comp_pass_restore_comp"):
        run(env, {"kind": "sharpen", "clip_id": "v1"})
    assert v.GetFusionCompNameList() == ["Composition 1", "Composition 2"]
    with pytest.raises(ValueError, match="restore_comp_not_found"):
        run(env, {"kind": "sharpen", "clip_id": "v1", "restore_comp": "nope"})
    v.fail_tool = ("Sharpen", "Amount")
    with pytest.raises(RuntimeError, match="rolled_back"):
        run(env, {"kind": "sharpen", "clip_id": "v1", "restore_comp": "Composition 1"})
    assert v.active_comp == "Composition 1" and len(v.comps) == 2


def test_sharpen_success_reports_replaced_comp(env):
    with_comps(env, "Composition 1")
    out, _ = run(env, {"kind": "sharpen", "clip_id": "v1"})
    assert out["composition"] == "Composition 2" and out["replaces_active"] == "Composition 1"
    assert out["kept_compositions"] == ["Composition 1"]
    assert env["v"].active_comp == "Composition 2"


def test_fusion_comp_list_activate_delete_fix_plan(env):
    v = with_comps(env, "Composition 1", "Composition 2")
    out, _ = run(env, {"kind": "fusion_comp", "clip_id": "v1", "action": "list"})
    assert out["comps"] == ["Composition 1", "Composition 2"] and out["active"] is None
    out, _ = run(env, {"kind": "fusion_comp", "clip_id": "v1", "action": "activate",
                       "name": "Composition 1"})
    assert v.active_comp == "Composition 1" and out["comp_name_confirmed"] is True
    out, _ = run(env, {"kind": "fusion_comp", "clip_id": "v1", "action": "delete",
                       "name": "Composition 2"})
    assert out["comps"] == ["Composition 1"] and v.GetFusionCompNameList() == ["Composition 1"]
    assert v.active_comp == "Composition 1"


def test_fusion_comp_delete_activates_survivor_first_and_refuses_last(env):
    v = with_comps(env, "Composition 1", "Composition 2")
    out, _ = run(env, {"kind": "fusion_comp", "clip_id": "v1", "action": "delete",
                       "name": "Composition 2", "activate_after": "Composition 1"})
    assert out["activated_before_delete"] == "Composition 1" and v.active_comp == "Composition 1"
    with pytest.raises(ValueError, match="refuse_to_delete_last_comp"):
        run(env, {"kind": "fusion_comp", "clip_id": "v1", "action": "delete",
                  "name": "Composition 1"})
    assert v.GetFusionCompNameList() == ["Composition 1"]


def test_fusion_comp_unknown_names_refused_before_mutation(env):
    v = with_comps(env, "Composition 1", "Composition 2")
    for action, name in (("activate", "ghost"), ("delete", "ghost")):
        with pytest.raises(ValueError, match="comp_not_found:ghost"):
            run(env, {"kind": "fusion_comp", "clip_id": "v1", "action": action, "name": name})
    with pytest.raises(ValueError, match="activate_after_not_found"):
        run(env, {"kind": "fusion_comp", "clip_id": "v1", "action": "delete",
                  "name": "Composition 2", "activate_after": "ghost"})
    assert v.GetFusionCompNameList() == ["Composition 1", "Composition 2"]
    assert v.active_comp == "Composition 2"


def test_fusion_comp_delete_readback_failure_is_reported(env):
    v = with_comps(env, "Composition 1", "Composition 2")
    v.delete_comp_ok = False
    with pytest.raises(RuntimeError, match="api_rejected_or_unverified"):
        run(env, {"kind": "fusion_comp", "clip_id": "v1", "action": "delete",
                  "name": "Composition 2"})


def test_fusion_comp_refused_on_original_timeline_even_for_list(env):
    v = with_comps(env, "Composition 1", "Composition 2")
    for action in ({"action": "list"}, {"action": "activate", "name": "Composition 1"},
                   {"action": "delete", "name": "Composition 2"}):
        with pytest.raises(PermissionError):
            run(env, {"kind": "fusion_comp", "clip_id": "v1", **action}, timeline_id="original")
    assert v.GetFusionCompNameList() == ["Composition 1", "Composition 2"]


def test_fusion_comp_validation():
    for bad in (
        {"action": "list", "name": "x"},
        {"action": "activate"},
        {"action": "delete"},
        {"action": "activate", "name": "a", "activate_after": "b"},
        {"action": "delete", "name": "a", "activate_after": "a"},
        {"action": "rename", "name": "a"},
        {"action": "delete", "name": ""},
    ):
        with pytest.raises(Exception):
            ACTION.validate_python({"kind": "fusion_comp", "clip_id": "v", **bad})


def test_fusion_inspect_lists_comp_names(env):
    with_comps(env, "Composition 1", "Composition 2")
    out = env["adapter"].inspect(
        __import__("grokbot_davinci.protocol", fromlist=["Inspection"]).Inspection(
            domain="fusion", clip_id="v1"
        )
    )
    assert out["comp_names"] == ["Composition 1", "Composition 2"] and out["comp_count"] == 2
    assert out["active_comp"] is None and "active_comp_note" in out
