"""Resolve 21.1/21.2 clip-level edits (0.9.0; fusion_comp and sharpen cleanup 0.9.1).

Every kind here runs only after Editor.execute() has required a registered working copy,
so none of it can touch an original timeline. Each kind maps to documented scripting calls,
checks them with strict_method() before any mutation, and reads the result back.
"""

import math

EXT_KINDS = frozenset(
    {
        "clip",
        "delete_clips",
        "trim",
        "move",
        "fades",
        "audio",
        "transition",
        "speed",
        "effect",
        "sharpen",
        "fusion_comp",
        "clip_props",
        "grade",
        "normalize",
    }
)
# Kinds that may legitimately run longer than the default 8 second native-call ceiling.
SLOW_KINDS = {"normalize": 20}


def method(obj, name):
    from .editor import method as base

    return base(obj, name)


def strict_method(obj, name):
    """method() plus a dir() membership check.

    The Resolve bridge can hand back a callable for any attribute name, so a bare
    callable() test passes for methods that do not exist. When dir() is informative
    (it lists Get* methods) the name must also be listed there.
    """
    function = method(obj, name)
    try:
        names = [n for n in dir(obj) if isinstance(n, str)]
    except Exception:  # noqa: BLE001 - dir() is best-effort on foreign objects
        return function
    if any(n.startswith("Get") for n in names) and name not in names:
        raise RuntimeError("unsupported_api:" + name)
    return function


def close(actual, expected, tolerance=1e-3):
    if isinstance(expected, bool) or isinstance(actual, bool):
        return actual == expected
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        return math.isclose(actual, expected, abs_tol=tolerance, rel_tol=1e-6)
    return actual == expected


def ok(value, reason="api_rejected_or_unverified"):
    if value is not True:
        raise RuntimeError(reason)


def find_clips(editor, t, ids):
    return [editor.clip(t, clip_id) for clip_id in ids]


def item_type(item):
    function = getattr(item, "GetType", None)
    return function() if callable(function) else None


def readback_props(item, expected):
    got = strict_method(item, "GetProperties")() or {}
    bad = {
        key: {"expected": value, "actual": got.get(key)}
        for key, value in expected.items()
        if not close(got.get(key), value)
    }
    if bad:
        raise RuntimeError("property_readback_mismatch_inspect_no_retry:" + str(bad)[:300])
    return {key: got.get(key) for key in expected}


def set_props(item, props):
    strict_method(item, "GetProperties")
    ok(strict_method(item, "SetProperties")(props))
    return readback_props(item, props)


def all_item_ids(editor, t):
    seen = set()
    for kind in ("video", "audio"):
        for index in range(1, min(t.GetTrackCount(kind), 128) + 1):
            for item in t.GetItemListInTrack(kind, index) or []:
                seen.add(str(item.GetUniqueId()))
    return seen


# ---- property tables -------------------------------------------------------------

AUDIO_FIELDS = (
    ("volume_db", "AudioVolume", "AudioVolumeEnabled"),
    ("pan", "AudioPan", "AudioPanEnabled"),
    ("pitch_semitones", "AudioPitchSemiTones", "AudioPitchEnabled"),
    ("pitch_cents", "AudioPitchCents", "AudioPitchEnabled"),
    ("voice_isolation_amount", "AudioVoiceIsolationAmount", "AudioVoiceIsolationEnabled"),
    (
        "dialogue_leveler_output_gain_db",
        "AudioDialogueLevelerOutputGain",
        "AudioDialogueLevelerEnabled",
    ),
)
AUDIO_FLAGS = (
    ("voice_isolation_enabled", "AudioVoiceIsolationEnabled"),
    ("dialogue_leveler_enabled", "AudioDialogueLevelerEnabled"),
)
VIDEO_FIELDS = (
    ("crop_left", "CropLeft"),
    ("crop_right", "CropRight"),
    ("crop_top", "CropTop"),
    ("crop_bottom", "CropBottom"),
    ("crop_softness", "CropSoftness"),
    ("flip_x", "FlipX"),
    ("flip_y", "FlipY"),
    ("composite_mode", "CompositeMode"),
    ("opacity", "Opacity"),
    ("distortion", "Distortion"),
    ("retime_process", "RetimeProcess"),
    ("motion_estimation", "MotionEstimation"),
    ("scaling", "Scaling"),
    ("resize_filter", "ResizeFilter"),
)
# Property keys that need their Inspector section switched on for the value to apply.
VIDEO_SECTION = {
    "CropLeft": "CroppingEnabled",
    "CropRight": "CroppingEnabled",
    "CropTop": "CroppingEnabled",
    "CropBottom": "CroppingEnabled",
    "CropSoftness": "CroppingEnabled",
    "CompositeMode": "CompositeEnabled",
    "Opacity": "CompositeEnabled",
    "Distortion": "LensCorrectionEnabled",
    "RetimeProcess": "RetimeAndScalingEnabled",
    "MotionEstimation": "RetimeAndScalingEnabled",
    "Scaling": "RetimeAndScalingEnabled",
    "ResizeFilter": "RetimeAndScalingEnabled",
}


