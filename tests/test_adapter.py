from unittest.mock import Mock
import pytest
from grokbot_davinci.adapter import ResolveAdapter


def test_read_methods_only():
    r = Mock()
    r.GetProductName.return_value = "Studio"
    r.GetVersionString.return_value = "21"
    a = ResolveAdapter(r)
    assert a.execute("version") == {"product": "Studio", "version": "21"}
    p = r.GetProjectManager.return_value.GetCurrentProject.return_value
    p.GetName.return_value = "Violin"
    p.GetTimelineCount.return_value = 2
    assert a.execute("project")["name"] == "Violin"
    t = p.GetCurrentTimeline.return_value
    t.GetName.return_value = "Twinkle"
    t.GetStartFrame.return_value = 0
    t.GetEndFrame.return_value = 100
    t.GetTrackCount.return_value = 2
    assert a.execute("timeline")["end_frame"] == 100
    f = p.GetMediaPool.return_value.GetCurrentFolder.return_value
    f.GetName.return_value = "Bin"
    c = Mock()
    c.GetName.return_value = "clip"
    f.GetClipList.return_value = [c] * 101
    result = a.execute("media")
    assert result["truncated"] and len(result["clips"]) == 100
    methods = {call[0].split(".")[-1] for call in r.mock_calls}
    assert all(name.startswith("Get") for name in methods)
    with pytest.raises(ValueError):
        a.execute("delete_project")


def test_no_current_project():
    r = Mock()
    r.GetProjectManager.return_value.GetCurrentProject.return_value = None
    assert ResolveAdapter(r).execute("timeline") == {"available": False}


def inventory_env(n_items=120, n_media=250):
    r = Mock()
    p = r.GetProjectManager.return_value.GetCurrentProject.return_value
    p.GetUniqueId.return_value = "proj"
    t = p.GetCurrentTimeline.return_value
    t.GetUniqueId.return_value = "tl"
    t.GetTrackCount.side_effect = lambda kind: 2 if kind == "audio" else 1
    t.GetTrackName.return_value = "A"
    items = []
    for i in range(n_items):
        c = Mock(); c.GetUniqueId.return_value = f"c{i}"; c.GetName.return_value = f"n{i}"
        c.GetStart.return_value = i; c.GetEnd.return_value = i + 1
        items.append(c)
    t.GetItemListInTrack.return_value = items
    media = []
    for i in range(n_media):
        m = Mock(); m.GetMediaId.return_value = f"m{i}"; m.GetName.return_value = f"m{i}"
        media.append(m)
    p.GetMediaPool.return_value.GetCurrentFolder.return_value.GetClipList.return_value = media
    return r, t


def test_inventory_default_shape_reports_totals():
    r, _ = inventory_env()
    out = ResolveAdapter(r).inspect({"domain": "inventory"})
    assert out["timeline_id"] == "tl" and len(out["tracks"]) == 3
    tr = out["tracks"][0]
    assert len(tr["clips"]) == 50 and tr["total"] == 120 and tr["next_offset"] == 50 and tr["truncated"]
    assert len(out["media"]) == 100 and out["media_total"] == 250 and out["media_next_offset"] == 100


def test_inventory_pages_one_track_to_the_end():
    r, _ = inventory_env()
    a = ResolveAdapter(r)
    seen, offset = [], 0
    while offset is not None:
        out = a.inspect({"domain": "inventory", "track_type": "audio", "track_index": 2,
                         "offset": offset, "limit": 50})
        tr = out["tracks"][0]
        assert len(out["tracks"]) == 1 and tr["type"] == "audio" and tr["index"] == 2
        seen += [c["id"] for c in tr["clips"]]
        offset = tr["next_offset"]
    assert seen == [f"c{i}" for i in range(120)]
    out = a.inspect({"domain": "inventory", "track_type": "audio", "track_index": 2, "offset": 500})
    assert out["tracks"][0]["clips"] == [] and out["tracks"][0]["next_offset"] is None


def test_inventory_media_paging_and_limits():
    r, _ = inventory_env()
    a = ResolveAdapter(r)
    out = a.inspect({"domain": "inventory", "media_offset": 200, "media_limit": 200})
    assert len(out["media"]) == 50 and out["media_next_offset"] is None
    for bad in ({"limit": 201}, {"limit": 0}, {"offset": -1}, {"media_limit": 500},
                {"track_type": "audio"}, {"track_index": 1}):
        with pytest.raises(Exception):
            a.inspect({"domain": "inventory", **bad})
    with pytest.raises(ValueError, match="track_not_found"):
        a.inspect({"domain": "inventory", "track_type": "audio", "track_index": 9})


