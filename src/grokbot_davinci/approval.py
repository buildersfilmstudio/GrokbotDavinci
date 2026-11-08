"""Mac-only approvals and durable at-most-once mutation receipts.

The relay cannot grant approval. A human must approve the exact canonical plan
locally; a consumed approval is never reissued, even after errors/timeouts/restarts.
"""

import argparse
import json
import os
from pathlib import Path
import sqlite3
import time
from .edits import Plan, digest

# Owner-set ceiling (Peter, 2026-11-08): approvals stay exact-plan, one-use and expiring.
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

    def close(self):
        self.db.close()


def main():
    parser = argparse.ArgumentParser(
        description="Locally approve one exact Resolve edit for five minutes"
    )
    parser.add_argument("--plan-file", required=True)
    parser.add_argument("--state", required=True)
    args = parser.parse_args()
    path = Path(args.plan_file)
    if path.stat().st_size > 49152:
        raise SystemExit("Plan too large")
    plan = Plan.model_validate_json(path.read_text())
    print(json.dumps(plan.model_dump(mode="json"), indent=2))
    key = digest(plan)
    print("One-use approval; no rollback guarantee. Close concurrent editing sessions.")
    if input("Type APPROVE " + key + " to continue: ") != "APPROVE " + key:
        raise SystemExit("Not approved")
    os.umask(0o077)
    state = Path(args.state)
    state.parent.mkdir(parents=True, exist_ok=True)
    store = ApprovalStore(state)
    store.approve(plan)
    store.close()
    print("Approved once for five minutes")