def audio_props(a):
    props = {}
    for field, key, switch in AUDIO_FIELDS:
        value = getattr(a, field)
        if value is not None:
            props[key] = value
            props.setdefault(switch, True)
    for field, key in AUDIO_FLAGS:
        value = getattr(a, field)
        if value is not None:
            props[key] = value
    return props


def video_props(a):
    props = {}
    for field, key in VIDEO_FIELDS:
        value = getattr(a, field)
        if value is not None:
            props[key] = value
            if key in VIDEO_SECTION:
                props.setdefault(VIDEO_SECTION[key], True)
    return props


# ---- preflight (read only) ---------------------------------------------------------


def preflight(editor, p, t, a):
    kind = a.kind
    if kind == "clip":
        item = editor.clip(t, a.clip_id)
        if a.enabled is not None:
            strict_method(item, "SetClipEnabled")
            strict_method(item, "GetClipEnabled")
        if a.color is not None:
            strict_method(item, "ClearClipColor" if a.color == "none" else "SetClipColor")
            strict_method(item, "GetClipColor")
        if a.name is not None:
            strict_method(item, "SetName")
        if a.flag is not None:
            strict_method(item, "AddFlag")
            strict_method(item, "GetFlagList")
    elif kind == "delete_clips":
        strict_method(t, "DeleteClips")
        find_clips(editor, t, a.clip_ids)
    elif kind == "trim":
        item = editor.clip(t, a.clip_id)
        for name in ("GetLeftOffset", "GetRightOffset", "GetDuration"):
            strict_method(item, name)
        if a.head_frames:
            strict_method(item, "SetLeftOffset")
        if a.tail_frames:
            strict_method(item, "SetRightOffset")
        trim_plan(item, a)
    elif kind == "move":
        strict_method(t, "MoveItems")
        items = find_clips(editor, t, a.clip_ids)
        lead, _ = move_lead(items)
        if a.start_frame is not None and a.start_frame < t.GetStartFrame():
            raise ValueError("move_before_timeline_start")
        if a.track_index is not None:
            types = {str(strict_method(i, "GetTrackTypeAndIndex")()[0]) for i in items}
            if len(types) != 1:
                raise ValueError("move_track_index_needs_one_track_type")
            if a.track_index > t.GetTrackCount(types.pop()):
                raise ValueError("move_target_track_missing")
        del lead
    elif kind == "fades":
        item = editor.clip(t, a.clip_id)
        strict_method(item, "GetFades")
        strict_method(item, "SetFades")
    elif kind == "audio":
        item = editor.clip(t, a.clip_id)
        if item_type(item) not in (None, "audio"):
            raise ValueError("audio_properties_need_an_audio_clip")
        strict_method(item, "SetProperties")
        strict_method(item, "GetProperties")
    elif kind == "clip_props":
        item = editor.clip(t, a.clip_id)
        strict_method(item, "SetProperties")
        strict_method(item, "GetProperties")
    elif kind == "transition":
        item = editor.clip(t, a.clip_id)
        strict_method(item, "AddTransition")
        handles = strict_method(
            item, "GetLeftOffset" if a.position == "start" else "GetRightOffset"
        )()
        if not isinstance(handles, (int, float)) or handles <= 0:
            raise ValueError("transition_needs_handle_frames_on_that_side")
    elif kind == "speed":
        item = editor.clip(t, a.clip_id)
        strict_method(item, "GetSpeed")
        strict_method(item, "SetSpeed")
    elif kind == "effect":
        item = editor.clip(t, a.clip_id)
        strict_method(item, "GetEffects")
        if a.action == "add":
            strict_method(item, "AddEffect")
            media = "audio" if a.category == "audio" else "video"
            listing = strict_method(editor.resolve, "GetEffectsList")(media) or []
            if not any(
                e.get("id") == a.effect_id and e.get("category") == a.category
                for e in listing
                if isinstance(e, dict)
            ):
                raise ValueError("effect_not_available_see_effects_domain")
        else:
            effects = strict_method(item, "GetEffects")(a.category) or []
            if a.index > len(effects):
                raise ValueError("effect_index_not_found")
            strict_method(item, "DeleteEffects" if a.action == "remove" else "GetEffects")
    elif kind == "sharpen":
        item = editor.clip(t, a.clip_id)
        strict_method(item, "AddFusionComp")
        for name in ("GetFusionCompNameList", "LoadFusionCompByName", "DeleteFusionCompByName"):
            strict_method(item, name)  # needed to clean up a failed build
        previous_comp(item, a.restore_comp)
    elif kind == "fusion_comp":
        item = editor.clip(t, a.clip_id)
        names = comp_names(item)
        if a.action == "activate":
            strict_method(item, "LoadFusionCompByName")
            if a.name not in names:
                raise ValueError("comp_not_found:" + a.name)
        elif a.action == "delete":
            strict_method(item, "LoadFusionCompByName")
            strict_method(item, "DeleteFusionCompByName")
            if a.name not in names:
                raise ValueError("comp_not_found:" + a.name)
            remaining = [n for n in names if n != a.name]
            if not remaining:
                raise ValueError("refuse_to_delete_last_comp")
            if a.activate_after is not None and a.activate_after not in remaining:
                raise ValueError("activate_after_not_found:" + a.activate_after)
    elif kind == "grade":
        targets = find_clips(editor, t, a.clip_ids)
        for item in targets:
            strict_method(item, "AddVersion")
            strict_method(item, "LoadVersionByName")
            strict_method(item, "GetNodeGraph")
        if a.action == "copy":
            strict_method(editor.clip(t, a.source_clip_id), "CopyGrades")
        else:
            if editor.policy.checked_path(a.path).suffix.lower() != ".drx":
                raise PermissionError("only_drx_stills_allowed")
    elif kind == "normalize":
        strict_method(t, "NormalizeAudioLevel")
        modes = strict_method(t, "GetNormalizeAudioModes")() or []
        if a.mode not in modes:
            raise ValueError("normalize_mode_not_available:" + ",".join(map(str, modes))[:200])
        items = find_clips(editor, t, a.clip_ids)
        if any(item_type(i) not in (None, "audio") for i in items):
            raise ValueError("normalize_needs_audio_clips")
    else:
        raise ValueError("unsupported_action")