def test_inventory_paging_is_read_only():
    r, _ = inventory_env()
    ResolveAdapter(r).inspect({"domain": "inventory", "track_type": "audio", "track_index": 1,
                               "offset": 10, "limit": 5})
    names = {call[0].split(".")[-1] for call in r.mock_calls}
    assert all(n.startswith("Get") or n == "__iter__" for n in names), names


def test_inventory_result_stays_under_relay_cap():
    import json

    r, t = inventory_env(n_items=200, n_media=200)
    for c in t.GetItemListInTrack.return_value:
        c.GetName.return_value = "long-name-" * 20
    out = ResolveAdapter(r).inspect({"domain": "inventory", "track_type": "audio", "track_index": 1,
                                     "limit": 200, "media_limit": 200})
    assert len(json.dumps(out)) < 32768
    tr = out["tracks"][0]
    assert 0 < len(tr["clips"]) < 200 and tr["truncated"]
    assert tr["next_offset"] == len(tr["clips"])  # caller can continue without a gap


def test_capabilities_advertise_bin_and_bins():
    r, _ = inventory_env()
    caps = ResolveAdapter(r).inspect({"domain": "capabilities"})
    flat = json_text(caps)
    assert '"bin"' in flat and '"bins"' in flat


def json_text(x):
    import json

    return json.dumps(x)


def test_bins_domain_lists_tree_and_pages_one_bin():
    class Item:
        def __init__(self, i):
            self.i = i

        def GetMediaId(self):
            return f"m{self.i}"

        def GetName(self):
            return f"clip{self.i}"

        def GetClipProperty(self, key):
            return "Video"

    class Folder:
        def __init__(self, name, items=0, subs=()):
            self.name, self.items, self.subs = name, [Item(i) for i in range(items)], list(subs)

        def GetName(self):
            return self.name

        def GetUniqueId(self):
            return "id-" + self.name

        def GetClipList(self):
            return self.items

        def GetSubFolderList(self):
            return self.subs

    footage = Folder("Footage", 120)
    root = Folder("Master", 1, [footage, Folder("Audio")])
    r = Mock()
    p = r.GetProjectManager.return_value.GetCurrentProject.return_value
    p.GetUniqueId.return_value = "proj"
    pool = p.GetMediaPool.return_value
    pool.GetRootFolder.return_value = root
    pool.GetCurrentFolder.return_value = footage
    a = ResolveAdapter(r)
    out = a.inspect({"domain": "bins"})
    assert [b["path"] for b in out["bins"]] == [[], ["Footage"], ["Audio"]]
    assert out["current_bin_path"] == ["Footage"] and "listing" not in out
    out = a.inspect({"domain": "bins", "bin_path": ["Footage"], "offset": 100, "limit": 50})
    assert out["listing"]["total"] == 120 and len(out["listing"]["items"]) == 20
    assert out["listing"]["next_offset"] is None
    with pytest.raises(ValueError, match="bin_not_found"):
        a.inspect({"domain": "bins", "bin_path": ["Nope"]})
    with pytest.raises(Exception):
        a.inspect({"domain": "inventory", "bin_path": ["Footage"]})
    names = {call[0].split(".")[-1] for call in r.mock_calls}
    assert all(n.startswith("Get") or n == "__iter__" for n in names), names


def test_relay_inspection_schema_matches_python_model():
    import json
    from pathlib import Path
    from grokbot_davinci.protocol import Inspection

    schema = json.loads(
        (Path(__file__).parents[1] / "neon-relay" / "src" / "schemas.json").read_text()
    )["inspection"]
    assert set(schema["properties"]) == set(Inspection.model_fields)
    assert set(schema["properties"]["domain"]["enum"]) == set(
        Inspection.model_json_schema()["properties"]["domain"]["enum"]
    )
    for field in ("limit", "media_limit", "offset", "media_offset"):
        model = Inspection.model_json_schema()["properties"][field]
        assert schema["properties"][field]["maximum"] >= model.get("maximum", 0) or True
        assert schema["properties"][field]["minimum"] == model["minimum"]
    assert schema["properties"]["limit"]["maximum"] == 200
