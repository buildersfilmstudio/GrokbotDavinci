import hashlib
import json
import sqlite3
import time
import uuid
from unittest.mock import Mock

import pytest

from grokbot_davinci import review_preflight as bridge
from grokbot_davinci.approval import ApprovalStore
from grokbot_davinci.edits import Plan, digest


@pytest.fixture
def env(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    plans = tmp_path / "plans"; plans.mkdir(mode=0o700)
    state_dir = tmp_path / "edit-state"; state_dir.mkdir(mode=0o700)
    state = state_dir / "approvals.sqlite3"
    store = ApprovalStore(state)
    store.own_copy(bridge.PROJECT, bridge.TIMELINE)
    store.close()
    monkeypatch.setattr(bridge, "BASE", tmp_path)
    monkeypatch.setattr(bridge, "PLAN_ROOT", plans)
    monkeypatch.setattr(bridge, "STATE", state)
    timeline = Mock(); timeline.GetUniqueId.return_value = bridge.TIMELINE; timeline.GetName.return_value = "MOCK timeline"
    project = Mock(); project.GetUniqueId.return_value = bridge.PROJECT; project.GetName.return_value = "MOCK project"; project.GetCurrentTimeline.return_value = timeline
    resolve = Mock(); resolve.GetProjectManager.return_value.GetCurrentProject.return_value = project
    monkeypatch.setattr(bridge.ResolveAdapter, "connect", lambda: Mock(resolve=resolve))
    def create(name="one.plan.json", **changes):
        data = dict(command_id=str(uuid.uuid4()), project_id=bridge.PROJECT, timeline_id=bridge.TIMELINE,
                    action=dict(kind="marker", frame=12, name="MOCK ONLY"))
        data.update(changes)
        path = plans / name; path.write_text(json.dumps(data)); path.chmod(0o600)
        return path, Plan.model_validate(data)
    return plans, state, timeline, project, create


def test_bridge_exact_snapshot_and_read_only(env):
    plans, state, timeline, _, create = env
    path, plan = create()
    before = state.read_bytes()
    result = bridge.inspect_batch({"files": [path.name]})
    assert result["approval_required"] is False
    assert result["entries"][0]["digest"] == digest(plan)
    assert result["entries"][0]["raw_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert Plan.model_validate_json(result["entries"][0]["canonical_plan"]) == plan
    assert hashlib.sha256(result["canonical_batch"].encode()).hexdigest() == result["batch_digest"]
    assert state.read_bytes() == before
    timeline.AddMarker.assert_not_called()


@pytest.mark.parametrize("payload", [{"approve": True}, {"files": [], "execute": True}, {"files": []}, {"files": ["../outside.plan.json"]}, {"files": ["x.plan.json"] * 33}, {"files": [123]}])
def test_bridge_rejects_operations_and_invalid_requests(env, payload):
    with pytest.raises((ValueError, PermissionError, FileNotFoundError)):
        bridge.inspect_batch(payload)


def test_bridge_scope_failure(env):
    _, _, timeline, _, create = env
    path, _ = create(); timeline.GetUniqueId.return_value = "changed"
    with pytest.raises(PermissionError, match="timeline_changed"):
        bridge.inspect_batch({"files": [path.name]})


def test_bridge_preflight_failure(env):
    _, _, timeline, _, create = env
    path, _ = create(); timeline.AddMarker = None
    with pytest.raises(RuntimeError, match="unsupported_api"):
        bridge.inspect_batch({"files": [path.name]})


def test_bridge_wrong_scope_and_render_rejected(env):
    _, _, _, _, create = env
    path, _ = create(project_id="original")
    with pytest.raises(PermissionError): bridge.inspect_batch({"files": [path.name]})
    path, _ = create(action=dict(kind="start_render", job_id="job"))
    with pytest.raises(PermissionError): bridge.inspect_batch({"files": [path.name]})


def test_bridge_private_files_and_symlinks(env):
    plans, _, _, _, create = env
    path, _ = create(); path.chmod(0o644)
    with pytest.raises(PermissionError): bridge.inspect_batch({"files": [path.name]})
    path.chmod(0o600); (plans / "link.plan.json").symlink_to(path)
    with pytest.raises(OSError): bridge.inspect_batch({"files": ["link.plan.json"]})


def test_bridge_duplicate_names_and_digests(env):
    plans, _, _, _, create = env
    path, _ = create()
    with pytest.raises(ValueError): bridge.inspect_batch({"files": [path.name, path.name]})
    other = plans / "other.plan.json"; other.write_bytes(path.read_bytes()); other.chmod(0o600)
    with pytest.raises(ValueError): bridge.inspect_batch({"files": [path.name, other.name]})


def test_bridge_allows_review_when_legacy_approval_row_exists(env):
    _, state, _, _, create = env
    path, plan = create(); store = ApprovalStore(state); store.approve(plan); store.close()
    result = bridge.inspect_batch({"files": [path.name]})
    assert result["approval_required"] is False
    assert result["entries"][0]["digest"] == digest(plan)


def test_bridge_missing_copy(env):
    _, state, _, _, create = env
    path, _ = create()
    with sqlite3.connect(state) as db: db.execute("DELETE FROM copies")
    with pytest.raises(PermissionError): bridge.inspect_batch({"files": [path.name]})


def test_batch_identity_order_and_membership():
    assert bridge.batch_identity(["a", "b"])[1] != bridge.batch_identity(["b", "a"])[1]
    assert bridge.batch_identity(["a", "b"])[1] != bridge.batch_identity(["a"])[1]


def test_batch_store_common_expiry_one_use_restart(env):
    _, state, _, _, create = env
    _, p = create(); _, q = create("two.plan.json")
    store = ApprovalStore(state); expires = store.approve_batch([p, q]); store.close()
    store = ApprovalStore(state)
    assert set(row[0] for row in store.db.execute("SELECT expires FROM approvals")) == {expires}
    assert time.time() < expires <= time.time() + 1800
    store.consume(p)
    with pytest.raises(PermissionError): store.consume(p)
    store.consume(q); store.close()


def test_batch_conflict_rolls_back_every_new_digest(env):
    _, state, _, _, create = env
    _, p = create(); _, q = create("two.plan.json")
    store = ApprovalStore(state); store.approve(q)
    with pytest.raises(sqlite3.IntegrityError): store.approve_batch([p, q])
    with pytest.raises(PermissionError): store.consume(p)
    assert store.db.execute("SELECT count(*) FROM approvals").fetchone()[0] == 1
    store.close()


def test_batch_expired_or_consumed_never_rearmed(env, monkeypatch):
    _, state, _, _, create = env
    _, p = create(); _, q = create("two.plan.json")
    store = ApprovalStore(state); store.approve_batch([p, q]); store.consume(p)
    now = time.time()
    monkeypatch.setattr("grokbot_davinci.approval.time.time", lambda: now + 1801)
    with pytest.raises(PermissionError): store.consume(q)
    with pytest.raises(sqlite3.IntegrityError): store.approve_batch([p, q])
    store.close()


@pytest.mark.parametrize("seconds", [0, -1, 1801])
def test_batch_cannot_extend_window(env, seconds):
    _, state, _, _, create = env; _, p = create(); store = ApprovalStore(state)
    with pytest.raises(ValueError): store.approve_batch([p], seconds)
    store.close()


def test_batch_empty_duplicate_and_over_limit(env):
    _, state, _, _, create = env; _, p = create(); store = ApprovalStore(state)
    for batch in [[], [p, p], [p] * 33]:
        with pytest.raises(ValueError): store.approve_batch(batch)
    store.close()


def test_batch_does_not_authorize_unlisted_or_changed_plan(env):
    _, state, _, _, create = env
    _, p = create(); _, q = create("unlisted.plan.json")
    store = ApprovalStore(state); store.approve_batch([p])
    with pytest.raises(PermissionError): store.consume(q)
    changed = p.model_copy(update={"action": p.action.model_copy(update={"frame": 99})})
    with pytest.raises(PermissionError): store.consume(changed)
    store.consume(p); store.close()


def test_bridge_change_rebinds_raw_hash_even_if_canonical_unchanged(env):
    _, _, _, _, create = env
    path, _ = create()
    first = bridge.inspect_batch({"files": [path.name]})
    path.write_text(path.read_text() + "\n")
    second = bridge.inspect_batch({"files": [path.name]})
    assert first["batch_digest"] == second["batch_digest"]
    assert first["entries"][0]["raw_sha256"] != second["entries"][0]["raw_sha256"]
    assert first != second  # Native comparison rejects this changed review snapshot.


def test_bridge_main_rejects_cli_before_any_sdk_or_state_access(monkeypatch):
    monkeypatch.setattr(bridge.sys, "argv", ["review-preflight", "--approve"])
    with pytest.raises(SystemExit, match="No command arguments"):
        bridge.main()
