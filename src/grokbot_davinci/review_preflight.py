"""Owner-local READ-ONLY preflight for the native review app.

No approve/execute/SQL-write/IPC-server operations. Requests contain filenames,
never code, paths, method names, authentication flags or approval data.
"""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys

import rfc8785

from .approval import APPROVAL_MAX_SECONDS, BATCH_MAX_EDITS
from .adapter import ResolveAdapter
from .editor import Editor, EditPolicy
from .edits import Plan, digest

BASE = Path.home() / ".grokbot-davinci"
PLAN_ROOT = BASE / "plans"
STATE = BASE / "edit-state/approvals.sqlite3"
PROJECT = "105bdfbc-8845-4706-9fb3-0fd5c95b251b"
TIMELINE = "91a866b8-bf4f-4356-b1f9-5914b5c34bce"
MAX_BATCH = BATCH_MAX_EDITS


def private_path(path, directory=False):
    info = path.lstat()
    valid_type = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not valid_type or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("owner_only_regular_path_required")


def read_plan(name):
    if not isinstance(name, str) or Path(name).name != name or not name.endswith(".plan.json"):
        raise ValueError("private_plan_filename_required")
    private_path(PLAN_ROOT, directory=True)
    fd = os.open(PLAN_ROOT / name, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or not 0 < info.st_size <= 49152:
            raise PermissionError("owner_only_plan_max_48KiB_required")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            raw = stream.read(49153)
        if len(raw) > 49152:
            raise ValueError("plan_too_large")
    finally:
        os.close(fd)
    plan = Plan.model_validate_json(raw)
    # Project stays pinned; the timeline must be a connector working copy,
    # which inspect_batch enforces against the copies table below.
    if plan.project_id != PROJECT:
        raise PermissionError("protected_working_scope_required")
    if plan.action.kind in ("queue_render", "start_render"):
        raise PermissionError("render_export_not_authorized")
    return plan, hashlib.sha256(raw).hexdigest()


def batch_identity(keys):
    canonical = rfc8785.dumps({"version": 1, "digests": keys})
    return canonical.decode(), hashlib.sha256(canonical).hexdigest()


def inspect_batch(request):
    if not isinstance(request, dict) or set(request) != {"files"}:
        raise ValueError("only_files_request_supported")
    names = request["files"]
    if not isinstance(names, list) or not 1 <= len(names) <= MAX_BATCH or any(not isinstance(n, str) for n in names):
        raise ValueError(f"batch_size_must_be_1_to_{MAX_BATCH}")
    if len(set(names)) != len(names):
        raise ValueError("duplicate_plan_filename")
    private_path(BASE, directory=True)
    private_path(STATE.parent, directory=True)
    private_path(STATE)
    prepared = [(name, *read_plan(name)) for name in names]
    keys = [digest(plan) for _, plan, _ in prepared]
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate_batch_digest")
    # Read-only SQLite mode: even schema creation/migration is forbidden here.
    connection = sqlite3.connect(STATE.as_uri() + "?mode=ro", uri=True)
    try:
        for _, plan, _ in prepared:
            if not connection.execute("SELECT 1 FROM copies WHERE project=? AND timeline=?", (plan.project_id, plan.timeline_id)).fetchone():
                raise PermissionError("only_connector_working_copies_can_be_edited")
            if connection.execute("SELECT 1 FROM approvals WHERE digest=?", (digest(plan),)).fetchone():
                raise PermissionError("approval_digest_already_exists_never_rearm")
    finally:
        connection.close()
    policy = EditPolicy(True, str(STATE), (str(Path.home() / "Desktop/Everblog"),), (str(BASE / "relink-backups"),))
    editor = Editor(ResolveAdapter.connect().resolve, policy)
    entries = []
    for name, plan, raw_hash in prepared:
        project, timeline = editor.scope(plan)
        editor.preflight(project, timeline, plan.action)  # Existing read-only checks only.
        entries.append(dict(name=name, digest=digest(plan), raw_sha256=raw_hash,
            canonical_plan=rfc8785.dumps(plan.model_dump(mode="json")).decode(),
            project_id=plan.project_id, timeline_id=plan.timeline_id,
            command_id=plan.command_id, action=plan.action.kind,
            project_name=project.GetName(), timeline_name=timeline.GetName()))
    canonical, key = batch_identity(keys)
    return dict(version=1, entries=entries, canonical_batch=canonical, batch_digest=key, validity_seconds=APPROVAL_MAX_SECONDS)


def main():
    # No command-line operation, path, approve flag or environment configuration.
    if len(sys.argv) != 1:
        raise SystemExit("No command arguments supported; read-only preflight only")
    try:
        raw = sys.stdin.buffer.read(16385)
        if len(raw) > 16384:
            raise ValueError("request_too_large")
        result = inspect_batch(json.loads(raw))
        sys.stdout.write(json.dumps(result, ensure_ascii=True, allow_nan=False))
    except Exception:
        # Do not leak paths, native SDK errors or credential material.
        sys.stderr.write("Read-only preflight rejected or failed. Nothing approved.\n")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