def trim_plan(item, a):
    left = item.GetLeftOffset()
    right = item.GetRightOffset()
    duration = item.GetDuration()
    if a.head_frames > 0 and a.head_frames >= duration:
        raise ValueError("trim_would_remove_whole_clip")
    if a.head_frames < 0 and -a.head_frames > left:
        raise ValueError("head_extension_exceeds_available_handle")
    if a.tail_frames < 0 and -a.tail_frames > right:
        raise ValueError("tail_extension_exceeds_available_handle")
    if a.head_frames + a.tail_frames >= duration:
        raise ValueError("trim_would_remove_whole_clip")
    return left, right, duration


def move_lead(items):
    ordered = sorted(
        items, key=lambda i: (i.GetStart(), int(i.GetTrackTypeAndIndex()[1]))
    )
    return ordered[0], ordered


# ---- apply -------------------------------------------------------------------------


def apply(editor, p, t, a, plan):
    kind = a.kind
    if kind == "clip":
        return apply_clip(editor, t, a)
    if kind == "delete_clips":
        items = find_clips(editor, t, a.clip_ids)
        ok(t.DeleteClips(items, a.ripple))
        remaining = all_item_ids(editor, t)
        if any(clip_id in remaining for clip_id in a.clip_ids):
            raise RuntimeError("delete_readback_mismatch_inspect_no_retry")
        return {"deleted": len(items), "ripple": a.ripple, "working_copy_only": True}
    if kind == "trim":
        return apply_trim(editor, t, a)
    if kind == "move":
        return apply_move(editor, t, a)
    if kind == "fades":
        item = editor.clip(t, a.clip_id)
        before = strict_method(item, "GetFades")() or {}
        want = {
            "FadeIn": a.fade_in if a.fade_in is not None else before.get("FadeIn", 0),
            "FadeOut": a.fade_out if a.fade_out is not None else before.get("FadeOut", 0),
        }
        ok(item.SetFades(want))
        after = item.GetFades() or {}
        if not all(close(after.get(k), v, 0.5) for k, v in want.items()):
            raise RuntimeError("fades_readback_mismatch_inspect_no_retry")
        return {"before": before, "fades": after}
    if kind in ("audio", "clip_props"):
        item = editor.clip(t, a.clip_id)
        props = audio_props(a) if kind == "audio" else video_props(a)
        return {"readback": set_props(item, props)}
    if kind == "transition":
        item = editor.clip(t, a.clip_id)
        options = {
            "type": a.type,
            "category": a.category,
            "position": a.position,
            "alignment": a.alignment,
        }
        if a.duration is not None:
            options["duration"] = a.duration
        made = item.AddTransition(options)
        if not made:
            raise RuntimeError("transition_rejected_check_type_category_handles")
        out = {"requested": options}
        kind_name = item_type(made)
        if kind_name != "transition":
            raise RuntimeError("transition_readback_not_a_transition_inspect_no_retry")
        got = made.GetProperties() or {}
        out["transition_id"] = str(made.GetUniqueId())
        out["readback"] = {
            k: got.get(k)
            for k in (
                "TransitionType",
                "TransitionCategory",
                "TransitionDuration",
                "TransitionAlignment",
            )
        }
        return out
    if kind == "speed":
        item = editor.clip(t, a.clip_id)
        before = item.GetSpeed() or {}
        want = {
            "Percentage": a.percentage,
            "StretchKeyframesToFit": a.stretch_keyframes,
            "RippleTimeline": a.ripple,
        }
        if a.pitch_correction is not None:
            want["PitchCorrection"] = a.pitch_correction
        ok(item.SetSpeed(want))
        after = item.GetSpeed() or {}
        if not close(after.get("Percentage"), a.percentage, 0.01):
            raise RuntimeError("speed_readback_mismatch_inspect_no_retry")
        return {"before": before, "speed": after}
    if kind == "effect":
        return apply_effect(editor, t, a)
    if kind == "sharpen":
        return apply_sharpen(editor, t, a)
    if kind == "fusion_comp":
        return apply_fusion_comp(editor, t, a)
    if kind == "grade":
        return apply_grade(editor, t, a, plan)
    if kind == "normalize":
        return apply_normalize(editor, t, a)
    raise ValueError("unsupported_action")


