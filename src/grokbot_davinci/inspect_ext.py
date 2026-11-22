"""Read-only inspection added in 0.9.0: api_probe, effects, item, grade, frame, thumbnails."""

import json

IMAGE_BUDGET = 22000  # base64 characters; the relay refuses results over 32768 bytes

PROBE = {
    "resolve": ["GetEffectsList", "GetVersion", "GetProjectManager"],
    "project": ["GetCurrentTimeline", "GetMediaPool", "GetTimelineByIndex"],
    "timeline": [
        "ExportFrame",
        "ExportThumbnails",
        "MoveItems",
        "DeleteClips",
        "DeleteGaps",
        "NormalizeAudioLevel",
        "GetNormalizeAudioModes",
        "GetIsTrackEnabled",
        "GetIsTrackLocked",
        "GetItemListInTrack",
    ],
    "item": [
        "GetType",
        "GetProperties",
        "SetProperties",
        "GetFades",
        "SetFades",
        "GetSpeed",
        "SetSpeed",
        "AddTransition",
        "AddEffect",
        "GetEffects",
        "DeleteEffects",
        "SetLeftOffset",
        "SetRightOffset",
        "GetLeftOffset",
        "GetRightOffset",
        "SetPosition",
        "GetPosition",
        "GetCDL",
        "SetCDL",
        "ExportFrame",
        "ExportThumbnails",
        "SetClipEnabled",
        "GetClipEnabled",
        "SetClipColor",
        "ClearClipColor",
        "GetClipColor",
        "AddFlag",
        "GetFlagList",
        "SetName",
        "CopyGrades",
        "GetNodeGraph",
        "AddFusionComp",
        "AnalyzeAudioLevels",
        "CopyAttributes",
        "ExportLUT",
    ],
    "graph": [
        "GetNumNodes",
        "GetNodeLabel",
        "GetNodeEnabled",
        "ApplyGradeFromDRX",
        "GetToolsInNode",
        "GetLUT",
    ],
}


def jsonable(value, depth=0):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if depth > 4:
        return str(value)[:80]
    if isinstance(value, dict):
        return {str(k)[:64]: jsonable(v, depth + 1) for k, v in list(value.items())[:64]}
    if isinstance(value, (list, tuple)):
        return [jsonable(v, depth + 1) for v in list(value)[:64]]
    return str(value)[:80]


def safe(function, *args):
    try:
        return jsonable(function(*args))
    except Exception as exc:  # noqa: BLE001 - optional reads report instead of failing
        return {"error": type(exc).__name__ + ":" + str(exc)[:120]}


def names_of(obj):
    try:
        return {n for n in dir(obj) if isinstance(n, str)}
    except Exception:  # noqa: BLE001
        return None


def first_item(t):
    for kind in ("video", "audio"):
        for index in range(1, min(t.GetTrackCount(kind), 16) + 1):
            items = t.GetItemListInTrack(kind, index) or []
            if items:
                return items[0]
    return None


def api_probe(adapter, p, t, request):
    from .editor import Editor

    r = adapter.resolve
    item = Editor.clip(t, request.clip_id) if request.clip_id and t else None
    item = item or (first_item(t) if t else None)
    graph = None
    if item is not None:
        try:
            graph = item.GetNodeGraph()
        except Exception:  # noqa: BLE001
            graph = None
    targets = {"resolve": r, "project": p, "timeline": t, "item": item, "graph": graph}
    report, informative = {}, {}
    for label, names in PROBE.items():
        obj = targets[label]
        if obj is None:
            report[label] = {"present": [], "missing": [], "skipped": "no object available"}
            continue
        listed = names_of(obj)
        informative[label] = bool(listed and any(n.startswith("Get") for n in listed))
        if not informative[label]:
            report[label] = {
                "present": [n for n in names if callable(getattr(obj, n, None))],
                "missing": [],
                "note": "dir() is not informative on this object; callable check only",
            }
            continue
        report[label] = {
            "present": [n for n in names if n in listed],
            "missing": [n for n in names if n not in listed],
        }
    return {
        "version": adapter.text(r.GetVersionString()),
        "dir_informative": informative,
        "probe": report,
        "note": "dir() membership of the live Resolve objects; edit kinds refuse to run when their methods are missing.",
    }


