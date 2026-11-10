"""Mac-only working-copy registry and durable edit log.

Human approval is not required. Mutations still require --allow-edits, a
registered working-copy timeline (or isolated project copy for relink), and
typed plans. Every execute attempt is appended to a local log. There is no
native undo; the original timeline is the recovery point.
"""

import argparse
import json
import os
from pathlib import Path
import sqlite3
import time
from .edits import Plan, digest

# Kept for the optional Review app / legacy CLI only. Execution no longer consults them.
APPROVAL_MAX_SECONDS = 1800
BATCH_MAX_EDITS = 2000


class ApprovalStore:
    def __init__(self, path):
        path = Path(path)
        if path.is_symlink() or path.parent.stat().st_mode & 0o077:
            raise PermissionError("approval_state_requires_private_directory")
        if path.exists() and path.stat().st_mode & 0o077:
            raise PermissionError("approval_state_must_be_owner_only")
        os.umask(0o077)
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS approvals (digest TEXT PRIMARY KEY, expires REAL, consumed INTEGER)"
        )
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS edit_log (
                id INTEGER PRIMARY KEY,
                digest TEXT NOT NULL,
                command_id TEXT NOT NULL,
                project_id TEXT NOT NULL,
                timeline_id TEXT NOT NULL,
                action_kind TEXT NOT NULL,
                plan_json TEXT NOT NULL,
                status TEXT NOT NULL,
                result_json TEXT,
                created_at REAL NOT NULL,
                finished_at REAL
            )"""
        )
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS copies (project TEXT, timeline TEXT, PRIMARY KEY(project,timeline))"
        )
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS renders (project TEXT, timeline TEXT, job TEXT PRIMARY KEY, started INTEGER NOT NULL DEFAULT 0)"
        )

        self.db.execute(
            "CREATE TABLE IF NOT EXISTS project_copies (project TEXT PRIMARY KEY, source TEXT NOT NULL, backup TEXT NOT NULL, backup_sha TEXT NOT NULL)"
        )
        if "started" not in {
            row[1] for row in self.db.execute("PRAGMA table_info(renders)")
        }:
            self.db.execute(
                "ALTER TABLE renders ADD COLUMN started INTEGER NOT NULL DEFAULT 0"
            )

    def approve(self, plan, seconds=APPROVAL_MAX_SECONDS):
        # Existing command digests are never extended or reset.
        self.db.execute(
            "INSERT INTO approvals VALUES(?,?,0)",
            (digest(plan), time.time() + min(seconds, APPROVAL_MAX_SECONDS)),
        )

    def approve_batch(self, plans, seconds=APPROVAL_MAX_SECONDS):
        """Atomically approve an explicit finite list; preserve per-digest consumption.

        This is a local store primitive, NOT exposed by the preflight command/relay.
        The owner UI must authenticate the exact batch before using this operation.
        """
        plans = list(plans)
        if not 1 <= len(plans) <= BATCH_MAX_EDITS:
            raise ValueError(f"batch_size_must_be_1_to_{BATCH_MAX_EDITS}")
        keys = [digest(plan) for plan in plans]
        if len(set(keys)) != len(keys):
            raise ValueError("duplicate_batch_digest")
        if not 0 < seconds <= APPROVAL_MAX_SECONDS:
            raise ValueError(f"batch_expiry_must_be_1_to_{APPROVAL_MAX_SECONDS}_seconds")
        expires = time.time() + seconds
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.db.executemany(
                "INSERT INTO approvals(digest,expires,consumed) VALUES(?,?,0)",
                [(key, expires) for key in keys],
            )
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        return expires

    def consume(self, plan):
        cur = self.db.execute(
            "UPDATE approvals SET consumed=1 WHERE digest=? AND expires>? AND consumed=0",
            (digest(plan), time.time()),
        )
        if cur.rowcount != 1:
            raise PermissionError("local_approval_missing_expired_or_consumed")

    def own_copy(self, project, timeline):
        self.db.execute("INSERT INTO copies VALUES(?,?)", (project, timeline))

    def require_copy(self, project, timeline):
        if not self.db.execute(
            "SELECT 1 FROM copies WHERE project=? AND timeline=?", (project, timeline)
        ).fetchone():
            raise PermissionError("only_connector_working_copies_can_be_edited")

    def own_project(self, project, source, backup, backup_sha):
        if project == source:
            raise PermissionError("project_copy_identity_not_distinct")
        self.db.execute(
            "INSERT INTO project_copies VALUES(?,?,?,?)",
            (project, source, backup, backup_sha),
        )

    def require_project(self, project):
        row = self.db.execute(
            "SELECT source,backup,backup_sha FROM project_copies WHERE project=?",
            (project,),
        ).fetchone()
        if not row or row[0] == project:
            raise PermissionError("only_isolated_project_copies_can_be_relinked")
        return row

    def own_render(self, project, timeline, job):
        self.db.execute(
            "INSERT INTO renders(project,timeline,job) VALUES(?,?,?)",
            (project, timeline, job),
        )

    def require_render(self, project, timeline, job):
        if not self.db.execute(
            "SELECT 1 FROM renders WHERE project=? AND timeline=? AND job=?",
            (project, timeline, job),
        ).fetchone():
            raise PermissionError("render_job_not_owned_by_scope")

    def claim_render_once(self, project, timeline, job):
        cur = self.db.execute(
            "UPDATE renders SET started=1 WHERE project=? AND timeline=? AND job=? AND started=0",
            (project, timeline, job),
        )
        if cur.rowcount != 1:
            raise PermissionError("render_job_already_started_or_not_owned")

    def log_start(self, plan):
        cur = self.db.execute(
            "INSERT INTO edit_log(digest, command_id, project_id, timeline_id, action_kind, plan_json, status, result_json, created_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                digest(plan),
                plan.command_id,
                plan.project_id,
                plan.timeline_id,
                plan.action.kind,
                json.dumps(plan.model_dump(mode="json"), separators=(",", ":")),
                "started",
                None,
                time.time(),
            ),
        )
        return cur.lastrowid

    def log_finish(self, row_id, status, result=None):
        payload = None
        if result is not None:
            encoded = json.dumps(result, default=str, separators=(",", ":"))
            payload = encoded[:16000]
        self.db.execute(
            "UPDATE edit_log SET status=?, result_json=?, finished_at=? WHERE id=?",
            (status, payload, time.time(), row_id),
        )

    def recent_edits(self, limit=50):
        return list(
            self.db.execute(
                "SELECT id, digest, command_id, project_id, timeline_id, action_kind, plan_json, status, result_json, created_at, finished_at FROM edit_log ORDER BY id DESC LIMIT ?",
                (limit,),
            )
        )

    def close(self):
        self.db.close()


def main():
    parser = argparse.ArgumentParser(
        description="Legacy local approval CLI; execution no longer requires approval"
    )
    parser.add_argument("--plan-file", required=True)
    parser.add_argument("--state", required=True)
    args = parser.parse_args()
    path = Path(args.plan_file)
    if path.stat().st_size > 49152:
        raise SystemExit("Plan too large")
    plan = Plan.model_validate_json(path.read_text())
    print(json.dumps(plan.model_dump(mode="json"), indent=2))
    print("Local approval is no longer required.")
    print("Edits run on registered working copies after execute_edit and are logged in --state.")
    print("The original/pinned timeline stays protected. There is no native undo.")