def apply_clip(editor, t, a):
    item = editor.clip(t, a.clip_id)
    out = {}
    if a.enabled is not None:
        ok(item.SetClipEnabled(a.enabled))
        if item.GetClipEnabled() is not a.enabled:
            raise RuntimeError("enabled_readback_mismatch_inspect_no_retry")
        out["enabled"] = a.enabled
    if a.color is not None:
        ok(item.ClearClipColor() if a.color == "none" else item.SetClipColor(a.color))
        want = "" if a.color == "none" else a.color
        if (item.GetClipColor() or "") != want:
            raise RuntimeError("color_readback_mismatch_inspect_no_retry")
        out["color"] = a.color
    if a.name is not None:
        ok(item.SetName(a.name))
        if item.GetName() != a.name:
            raise RuntimeError("name_readback_mismatch_inspect_no_retry")
        out["name"] = a.name
    if a.flag is not None:
        ok(item.AddFlag(a.flag))
        if a.flag not in (item.GetFlagList() or []):
            raise RuntimeError("flag_readback_mismatch_inspect_no_retry")
        out["flag"] = a.flag
    return out


def apply_trim(editor, t, a):
    item = editor.clip(t, a.clip_id)
    left, right, duration = trim_plan(item, a)
    before = {
        "start": item.GetStart(),
        "end": item.GetEnd(),
        "duration": duration,
        "left_offset": left,
        "right_offset": right,
    }
    if a.head_frames:
        ok(item.SetLeftOffset(left + a.head_frames, False, a.update_linked))
    if a.tail_frames:
        ok(item.SetRightOffset(right + a.tail_frames, False, a.update_linked))
    after = {
        "start": item.GetStart(),
        "end": item.GetEnd(),
        "duration": item.GetDuration(),
        "left_offset": item.GetLeftOffset(),
        "right_offset": item.GetRightOffset(),
    }
    expected = duration - a.head_frames - a.tail_frames
    if not close(after["duration"], expected, 0.01):
        raise RuntimeError(
            "trim_readback_mismatch_inspect_no_retry:" + str({"before": before, "after": after})
        )
    return {"before": before, "after": after}