def effects(adapter, p, t, request):
    listing = adapter.resolve.GetEffectsList(request.media_type) or []
    query = (request.query or "").lower()
    rows = [
        {"category": e.get("category"), "id": e.get("id"), "name": e.get("name")}
        for e in listing
        if isinstance(e, dict)
        and (not query or query in json.dumps(e, default=str).lower())
    ]
    chunk = rows[request.offset : request.offset + request.limit]
    nxt = request.offset + request.limit
    out = {
        "media_type": request.media_type,
        "total": len(rows),
        "offset": request.offset,
        "next_offset": nxt if nxt < len(rows) else None,
        "effects": chunk,
    }
    while len(json.dumps(out)) > adapter.RESULT_BUDGET and len(out["effects"]) > 1:
        keep = max(1, len(out["effects"]) * 3 // 4)
        out["effects"] = out["effects"][:keep]
        out["next_offset"] = request.offset + keep
    return out


def item(adapter, p, t, request):
    from .editor import Editor, uid

    clip = Editor.clip(t, request.clip_id)
    def g(name, *args):
        function = getattr(clip, name, None)
        if not callable(function):
            return {"error": "unsupported_api:" + name}
        return safe(function, *args)

    out = {
        "id": uid(clip),
        "name": adapter.text(clip.GetName()),
        "type": g("GetType"),
        "start": clip.GetStart(),
        "end": clip.GetEnd(),
        "duration": clip.GetDuration(),
        "left_offset": g("GetLeftOffset"),
        "right_offset": g("GetRightOffset"),
        "track": g("GetTrackTypeAndIndex"),
        "enabled": g("GetClipEnabled"),
        "clip_color": g("GetClipColor"),
        "flags": g("GetFlagList"),
        "fades": g("GetFades"),
        "speed": g("GetSpeed"),
        "properties": g("GetProperties"),
        "markers": g("GetMarkers"),
        "fusion_comps": g("GetFusionCompNameList"),
    }
    effects_by_cat = {}
    for category in ("fusion", "ofx", "audio"):
        try:
            found = clip.GetEffects(category) or []
            effects_by_cat[category] = [safe(e.GetInfo) for e in found[:32]]
        except Exception as exc:  # noqa: BLE001
            effects_by_cat[category] = {"error": type(exc).__name__}
    out["effects"] = effects_by_cat
    out["linked_items"] = [
        str(i.GetUniqueId()) for i in (safe_list(clip, "GetLinkedItems")[:8])
    ]
    return adapter.cap_generic(out)


def safe_list(clip, name):
    try:
        return list(getattr(clip, name)() or [])
    except Exception:  # noqa: BLE001
        return []


def grade(adapter, p, t, request):
    from .editor import Editor, uid

    clip = Editor.clip(t, request.clip_id)
    graph = clip.GetNodeGraph()
    count = graph.GetNumNodes() if graph else 0
    nodes = []
    for index in range(1, min(int(count or 0), 24) + 1):
        nodes.append(
            {
                "index": index,
                "label": safe(graph.GetNodeLabel, index),
                "enabled": safe(graph.GetNodeEnabled, index),
                "tools": safe(graph.GetToolsInNode, index),
                "lut": safe(graph.GetLUT, index),
                "cdl": safe(clip.GetCDL, index),
            }
        )
    return {
        "id": uid(clip),
        "name": adapter.text(clip.GetName()),
        "node_count": count,
        "current_version": safe(clip.GetCurrentVersion),
        "local_versions": safe(clip.GetVersionNameList, 0),
        "remote_versions": safe(clip.GetVersionNameList, 1),
        "nodes": nodes,
        "note": "cdl is the ASC CDL equivalent of each node's primaries (Resolve 21.2 GetCDL).",
    }


def image(export, frame, request):
    """Call an ExportFrame-style function and shrink until the base64 fits the relay cap."""
    dimension, quality = request.max_dimension, request.quality
    for _ in range(6):
        options = {
            "outputType": "encodedString",
            "encodedImageFormat": "jpg",
            "maxDimension": int(dimension),
            "quality": int(quality),
        }
        if request.roi:
            options.update(
                roiX=request.roi[0],
                roiY=request.roi[1],
                roiWidth=request.roi[2],
                roiHeight=request.roi[3],
            )
        result = export(frame, options)
        if not isinstance(result, dict) or result.get("success") is not True:
            raise RuntimeError(
                "export_failed:" + str((result or {}).get("error") if isinstance(result, dict) else result)[:200]
            )
        data = result.get("data")
        if not isinstance(data, str) or not data:
            raise RuntimeError("export_returned_no_data")
        if len(data) <= IMAGE_BUDGET:
            return {
                "format": "jpg",
                "encoding": "base64",
                "width": result.get("width"),
                "height": result.get("height"),
                "max_dimension": int(dimension),
                "quality": int(quality),
                "base64_chars": len(data),
                "data": data,
            }
        dimension, quality = max(64, dimension * 0.7), max(20, quality * 0.8)
    raise ValueError("image_too_large_lower_max_dimension_or_quality")


def frame(adapter, p, t, request):
    from .editor import Editor, uid

    if request.clip_id:
        clip = Editor.clip(t, request.clip_id)
        out = image(clip.ExportFrame, request.frame, request)
        out.update(clip_id=uid(clip), frame_offset_in_clip=request.frame)
    else:
        out = image(t.ExportFrame, request.frame, request)
        out.update(timeline_frame_offset=request.frame)
    return out


def thumbnails(adapter, p, t, request):
    from .editor import Editor, uid

    frames = list(request.frames)
    if request.clip_id:
        clip = Editor.clip(t, request.clip_id)
        exporter, extra = clip.ExportThumbnails, {"clip_id": uid(clip)}
    else:
        exporter, extra = t.ExportThumbnails, {}
    out = image(exporter, frames, request)
    out.update(frames=frames, **extra)
    return out
