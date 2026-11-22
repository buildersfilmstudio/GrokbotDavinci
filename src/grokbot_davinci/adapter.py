"""Only documented read methods on the current Resolve project; no file access.

Import the SDK installed by Blackmagic via its documented PYTHONPATH configuration.
No project is loaded, switched, saved or mutated. No media paths or metadata returned.
"""


class ResolveAdapter:
    def __init__(self, resolve):
        self.resolve = resolve

    @classmethod
    def connect(cls):
        import DaVinciResolveScript

        resolve = DaVinciResolveScript.scriptapp("Resolve")
        if resolve is None:
            raise RuntimeError("resolve_unavailable")
        return cls(resolve)

    @staticmethod
    def text(value):
        return str(value or "")[:256]

    def execute(self, operation):
        r = self.resolve
        if operation == "version":
            return dict(
                product=self.text(r.GetProductName()),
                version=self.text(r.GetVersionString()),
            )
        if operation not in ("project", "timeline", "media"):
            raise ValueError("unsupported_operation")
        project = r.GetProjectManager().GetCurrentProject()
        if not project:
            return dict(available=False)
        if operation == "project":
            return dict(
                available=True,
                name=self.text(project.GetName()),
                timeline_count=project.GetTimelineCount(),
            )
        if operation == "timeline":
            timeline = project.GetCurrentTimeline()
            if not timeline:
                return dict(available=False)
            return dict(
                available=True,
                name=self.text(timeline.GetName()),
                start_frame=timeline.GetStartFrame(),
                end_frame=timeline.GetEndFrame(),
                video_tracks=timeline.GetTrackCount("video"),
                audio_tracks=timeline.GetTrackCount("audio"),
            )
        folder = project.GetMediaPool().GetCurrentFolder()
        clips = folder.GetClipList() or []
        return dict(
            bin=self.text(folder.GetName()),
            total=len(clips),
            truncated=len(clips) > 100,
            clips=[dict(name=self.text(c.GetName())) for c in clips[:100]],
        )

    # The relay refuses results over 32768 bytes; stay safely below and page honestly.
    RESULT_BUDGET = 30000

    def cap_size(self, out):
        import json

        def size():
            return len(json.dumps(out, separators=(",", ":")))

        while size() > self.RESULT_BUDGET:
            lists = [(len(t["clips"]), t, "clips") for t in out["tracks"]]
            lists.append((len(out["media"]), out, "media"))
            count, owner, key = max(lists, key=lambda row: row[0])
            if count <= 1:
                break
            keep = max(1, count * 3 // 4)
            owner[key] = owner[key][:keep]
            if key == "clips":
                owner["next_offset"] = owner["offset"] + keep
                owner["truncated"] = True
            else:
                owner["media_next_offset"] = owner["media_offset"] + keep
        return out

    def bins(self, p, request):
        from .editor import bin_at, bin_children, walk_bins, uid

        pool = p.GetMediaPool()
        root = pool.GetRootFolder()
        current = pool.GetCurrentFolder()
        current_path = None
        out = {"project_id": uid(p)}
        listed, truncated = [], False
        for path, folder in walk_bins(root):
            if current is not None and uid(folder) == uid(current):
                current_path = list(path)
            if len(listed) >= 150:
                truncated = True
                continue
            listed.append(
                {
                    "path": list(path),
                    "id": uid(folder),
                    "items": len(folder.GetClipList() or []),
                    "bins": len(bin_children(folder)),
                }
            )
        out.update(
            root_name=self.text(root.GetName()),
            current_bin_path=current_path,
            bins=listed,
            bins_truncated=truncated,
        )
        if request.bin_path is not None:
            folder = bin_at(root, request.bin_path)
            items = folder.GetClipList() or []
            chunk = items[request.offset : request.offset + request.limit]
            nxt = request.offset + request.limit
            out["listing"] = {
                "path": list(request.bin_path),
                "total": len(items),
                "offset": request.offset,
                "next_offset": nxt if nxt < len(items) else None,
                "items": [
                    {
                        "id": str(c.GetMediaId()),
                        "name": self.text(c.GetName()),
                        "type": self.text(c.GetClipProperty("Type")),
                    }
                    for c in chunk
                ],
            }
        return self.cap_size_bins(out)

    def cap_generic(self, out):
        """Trim the largest list/dict values until the result fits the relay cap."""
        import json

        def size():
            return len(json.dumps(out, separators=(",", ":")))

        for key in ("markers", "properties", "effects", "fusion_comps", "linked_items"):
            if size() <= self.RESULT_BUDGET:
                break
            out[key] = "omitted_for_size"
        return out

    def cap_size_bins(self, out):
        import json

        while len(json.dumps(out, separators=(",", ":"))) > self.RESULT_BUDGET:
            listing = out.get("listing")
            if listing and len(listing["items"]) > 1:
                keep = max(1, len(listing["items"]) * 3 // 4)
                listing["items"] = listing["items"][:keep]
                listing["next_offset"] = listing["offset"] + keep
            elif len(out["bins"]) > 1:
                out["bins"] = out["bins"][: max(1, len(out["bins"]) * 3 // 4)]
                out["bins_truncated"] = True
            else:
                break
        return out

    def inspect(self, payload):
        from .protocol import Inspection
        from .editor import uid, Editor

        request = Inspection.model_validate(payload)
        r = self.resolve
        p = r.GetProjectManager().GetCurrentProject()
        if request.domain == "capabilities":
            return {
                "version": self.text(r.GetVersionString()),
                "read_domains": [
                    "inventory",
                    "audio",
                    "fusion",
                    "render",
                    "bins",
                    "api_probe",
                    "effects",
                    "item",
                    "grade",
                    "frame",
                    "thumbnails",
                ],
                "edit_kinds": [
                    "copy_timeline",
                    "copy_project",
                    "relink_media",
                    "track",
                    "append_clip",
                    "transform",
                    "marker",
                    "title",
                    "import_media",
                    "voice_isolation",
                    "fairlight_preset",
                    "cdl",
                    "lut",
                    "fusion_build",
                    "queue_render",
                    "start_render",
                    "bin",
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
                ],
                "minimum_versions": {
                    "voice_isolation": "20.1",
                    "fairlight_preset": "20.2.2",
                    "fades": "21.1",
                    "audio": "21.1",
                    "transition": "21.1",
                    "speed": "21.1",
                    "clip_props": "21.1",
                    "effect": "21.1.2",
                    "trim": "21.1.2",
                    "move": "21.1.2",
                    "normalize": "21.1 (experimental)",
                    "frame/thumbnails/item/grade reads": "21.1.2 (cdl: 21.2)",
                },
                "note": "Availability is checked again at execution; this is not GUI parity or a live feature test.",
            }
        if not p:
            return {"available": False}
        if request.domain == "bins":
            return self.bins(p, request)
        t = p.GetCurrentTimeline()
        if request.domain in ("api_probe", "effects"):
            from . import inspect_ext

            return getattr(inspect_ext, request.domain)(self, p, t, request)
        if request.domain == "render":
            return {
                "formats": p.GetRenderFormats(),
                "rendering": p.IsRenderingInProgress(),
                "codecs": {
                    fmt: p.GetRenderCodecs(fmt) for fmt in ("mov", "mp4", "wav")
                },
            }
        if not t:
            return {"available": False, "project_id": uid(p)}
        if request.domain in ("item", "grade", "frame", "thumbnails"):
            from . import inspect_ext

            return getattr(inspect_ext, request.domain)(self, p, t, request)
        if request.domain == "inventory":
            def page(items, offset, limit):
                chunk = items[offset : offset + limit]
                nxt = offset + limit if offset + limit < len(items) else None
                return chunk, len(items), nxt

            def clip_row(c):
                row = {
                    "id": uid(c),
                    "name": self.text(c.GetName()),
                    "start": c.GetStart(),
                    "end": c.GetEnd(),
                }
                # Only disabled clips carry the flag, to keep pages small.
                if getattr(c, "GetClipEnabled", lambda: True)() is False:
                    row["disabled"] = True
                return row

            def track_state(kind, index):
                state = {}
                for key, name in (("enabled", "GetIsTrackEnabled"), ("locked", "GetIsTrackLocked")):
                    value = getattr(t, name, lambda *_: None)(kind, index)
                    if isinstance(value, bool):
                        state[key] = value
                return state

            tracks = []
            if request.track_type is not None:
                selected = []
                if request.track_index <= t.GetTrackCount(request.track_type):
                    selected = [(request.track_type, request.track_index)]
                else:
                    raise ValueError("track_not_found")
                offset, limit = request.offset, request.limit
            else:
                selected = [
                    (kind, index)
                    for kind in ("video", "audio")
                    for index in range(1, min(t.GetTrackCount(kind), 16) + 1)
                ]
                offset, limit = 0, 50
            for kind, index in selected:
                items = t.GetItemListInTrack(kind, index) or []
                chunk, total, nxt = page(items, offset, limit)
                tracks.append(
                    {
                        "type": kind,
                        "index": index,
                        "name": self.text(t.GetTrackName(kind, index)),
                        **track_state(kind, index),
                        "clips": [clip_row(c) for c in chunk],
                        "total": total,
                        "offset": offset,
                        "next_offset": nxt,
                        "truncated": nxt is not None,
                    }
                )
            media = p.GetMediaPool().GetCurrentFolder().GetClipList() or []
            mchunk, mtotal, mnext = page(
                media, request.media_offset, request.media_limit
            )
            out = {
                "project_id": uid(p),
                "timeline_id": uid(t),
                "tracks": tracks,
                "media": [
                    {"id": str(c.GetMediaId()), "name": self.text(c.GetName())}
                    for c in mchunk
                ],
                "media_total": mtotal,
                "media_offset": request.media_offset,
                "media_next_offset": mnext,
                "limits": "default: 16 tracks/type, 50 clips/track; page one track with track_type/track_index/offset/limit (<=200); media_offset/media_limit (<=200); output size capped",
            }
            return self.cap_size(out)
        if request.domain == "audio":
            states = []
            voice = getattr(t, "GetVoiceIsolationState", None)
            for index in range(1, min(t.GetTrackCount("audio"), 32) + 1):
                states.append(
                    {
                        "index": index,
                        "name": self.text(t.GetTrackName("audio", index)),
                        "enabled": t.GetIsTrackEnabled("audio", index),
                        "voice_isolation": voice(index)
                        if callable(voice)
                        else {"unsupported": True},
                    }
                )
            presets = getattr(r, "GetFairlightPresets", None)
            return {
                "tracks": states,
                "fairlight_presets": list(presets() or [])[:100]
                if callable(presets)
                else [],
                "unsupported": "Individual faders/pan/EQ/FairlightFX automation not exposed by this connector/API.",
            }
        if not request.clip_id:
            raise ValueError("clip_id required for Fusion inspection")
        clip = Editor.clip(t, request.clip_id)
        count = clip.GetFusionCompCount()
        names = clip.GetFusionCompNameList() if hasattr(clip, "GetFusionCompNameList") else None
        comps = []
        for index in range(1, min(count, 8) + 1):
            comp = clip.GetFusionCompByIndex(index)
            nodes = comp.GetToolList(False) or {}
            comps.append(
                {
                    "index": index,
                    "nodes": [
                        {
                            "name": self.text(n.GetAttrs().get("TOOLS_Name")),
                            "tool": self.text(n.GetAttrs().get("TOOLS_RegID")),
                        }
                        for n in list(nodes.values())[:100]
                    ],
                }
            )
        return {
            "compositions": comps,
            "comp_names": [self.text(n) for n in names] if isinstance(names, (list, tuple)) else None,
            "comp_count": count,
            "active_comp": None,
            "active_comp_note": "Resolve exposes no active-comp read. A comp created by "
            "AddFusionComp (or the sharpen/fusion_build edits) becomes active; "
            "fusion_comp activate sets it explicitly.",
            "truncated": count > 8,
        }