def apply_move(editor, t, a):
    items = find_clips(editor, t, a.clip_ids)
    lead, ordered = move_lead(items)
    old = {str(i.GetUniqueId()): (i.GetStart(), int(i.GetTrackTypeAndIndex()[1])) for i in items}
    position = {}
    if a.start_frame is not None:
        position["startFrame"] = a.start_frame
    if a.track_index is not None:
        position["trackIndex"] = a.track_index
    ok(t.MoveItems(items, position, a.move_linked, False))
    lead_start = old[str(lead.GetUniqueId())][0]
    delta = (a.start_frame - lead_start) if a.start_frame is not None else 0
    for item in items:
        start, _track = old[str(item.GetUniqueId())]
        if not close(item.GetStart(), start + delta, 0.01):
            raise RuntimeError("move_readback_mismatch_inspect_no_retry")
    if a.track_index is not None and int(lead.GetTrackTypeAndIndex()[1]) != a.track_index:
        raise RuntimeError("move_track_readback_mismatch_inspect_no_retry")
    return {
        "moved": len(items),
        "now": {
            str(i.GetUniqueId()): [i.GetStart(), i.GetEnd(), int(i.GetTrackTypeAndIndex()[1])]
            for i in ordered
        },
    }


def apply_effect(editor, t, a):
    item = editor.clip(t, a.clip_id)
    effects = item.GetEffects(a.category) or []
    count = len(effects)
    if a.action == "add":
        made = item.AddEffect(a.category, a.effect_id)
        if not made:
            raise RuntimeError("effect_rejected_see_effects_domain")
        info = made.GetInfo() or {}
        if info.get("id") != a.effect_id:
            raise RuntimeError("effect_readback_mismatch_inspect_no_retry")
        return {"effect": info, "count": len(item.GetEffects(a.category) or [])}
    target = effects[a.index - 1]
    if a.action == "remove":
        info = target.GetInfo() or {}
        ok(item.DeleteEffects([target]))
        if len(item.GetEffects(a.category) or []) != count - 1:
            raise RuntimeError("effect_remove_readback_mismatch_inspect_no_retry")
        return {"removed": info, "count": count - 1}
    ok(target.SetIsEnabled(a.enabled))
    if target.GetIsEnabled() is not a.enabled:
        raise RuntimeError("effect_enable_readback_mismatch_inspect_no_retry")
    return {"index": a.index, "enabled": a.enabled}


def comp_names(item):
    names = strict_method(item, "GetFusionCompNameList")()
    if names is None:
        return []
    if not isinstance(names, (list, tuple)) or not all(isinstance(n, str) for n in names):
        raise RuntimeError("fusion_comp_list_unreadable")
    return list(names)


def previous_comp(item, restore_comp):
    """The comp to re-activate if a build fails, or None when the clip has no comps.

    Resolve has no read for the active comp. One comp means that one is active; with several
    the caller must say which to restore rather than have this guess.
    """
    names = comp_names(item)
    if restore_comp is not None:
        if restore_comp not in names:
            raise ValueError("restore_comp_not_found:" + restore_comp)
        return restore_comp
    if len(names) > 1:
        raise ValueError("ambiguous_active_comp_pass_restore_comp:" + ",".join(names)[:300])
    return names[0] if names else None


