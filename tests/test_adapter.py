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