def fusion_input_ids(tool):
    ids = set()
    try:
        for port in (tool.GetInputList() or {}).values():
            ident = port.GetAttrs().get("INPS_ID")
            if isinstance(ident, str):
                ids.add(ident)
    except Exception:  # noqa: BLE001 - best effort; set_input still reads every value back
        return set()
    return ids


# Fusion script input ids (Resolve Fusion docs / saved .setting files):
#   Sharpen:     Amount
#   UnsharpMask: XSize (the "Size" slider; Lock X/Y keeps YSize equal), Gain, Threshold
#   RectangleMask: Center, Width, Height, SoftEdge, Invert
def set_checked_input(tool, key, value):
    from .editor import input_matches

    known = fusion_input_ids(tool)
    if known and key not in known:
        raise RuntimeError(
            "fusion_input_unknown:" + key + " available:" + ",".join(sorted(known))[:300]
        )
    tool.SetInput(key, value)
    if not input_matches(tool.GetInput(key), value):
        raise RuntimeError("fusion_input_readback_mismatch:" + key)


def rollback_comp(item, created, before, previous):
    """Re-activate the previous comp, delete the partial one, and prove the list is restored."""
    problems = []
    try:
        if previous is not None and strict_method(item, "LoadFusionCompByName")(previous) is None:
            problems.append("previous_comp_not_reactivated")
    except Exception as exc:  # noqa: BLE001
        problems.append("reactivate_failed:" + type(exc).__name__)
    try:
        if created is not None and strict_method(item, "DeleteFusionCompByName")(created) is not True:
            problems.append("partial_comp_not_deleted")
    except Exception as exc:  # noqa: BLE001
        problems.append("delete_failed:" + type(exc).__name__)
    try:
        if comp_names(item) != before:
            problems.append("comp_list_differs_from_before")
    except Exception as exc:  # noqa: BLE001
        problems.append("comp_list_unreadable:" + type(exc).__name__)
    return problems


def apply_sharpen(editor, t, a):
    from .editor import connect_fusion_input

    item = editor.clip(t, a.clip_id)
    before = comp_names(item)
    previous = previous_comp(item, a.restore_comp)
    comp = item.AddFusionComp()
    after = comp_names(item)
    created = next((n for n in after if n not in before), None)
    try:
        if not comp:
            raise RuntimeError("fusion_comp_create_failed")
        if created is None or len(after) != len(before) + 1:
            raise RuntimeError("fusion_comp_new_name_unknown")
        source = comp.FindToolByID("MediaIn")
        sink = comp.FindToolByID("MediaOut")
        if not source or not sink:
            raise RuntimeError("fusion_media_in_out_missing")
        # Structure only; never hold Composition.Lock across value writes (they would not render).
        tool = comp.AddTool(a.tool)
        if not tool:
            raise RuntimeError("fusion_node_create_failed")
        values = (
            {"Amount": a.amount}
            if a.tool == "Sharpen"
            else {"XSize": a.kernel_size, "Gain": a.gain, "Threshold": a.threshold}
        )
        for key, value in values.items():
            set_checked_input(tool, key, value)
        connect_fusion_input(tool, "Input", source)
        mask_info = None
        if a.mask is not None:
            mask = comp.AddTool("RectangleMask")
            if not mask:
                raise RuntimeError("fusion_mask_create_failed")
            mask_values = {
                "Center": {1: a.mask.center_x, 2: a.mask.center_y},
                "Width": a.mask.width,
                "Height": a.mask.height,
                "SoftEdge": a.mask.soft_edge,
                "Invert": 1 if a.mask.invert else 0,
            }
            for key, value in mask_values.items():
                set_checked_input(mask, key, value)
            connect_fusion_input(tool, "EffectMask", mask)
            mask_info = a.mask.model_dump()
        connect_fusion_input(sink, "Input", tool)
    except Exception as exc:
        problems = rollback_comp(item, created, before, previous)
        if problems:
            raise RuntimeError(
                "sharpen_failed_cleanup_incomplete:"
                + ",".join(problems)
                + " comp="
                + str(created)
                + " cause="
                + str(exc)[:200]
            ) from exc
        raise RuntimeError("sharpen_failed_rolled_back:" + str(exc)[:300]) from exc
    return {
        "new_composition": True,
        "composition": created,
        "replaces_active": previous,
        "kept_compositions": before,
        "tool": a.tool,
        "inputs": values,
        "mask": mask_info,
        "warning": "New comp is now the active one and does not contain nodes from earlier comps "
        "(for example color nodes). Fusion readback does not prove rendering; verify with "
        "inspect_resolve domain=frame. Undo with fusion_comp activate/delete.",
    }


def apply_fusion_comp(editor, t, a):
    item = editor.clip(t, a.clip_id)
    names = comp_names(item)
    if a.action == "list":
        return {
            "comps": names,
            "count": len(names),
            "active": None,
            "active_note": "Resolve exposes no active-comp read; the last comp added is "
            "normally the active one unless another was activated.",
        }
    if a.name not in names:
        raise ValueError("comp_not_found:" + a.name)
    if a.action == "activate":
        loaded = strict_method(item, "LoadFusionCompByName")(a.name)
        if not loaded:
            raise RuntimeError("comp_activate_failed")
        try:
            attrs = loaded.GetAttrs() or {}
            reported = attrs.get("COMPS_Name")
        except Exception:  # noqa: BLE001
            reported = None
        if isinstance(reported, str) and reported and reported != a.name:
            raise RuntimeError("comp_activate_readback_mismatch:" + reported)
        if comp_names(item) != names:
            raise RuntimeError("comp_list_changed_unexpectedly")
        return {"activated": a.name, "comps": names, "comp_name_confirmed": reported == a.name}
    # delete
    remaining = [n for n in names if n != a.name]
    if not remaining:
        raise ValueError("refuse_to_delete_last_comp")
    if a.activate_after is not None:
        if a.activate_after not in remaining:
            raise ValueError("activate_after_not_found:" + a.activate_after)
        if not strict_method(item, "LoadFusionCompByName")(a.activate_after):
            raise RuntimeError("comp_activate_failed")
    ok(strict_method(item, "DeleteFusionCompByName")(a.name))
    left = comp_names(item)
    if a.name in left or sorted(left) != sorted(remaining):
        raise RuntimeError("comp_delete_readback_mismatch_inspect_no_retry")
    return {
        "deleted": a.name,
        "comps": left,
        "activated_before_delete": a.activate_after,
        "working_copy_only": True,
    }


def apply_grade(editor, t, a, plan):
    targets = find_clips(editor, t, a.clip_ids)
    version = "GBD_" + plan.command_id
    done = []
    path = None if a.action == "copy" else str(editor.policy.checked_path(a.path))
    source = editor.clip(t, a.source_clip_id) if a.action == "copy" else None
    for item in targets:
        # Previous grade stays in its own color version; the new grade goes in a fresh one.
        ok(item.AddVersion(version, 0))
        ok(item.LoadVersionByName(version, 0))
        if a.action == "drx":
            graph = item.GetNodeGraph()
            ok(graph.ApplyGradeFromDRX(path, a.grade_mode))
            nodes = item.GetNodeGraph().GetNumNodes()
            if not isinstance(nodes, int) or nodes < 1:
                raise RuntimeError("drx_readback_no_nodes_inspect_no_retry")
        done.append(str(item.GetUniqueId()))
    if a.action == "copy":
        ok(source.CopyGrades(targets))
    return {"graded": done, "color_version": version, "action": a.action}


def apply_normalize(editor, t, a):
    items = find_clips(editor, t, a.clip_ids)
    before = {str(i.GetUniqueId()): (i.GetProperties() or {}).get("AudioVolume") for i in items}
    options = {"normalizationMode": a.mode}
    if a.target_level is not None:
        options["targetLevel"] = a.target_level
    if a.target_loudness is not None:
        options["targetLoudness"] = a.target_loudness
    constant = (
        "NORMALIZE_AUDIO_SET_LEVEL_RELATIVE"
        if a.level_mode == "relative"
        else "NORMALIZE_AUDIO_SET_LEVEL_INDEPENDENT"
    )
    options["setLevelMode"] = getattr(editor.resolve, constant)
    ok(t.NormalizeAudioLevel(items, options))
    after = {str(i.GetUniqueId()): (i.GetProperties() or {}).get("AudioVolume") for i in items}
    return {"volume_db_before": before, "volume_db_after": after, "experimental": True}
