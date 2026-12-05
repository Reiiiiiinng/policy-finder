"""Local follow-up store. Policy catalogues and the browser schema are separate."""
import argparse
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = ROOT / "data" / "policy-finder.db"
LOCAL_USER_ID = "eea50495-6bd8-5bce-90e6-874e1d7b1125"
SELF_MEMBER_ID = "de732bc0-6cb8-5e28-a00c-6fed94efcc92"
APPLICATION_ID = 0x50464655  # PFFU
BUSY_SECONDS = 5
MIGRATIONS = (
    """
    CREATE TABLE users (
        id TEXT PRIMARY KEY NOT NULL,
        name TEXT NOT NULL,
        created_at INTEGER NOT NULL
    );
    CREATE TABLE members (
        id TEXT PRIMARY KEY NOT NULL,
        user_id TEXT NOT NULL REFERENCES users(id),
        name TEXT NOT NULL,
        relationship TEXT NOT NULL,
        archived_at INTEGER,
        revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        UNIQUE (id, user_id)
    );
    CREATE UNIQUE INDEX members_one_self ON members(user_id) WHERE relationship = 'self';
    CREATE TABLE queries (
        id TEXT PRIMARY KEY NOT NULL,
        user_id TEXT NOT NULL,
        member_id TEXT NOT NULL,
        actor_member_id TEXT NOT NULL,
        region TEXT NOT NULL,
        mode TEXT NOT NULL CHECK (mode IN ('self', 'family')),
        structured_json TEXT NOT NULL CHECK (json_valid(structured_json)),
        created_at INTEGER NOT NULL,
        FOREIGN KEY (member_id, user_id) REFERENCES members(id, user_id),
        FOREIGN KEY (actor_member_id, user_id) REFERENCES members(id, user_id),
        CHECK ((mode = 'self' AND member_id = actor_member_id)
            OR (mode = 'family' AND member_id <> actor_member_id)),
        UNIQUE (id, user_id, member_id, region)
    );
    CREATE INDEX queries_member ON queries(user_id, member_id, created_at);
    CREATE TABLE policy_records (
        policy_id TEXT NOT NULL,
        region TEXT NOT NULL,
        policy_version TEXT,
        policy_name TEXT NOT NULL,
        source_json TEXT NOT NULL CHECK (json_valid(source_json)),
        PRIMARY KEY (policy_id, region)
    );
    CREATE TABLE cases (
        id TEXT PRIMARY KEY NOT NULL,
        user_id TEXT NOT NULL,
        member_id TEXT NOT NULL,
        region TEXT NOT NULL,
        policy_id TEXT NOT NULL,
        intent TEXT NOT NULL CHECK (intent IN ('verify', 'later', 'notmatch')),
        status TEXT NOT NULL DEFAULT 'pending'
            CHECK (status IN ('pending', 'preparing', 'consulted', 'applicable', 'inapplicable', 'deferred', 'completed')),
        revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        FOREIGN KEY (member_id, user_id) REFERENCES members(id, user_id),
        FOREIGN KEY (policy_id, region) REFERENCES policy_records(policy_id, region),
        UNIQUE (user_id, member_id, region, policy_id)
    );
    CREATE TABLE case_sources (
        case_id TEXT NOT NULL REFERENCES cases(id),
        query_id TEXT NOT NULL REFERENCES queries(id),
        origin TEXT,
        conditions_json TEXT NOT NULL CHECK (json_valid(conditions_json)),
        policy_version TEXT,
        created_at INTEGER NOT NULL,
        PRIMARY KEY (case_id, query_id)
    );
    CREATE INDEX case_sources_query ON case_sources(query_id, case_id);
    CREATE TABLE plans (
        id TEXT PRIMARY KEY NOT NULL,
        user_id TEXT NOT NULL,
        member_id TEXT NOT NULL,
        region TEXT NOT NULL,
        query_id TEXT,
        from_route TEXT,
        advice_json TEXT CHECK (advice_json IS NULL OR json_valid(advice_json)),
        revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        FOREIGN KEY (member_id, user_id) REFERENCES members(id, user_id),
        FOREIGN KEY (query_id, user_id, member_id, region)
            REFERENCES queries(id, user_id, member_id, region)
    );
    CREATE INDEX plans_member ON plans(user_id, member_id, updated_at);
    CREATE TABLE plan_tasks (
        id TEXT PRIMARY KEY NOT NULL,
        plan_id TEXT NOT NULL REFERENCES plans(id),
        case_id TEXT NOT NULL REFERENCES cases(id),
        requirements_json TEXT NOT NULL CHECK (json_valid(requirements_json)),
        removed_at INTEGER,
        revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        UNIQUE (plan_id, case_id),
        UNIQUE (id, plan_id, case_id)
    );
    CREATE INDEX plan_tasks_case ON plan_tasks(case_id, plan_id);
    CREATE TABLE case_events (
        id TEXT PRIMARY KEY NOT NULL,
        case_id TEXT NOT NULL REFERENCES cases(id),
        query_id TEXT REFERENCES queries(id),
        plan_id TEXT,
        actor_member_id TEXT REFERENCES members(id),
        kind TEXT NOT NULL,
        value TEXT NOT NULL,
        note TEXT,
        created_at INTEGER NOT NULL,
        FOREIGN KEY (plan_id, case_id) REFERENCES plan_tasks(plan_id, case_id)
    );
    CREATE INDEX case_events_case ON case_events(case_id, created_at);
    CREATE TABLE consultations (
        id TEXT PRIMARY KEY NOT NULL,
        case_id TEXT NOT NULL REFERENCES cases(id),
        plan_id TEXT,
        task_id TEXT,
        query_id TEXT REFERENCES queries(id),
        form_json TEXT NOT NULL CHECK (json_valid(form_json)),
        created_at INTEGER NOT NULL,
        FOREIGN KEY (plan_id, case_id) REFERENCES plan_tasks(plan_id, case_id),
        FOREIGN KEY (task_id, plan_id, case_id) REFERENCES plan_tasks(id, plan_id, case_id),
        CHECK (task_id IS NULL OR plan_id IS NOT NULL)
    );
    CREATE INDEX consultations_case ON consultations(case_id, created_at);
    CREATE INDEX consultations_plan ON consultations(plan_id, created_at);
    CREATE TABLE preparations (
        id TEXT PRIMARY KEY NOT NULL,
        task_id TEXT NOT NULL REFERENCES plan_tasks(id),
        evidence_key TEXT NOT NULL,
        checked INTEGER NOT NULL DEFAULT 0 CHECK (checked IN (0, 1)),
        revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        UNIQUE (task_id, evidence_key)
    );
    CREATE TABLE operations (
        user_id TEXT NOT NULL REFERENCES users(id),
        operation_id TEXT NOT NULL,
        request_hash TEXT NOT NULL,
        response_json TEXT NOT NULL CHECK (json_valid(response_json)),
        created_at INTEGER NOT NULL,
        PRIMARY KEY (user_id, operation_id)
    );

    CREATE VIEW verification_queue AS SELECT * FROM cases WHERE intent = 'verify';
    CREATE VIEW saved_policies AS SELECT * FROM cases WHERE intent = 'later';
    """,
    """
    ALTER TABLE case_sources ADD COLUMN policy_source_json TEXT
        CHECK (policy_source_json IS NULL OR json_valid(policy_source_json));
    """,
    """
    ALTER TABLE plan_tasks ADD COLUMN status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'preparing', 'consulted', 'applicable', 'inapplicable', 'deferred', 'completed'));
    UPDATE plan_tasks SET status = COALESCE((
        SELECT value FROM case_events
        WHERE case_events.plan_id = plan_tasks.plan_id AND case_events.case_id = plan_tasks.case_id AND kind = 'status'
        ORDER BY created_at DESC, rowid DESC LIMIT 1
    ), 'pending');
    """,
    """
    CREATE TABLE favorites (
        user_id TEXT NOT NULL,
        member_id TEXT NOT NULL,
        policy_id TEXT NOT NULL,
        region TEXT NOT NULL,
        saved_at INTEGER,
        revision INTEGER NOT NULL CHECK (revision >= 1),
        PRIMARY KEY (user_id, member_id, region, policy_id),
        FOREIGN KEY (member_id, user_id) REFERENCES members(id, user_id),
        FOREIGN KEY (policy_id, region) REFERENCES policy_records(policy_id, region)
    );
    """,
    """
    CREATE TABLE query_history (
        query_id TEXT PRIMARY KEY REFERENCES queries(id),
        root_id TEXT NOT NULL REFERENCES queries(id),
        version INTEGER NOT NULL CHECK (version >= 1),
        CHECK ((version = 1) = (query_id = root_id)),
        UNIQUE (root_id, version)
    );
    INSERT INTO query_history SELECT id, id, 1 FROM queries;
    CREATE TRIGGER query_history_register AFTER INSERT ON queries
    BEGIN INSERT INTO query_history VALUES (NEW.id, NEW.id, 1); END;
    CREATE TRIGGER query_history_scope BEFORE UPDATE ON query_history
    WHEN NOT EXISTS (
        SELECT 1 FROM queries q JOIN queries root USING (user_id, member_id, actor_member_id, mode)
        WHERE q.id=NEW.query_id AND root.id=NEW.root_id
    )
    BEGIN SELECT RAISE(ABORT, 'Query history scope mismatch'); END;
    CREATE TABLE query_archives (
        root_id TEXT PRIMARY KEY REFERENCES query_history(query_id),
        archived_at INTEGER NOT NULL
    );
    CREATE TRIGGER query_archive_root BEFORE INSERT ON query_archives
    WHEN NOT EXISTS (SELECT 1 FROM query_history WHERE query_id=NEW.root_id AND version=1)
    BEGIN SELECT RAISE(ABORT, 'Only an original query can be archived'); END;
    CREATE TABLE query_snapshots (
        query_id TEXT PRIMARY KEY REFERENCES query_history(query_id),
        result_json TEXT NOT NULL CHECK (json_valid(result_json)),
        form_json TEXT NOT NULL CHECK (json_valid(form_json)),
        created_at INTEGER NOT NULL
    );
    CREATE TRIGGER query_snapshot_immutable BEFORE UPDATE ON query_snapshots
    BEGIN SELECT RAISE(ABORT, 'Query result snapshots are immutable'); END;
    CREATE TABLE query_assessments (
        query_id TEXT NOT NULL REFERENCES query_snapshots(query_id),
        attempt INTEGER NOT NULL CHECK (attempt >= 1),
        result_json TEXT NOT NULL CHECK (json_valid(result_json)),
        created_at INTEGER NOT NULL,
        PRIMARY KEY (query_id, attempt)
    );
    CREATE TRIGGER query_assessment_immutable BEFORE UPDATE ON query_assessments
    BEGIN SELECT RAISE(ABORT, 'Query assessment snapshots are immutable'); END;
    CREATE TABLE query_plan_sources (
        plan_id TEXT NOT NULL REFERENCES plans(id),
        query_id TEXT NOT NULL REFERENCES queries(id),
        PRIMARY KEY (plan_id, query_id)
    );
    CREATE INDEX query_plan_sources_query ON query_plan_sources(query_id, plan_id);
    CREATE TRIGGER query_plan_source_scope BEFORE INSERT ON query_plan_sources
    WHEN NOT EXISTS (
        SELECT 1 FROM plans p JOIN queries q USING (user_id, member_id, region)
        WHERE p.id=NEW.plan_id AND q.id=NEW.query_id
    )
    BEGIN SELECT RAISE(ABORT, 'Query plan scope mismatch'); END;
    INSERT INTO query_plan_sources SELECT id, query_id FROM plans WHERE query_id IS NOT NULL;
    CREATE TRIGGER query_plan_source_register AFTER INSERT ON plans
    WHEN NEW.query_id IS NOT NULL
    BEGIN INSERT INTO query_plan_sources VALUES (NEW.id, NEW.query_id); END;
    """,
    """
    ALTER TABLE plans ADD COLUMN paused_at INTEGER;
    ALTER TABLE plans ADD COLUMN pause_reason TEXT;
    CREATE TABLE household_drafts (
        id TEXT PRIMARY KEY, user_id TEXT NOT NULL, member_id TEXT NOT NULL,
        scenario TEXT NOT NULL, revision INTEGER NOT NULL, updated_at INTEGER NOT NULL,
        data TEXT NOT NULL, FOREIGN KEY (member_id,user_id) REFERENCES members(id,user_id)
    );
    CREATE INDEX household_draft_scope ON household_drafts(user_id,member_id,scenario,updated_at);
    """,
    """
    CREATE TABLE life_events (
        id TEXT PRIMARY KEY NOT NULL,
        user_id TEXT NOT NULL REFERENCES users(id),
        member_id TEXT NOT NULL,
        event_type TEXT NOT NULL CHECK (event_type IN (
            'retirement', 'age_stage', 'income_drop', 'illness', 'hospital_expense',
            'mobility_decline', 'long_term_care', 'living_alone_change', 'unemployment',
            'household_change', 'relocation', 'memory_decline', 'meal_difficulty')),
        occurred_at TEXT CHECK (occurred_at IS NULL OR occurred_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
        description TEXT NOT NULL CHECK (length(description) <= 500),
        source TEXT NOT NULL CHECK (source IN ('user_stated', 'system_inferred', 'official')),
        user_confirmed INTEGER NOT NULL DEFAULT 0 CHECK (user_confirmed IN (0, 1)),
        related_fields_json TEXT CHECK (related_fields_json IS NULL OR json_valid(related_fields_json)),
        region TEXT CHECK (region IS NULL OR region IN ('广州市', '佛山市')),
        withdrawn_at INTEGER,
        revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        FOREIGN KEY (member_id, user_id) REFERENCES members(id, user_id)
    );
    CREATE INDEX life_events_member ON life_events(user_id, member_id, updated_at);
    CREATE TABLE member_materials (
        id TEXT PRIMARY KEY NOT NULL,
        user_id TEXT NOT NULL REFERENCES users(id),
        member_id TEXT NOT NULL,
        name TEXT NOT NULL CHECK (length(name) <= 120),
        purpose TEXT,
        prepared INTEGER NOT NULL DEFAULT 0 CHECK (prepared IN (0, 1)),
        needs_update INTEGER NOT NULL DEFAULT 0 CHECK (needs_update IN (0, 1)),
        revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        FOREIGN KEY (member_id, user_id) REFERENCES members(id, user_id)
    );
    CREATE INDEX member_materials_member ON member_materials(user_id, member_id, updated_at);
    CREATE TABLE task_materials (
        task_id TEXT NOT NULL,
        material_id TEXT NOT NULL,
        created_at INTEGER NOT NULL,
        PRIMARY KEY (task_id, material_id),
        FOREIGN KEY (task_id) REFERENCES plan_tasks(id),
        FOREIGN KEY (material_id) REFERENCES member_materials(id)
    );
    CREATE TABLE policy_verification_log (
        id TEXT PRIMARY KEY NOT NULL,
        user_id TEXT NOT NULL REFERENCES users(id),
        policy_id TEXT NOT NULL,
        region TEXT NOT NULL,
        previous_status TEXT,
        new_status TEXT NOT NULL,
        evidence_url TEXT,
        note TEXT CHECK (note IS NULL OR length(note) <= 500),
        created_at INTEGER NOT NULL
    );
    CREATE INDEX policy_verification_log_policy
        ON policy_verification_log(user_id, policy_id, region, created_at);
    """,
    """
    ALTER TABLE life_events ADD COLUMN provenance_status TEXT NOT NULL DEFAULT 'current'
        CHECK (provenance_status IN ('current', 'legacy_review_required', 'review_required', 'verified'));
    ALTER TABLE life_events ADD COLUMN scene_decisions_json TEXT NOT NULL DEFAULT '{}'
        CHECK (json_valid(scene_decisions_json));
    ALTER TABLE life_events ADD COLUMN source_evidence_json TEXT
        CHECK (source_evidence_json IS NULL OR json_valid(source_evidence_json));
    CREATE TABLE life_event_audit (
        id TEXT PRIMARY KEY NOT NULL,
        user_id TEXT NOT NULL REFERENCES users(id),
        event_id TEXT NOT NULL REFERENCES life_events(id),
        action TEXT NOT NULL,
        from_revision INTEGER,
        to_revision INTEGER NOT NULL,
        before_json TEXT NOT NULL CHECK (json_valid(before_json)),
        after_json TEXT NOT NULL CHECK (json_valid(after_json)),
        details_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(details_json)),
        created_at INTEGER NOT NULL
    );
    CREATE INDEX life_event_audit_event ON life_event_audit(user_id, event_id, created_at);
    CREATE TRIGGER life_event_audit_scope BEFORE INSERT ON life_event_audit
    WHEN NOT EXISTS (
        SELECT 1 FROM life_events WHERE id=NEW.event_id AND user_id=NEW.user_id
    )
    BEGIN SELECT RAISE(ABORT, 'Life event audit scope mismatch'); END;
    CREATE TRIGGER life_event_audit_no_update BEFORE UPDATE ON life_event_audit
    BEGIN SELECT RAISE(ABORT, 'Life event audit is append-only'); END;
    CREATE TRIGGER life_event_audit_no_delete BEFORE DELETE ON life_event_audit
    BEGIN SELECT RAISE(ABORT, 'Life event audit is append-only'); END;
    """,
    """
    DROP TRIGGER query_snapshot_immutable;
    DROP TRIGGER life_event_audit_no_delete;
    ALTER TABLE queries ADD COLUMN analysis_kind TEXT NOT NULL DEFAULT 'standard'
        CHECK (analysis_kind IN ('standard', 'life_event'));
    ALTER TABLE query_snapshots ADD COLUMN analysis_kind TEXT NOT NULL DEFAULT 'standard'
        CHECK (analysis_kind IN ('standard', 'life_event'));
    ALTER TABLE query_snapshots ADD COLUMN catalogue_version TEXT;
    ALTER TABLE query_snapshots ADD COLUMN catalogue_sha256 TEXT
        CHECK (catalogue_sha256 IS NULL OR
            (length(catalogue_sha256)=64 AND lower(catalogue_sha256)=catalogue_sha256));
    ALTER TABLE query_snapshots ADD COLUMN catalogue_recoverable INTEGER NOT NULL DEFAULT 0
        CHECK (catalogue_recoverable IN (0,1));
    ALTER TABLE query_snapshots ADD COLUMN catalogue_note TEXT;
    ALTER TABLE case_sources ADD COLUMN needs_reanalysis INTEGER NOT NULL DEFAULT 0
        CHECK (needs_reanalysis IN (0,1));
    ALTER TABLE case_sources ADD COLUMN stale_reason_json TEXT
        CHECK (stale_reason_json IS NULL OR json_valid(stale_reason_json));
    ALTER TABLE query_plan_sources ADD COLUMN needs_reanalysis INTEGER NOT NULL DEFAULT 0
        CHECK (needs_reanalysis IN (0,1));
    ALTER TABLE query_plan_sources ADD COLUMN stale_reason_json TEXT
        CHECK (stale_reason_json IS NULL OR json_valid(stale_reason_json));
    DROP TRIGGER query_plan_source_register;
    CREATE TRIGGER query_plan_source_register AFTER INSERT ON plans
    WHEN NEW.query_id IS NOT NULL
    BEGIN INSERT INTO query_plan_sources(plan_id,query_id) VALUES (NEW.id,NEW.query_id); END;

    CREATE TABLE policy_catalogue_snapshots (
        region TEXT NOT NULL CHECK (region IN ('广州市','佛山市')),
        catalogue_version TEXT NOT NULL,
        catalogue_sha256 TEXT NOT NULL CHECK (
            length(catalogue_sha256)=64 AND lower(catalogue_sha256)=catalogue_sha256),
        canonicalization TEXT NOT NULL CHECK (canonicalization='policy-catalogue-canonical-json-v1'),
        content_json TEXT CHECK (content_json IS NULL OR json_valid(content_json)),
        recoverable INTEGER NOT NULL CHECK (recoverable IN (0,1)),
        unavailable_reason TEXT,
        created_at INTEGER NOT NULL,
        PRIMARY KEY (region,catalogue_sha256),
        CHECK ((recoverable=1 AND content_json IS NOT NULL AND unavailable_reason IS NULL)
            OR (recoverable=0 AND content_json IS NULL AND unavailable_reason IS NOT NULL))
    );
    CREATE INDEX policy_catalogue_versions
        ON policy_catalogue_snapshots(region,catalogue_version,created_at);
    CREATE TRIGGER policy_catalogue_no_update BEFORE UPDATE ON policy_catalogue_snapshots
    BEGIN SELECT RAISE(ABORT, 'Policy catalogue snapshots are immutable'); END;
    CREATE TRIGGER policy_catalogue_no_delete BEFORE DELETE ON policy_catalogue_snapshots
    BEGIN SELECT RAISE(ABORT, 'Policy catalogue snapshots are immutable'); END;

    CREATE TABLE query_event_refs (
        query_id TEXT NOT NULL REFERENCES query_snapshots(query_id),
        event_id TEXT NOT NULL REFERENCES life_events(id),
        event_revision INTEGER NOT NULL CHECK (event_revision >= 1),
        audit_id TEXT NOT NULL REFERENCES life_event_audit(id),
        created_at INTEGER NOT NULL,
        PRIMARY KEY (query_id,event_id)
    );
    CREATE INDEX query_event_refs_event ON query_event_refs(event_id,event_revision,query_id);
    CREATE TRIGGER query_event_ref_scope BEFORE INSERT ON query_event_refs
    WHEN NOT EXISTS (
        SELECT 1 FROM queries q JOIN life_events e ON e.user_id=q.user_id AND e.member_id=q.member_id
        JOIN life_event_audit a ON a.event_id=e.id AND a.user_id=e.user_id
        WHERE q.id=NEW.query_id AND e.id=NEW.event_id AND e.revision=NEW.event_revision
          AND a.id=NEW.audit_id AND a.to_revision=NEW.event_revision
          AND q.analysis_kind='life_event'
    ) BEGIN SELECT RAISE(ABORT, 'Query event reference scope or audit mismatch'); END;

    CREATE TABLE privacy_maintenance_permits (
        permit_id TEXT PRIMARY KEY,
        root_id TEXT,
        event_id TEXT,
        created_at INTEGER NOT NULL
    );
    CREATE TRIGGER life_event_audit_no_delete BEFORE DELETE ON life_event_audit
    WHEN NOT EXISTS (SELECT 1 FROM privacy_maintenance_permits p WHERE p.event_id=OLD.event_id)
    BEGIN SELECT RAISE(ABORT, 'Life event audit is append-only'); END;
    CREATE TRIGGER query_snapshot_source_scope BEFORE INSERT ON query_snapshots
    WHEN NOT EXISTS (SELECT 1 FROM queries q WHERE q.id=NEW.query_id
                       AND q.analysis_kind=NEW.analysis_kind)
      OR (NEW.catalogue_sha256 IS NOT NULL AND NOT EXISTS (
          SELECT 1 FROM queries q JOIN policy_catalogue_snapshots c
            ON c.region=q.region AND c.catalogue_version=NEW.catalogue_version
           AND c.catalogue_sha256=NEW.catalogue_sha256 AND c.recoverable=1
          WHERE q.id=NEW.query_id))
    BEGIN SELECT RAISE(ABORT, 'Query snapshot source or catalogue mismatch'); END;
    CREATE TRIGGER query_event_ref_no_update BEFORE UPDATE ON query_event_refs
    BEGIN SELECT RAISE(ABORT, 'Query event references are immutable'); END;
    CREATE TRIGGER query_event_ref_no_delete BEFORE DELETE ON query_event_refs
    WHEN NOT EXISTS (
        SELECT 1 FROM privacy_maintenance_permits p JOIN query_history h ON h.root_id=p.root_id
        WHERE h.query_id=OLD.query_id
    ) BEGIN SELECT RAISE(ABORT, 'Query event references are immutable'); END;
    CREATE TRIGGER query_snapshot_no_delete BEFORE DELETE ON query_snapshots
    WHEN NOT EXISTS (
        SELECT 1 FROM privacy_maintenance_permits p JOIN query_history h ON h.root_id=p.root_id
        WHERE h.query_id=OLD.query_id
    ) BEGIN SELECT RAISE(ABORT, 'Query result snapshots are immutable'); END;
    CREATE TRIGGER query_assessment_no_delete BEFORE DELETE ON query_assessments
    WHEN NOT EXISTS (
        SELECT 1 FROM privacy_maintenance_permits p JOIN query_history h ON h.root_id=p.root_id
        WHERE h.query_id=OLD.query_id
    ) BEGIN SELECT RAISE(ABORT, 'Query assessment snapshots are immutable'); END;

    CREATE TRIGGER task_materials_scope_insert BEFORE INSERT ON task_materials
    WHEN NOT EXISTS (
        SELECT 1 FROM plan_tasks t JOIN plans p ON p.id=t.plan_id
        JOIN cases c ON c.id=t.case_id AND c.user_id=p.user_id AND c.member_id=p.member_id
        JOIN member_materials m ON m.id=NEW.material_id
        WHERE t.id=NEW.task_id AND m.member_id=p.member_id AND m.user_id=p.user_id
    ) BEGIN SELECT RAISE(ABORT, 'Task material member or user scope mismatch'); END;
    CREATE TRIGGER task_materials_scope_update BEFORE UPDATE OF task_id,material_id ON task_materials
    WHEN NOT EXISTS (
        SELECT 1 FROM plan_tasks t JOIN plans p ON p.id=t.plan_id
        JOIN cases c ON c.id=t.case_id AND c.user_id=p.user_id AND c.member_id=p.member_id
        JOIN member_materials m ON m.id=NEW.material_id
        WHERE t.id=NEW.task_id AND m.member_id=p.member_id AND m.user_id=p.user_id
    ) BEGIN SELECT RAISE(ABORT, 'Task material member or user scope mismatch'); END;

    CREATE TABLE privacy_maintenance_audit (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        root_id TEXT,
        action TEXT NOT NULL CHECK (action IN ('purge_private_snapshots','purge_private_event')),
        approved_by TEXT NOT NULL,
        reason TEXT NOT NULL CHECK (length(reason)<=500),
        details_json TEXT NOT NULL CHECK (json_valid(details_json)),
        created_at INTEGER NOT NULL
    );
    CREATE TRIGGER privacy_maintenance_audit_no_update BEFORE UPDATE ON privacy_maintenance_audit
    BEGIN SELECT RAISE(ABORT, 'Privacy maintenance audit is append-only'); END;
    CREATE TRIGGER privacy_maintenance_audit_no_delete BEFORE DELETE ON privacy_maintenance_audit
    BEGIN SELECT RAISE(ABORT, 'Privacy maintenance audit is append-only'); END;
    """,
)
SCHEMA_VERSION = len(MIGRATIONS)


_preview_database = None


def bind_preview_database(path):
    global _preview_database
    resolved = db_path(path)
    if not resolved.is_file() or (_preview_database is not None and _preview_database != resolved):
        raise ValueError("Preview requires one existing database for the lifetime of the process.")
    _preview_database = resolved


def db_path(path=None):
    configured = path if path is not None else _preview_database or os.environ.get("PF_FOLLOWUP_DB") or DEFAULT_DB_PATH
    resolved = Path(configured).expanduser().resolve()
    temp = Path(tempfile.gettempdir()).resolve()
    if (resolved.is_relative_to(ROOT / "frontend")
            or not (resolved.is_relative_to(ROOT) or resolved.is_relative_to(temp))
            or resolved.suffix.lower() not in {".db", ".sqlite", ".sqlite3"}):
        raise ValueError("Follow-up database files must be private SQLite files in the preview or temporary directory.")
    return resolved


@contextmanager
def connect(path=None, *, readonly=False):
    resolved = db_path(path)
    # mode=rw avoids silently creating a database in a request before startup validation.
    mode = "ro" if readonly else "rw"
    with closing(sqlite3.connect(f"{resolved.as_uri()}?mode={mode}", uri=True,
                                 timeout=BUSY_SECONDS, isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        yield db


@contextmanager
def transaction(path=None, *, write=False):
    with connect(path, readonly=not write) as db:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise


def _execute_migration(db, sql):
    # executescript can implicitly commit an open transaction in sqlite3.
    statement = ""
    for line in sql.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            db.execute(statement)
            statement = ""
    if statement.strip():
        raise ValueError("Incomplete follow-up database migration.")


def _migrate_v7_history(db):
    """保留 v7 来源原值和完整快照；所有历史事件必须重新完成相应复核。"""
    fields = (
        "id", "user_id", "member_id", "event_type", "occurred_at", "description",
        "source", "user_confirmed", "related_fields_json", "region", "withdrawn_at",
        "revision", "created_at", "updated_at",
    )
    actions = {
        "official": "legacy_official_review_required",
        "system_inferred": "legacy_system_inference_review_required",
        "user_stated": "legacy_user_statement_confirmation_reset",
    }
    reasons = {
        "official": "历史官方来源缺少可验证的真实家庭事实证据",
        "system_inferred": "历史系统推断缺少可验证的规则 provenance",
        "user_stated": "历史用户陈述保留原来源，需重新确认",
    }
    rows = db.execute("SELECT * FROM life_events").fetchall()
    for row in rows:
        before = {key: row[key] for key in fields}
        stamp = time.time_ns() // 1_000_000
        source = row["source"]
        db.execute(
            """UPDATE life_events SET provenance_status='legacy_review_required',
               user_confirmed=0, scene_decisions_json='{}', source_evidence_json=NULL,
               revision=revision+1, updated_at=? WHERE id=?""",
            (stamp, row["id"]),
        )
        after_row = db.execute("SELECT * FROM life_events WHERE id=?", (row["id"],)).fetchone()
        after = {key: after_row[key] for key in after_row.keys()}
        details = {"fromSchema": 7, "toSchema": 8, "originalSource": source,
                   "reason": reasons[source]}
        db.execute(
            """INSERT INTO life_event_audit(id,user_id,event_id,action,from_revision,to_revision,
               before_json,after_json,details_json,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (str(uuid4()), row["user_id"], row["id"], actions[source], row["revision"],
             after_row["revision"], json.dumps(before, ensure_ascii=False),
             json.dumps(after, ensure_ascii=False), json.dumps(details, ensure_ascii=False), stamp),
        )


def _migrate_v8_history(db):
    """旧快照没有保存目录内容，只明确标记不可恢复，绝不反填当前版本。"""
    db.execute("""UPDATE query_snapshots SET catalogue_note=?
                  WHERE catalogue_note IS NULL""",
               ("v9 迁移前未保存政策目录版本及内容，无法恢复；不得使用当前目录替代。",))
    db.execute("""CREATE TRIGGER query_snapshot_immutable BEFORE UPDATE ON query_snapshots
                  BEGIN SELECT RAISE(ABORT, 'Query result snapshots are immutable'); END""")


def _scope_constraints(db):
    def matching_query():
        return """SELECT 1 FROM cases AS c JOIN queries AS q
                  USING (user_id, member_id, region)
                  WHERE c.id = NEW.case_id AND q.id = NEW.query_id"""

    rules = (
        ("case_sources", "case_id, query_id", f"NOT EXISTS ({matching_query()})"),
        ("plan_tasks", "case_id, plan_id", """NOT EXISTS (
            SELECT 1 FROM cases AS c JOIN plans AS p USING (user_id, member_id, region)
            WHERE c.id = NEW.case_id AND p.id = NEW.plan_id)"""),
        ("consultations", "case_id, query_id",
         f"NEW.query_id IS NOT NULL AND NOT EXISTS ({matching_query()})"),
        ("case_events", "case_id, query_id, actor_member_id", f"""
            (NEW.query_id IS NOT NULL AND NOT EXISTS ({matching_query()}))
            OR (NEW.actor_member_id IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM cases AS c JOIN members AS m USING (user_id)
                WHERE c.id = NEW.case_id AND m.id = NEW.actor_member_id))"""),
    )
    for table, columns, invalid in rules:
        for name, event in (("insert", "INSERT"), ("update", f"UPDATE OF {columns}")):
            db.execute(f"""
                CREATE TRIGGER {table}_scope_{name} BEFORE {event} ON {table}
                WHEN {invalid}
                BEGIN SELECT RAISE(ABORT, 'Follow-up data scope mismatch'); END
            """)


def initialize(path=None):
    """Initialize and migrate explicitly at opt-in service startup."""
    resolved = db_path(path)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    # Create without truncating. A second process can safely converge on the same schema.
    resolved.touch(exist_ok=True)
    with transaction(resolved, write=True) as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        application_id = db.execute("PRAGMA application_id").fetchone()[0]
        journal_mode = db.execute("PRAGMA journal_mode").fetchone()[0]
        if journal_mode == "wal":
            raise ValueError("WAL is not enabled for this local preview database.")
        if version > SCHEMA_VERSION:
            raise ValueError("Follow-up database schema is newer than this preview.")
        if version == 0:
            populated = db.execute(
                "SELECT 1 FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' LIMIT 1"
            ).fetchone()
            if populated or application_id:
                raise ValueError("This is not an empty follow-up database.")
            db.execute(f"PRAGMA application_id = {APPLICATION_ID}")
        elif application_id != APPLICATION_ID:
            raise ValueError("This SQLite file is not a follow-up database.")
        for index in range(version, SCHEMA_VERSION):
            _execute_migration(db, MIGRATIONS[index])
            if index == 7:
                _migrate_v7_history(db)
            if index == 8:
                _migrate_v8_history(db)
            if index == 0:
                _scope_constraints(db)
                created = time.time_ns() // 1_000_000
                db.execute("INSERT INTO users VALUES (?, '本地使用者', ?)", (LOCAL_USER_ID, created))
                db.execute(
                    """INSERT INTO members(id,user_id,name,relationship,created_at,updated_at)
                       VALUES (?, ?, '本人', 'self', ?, ?)""",
                    (SELF_MEMBER_ID, LOCAL_USER_ID, created, created),
                )
            db.execute(f"PRAGMA user_version = {index + 1}")
    return resolved


def _check_v9_schema(db):
    required_tables = {
        "query_event_refs", "policy_catalogue_snapshots", "privacy_maintenance_permits",
        "privacy_maintenance_audit",
    }
    tables = {row["name"] for row in db.execute(
        "SELECT name FROM sqlite_schema WHERE type='table'")}
    snapshot_columns = {row["name"] for row in db.execute("PRAGMA table_info(query_snapshots)")}
    query_columns = {row["name"] for row in db.execute("PRAGMA table_info(queries)")}
    required_snapshots = {
        "analysis_kind", "catalogue_version", "catalogue_sha256",
        "catalogue_recoverable", "catalogue_note",
    }
    required_triggers = {
        "query_event_ref_scope", "query_event_ref_no_update", "query_event_ref_no_delete",
        "query_snapshot_immutable", "query_snapshot_no_delete", "query_assessment_immutable",
        "query_assessment_no_delete", "task_materials_scope_insert", "task_materials_scope_update",
        "query_snapshot_source_scope",
        "policy_catalogue_no_update", "policy_catalogue_no_delete",
        "life_event_audit_scope", "life_event_audit_no_update", "life_event_audit_no_delete",
    }
    triggers = {row["name"] for row in db.execute(
        "SELECT name FROM sqlite_schema WHERE type='trigger'")}
    bad_refs = db.execute("""SELECT COUNT(*) FROM query_event_refs r
        LEFT JOIN queries q ON q.id=r.query_id
        LEFT JOIN life_events e ON e.id=r.event_id AND e.user_id=q.user_id AND e.member_id=q.member_id
        LEFT JOIN life_event_audit a ON a.id=r.audit_id AND a.event_id=r.event_id
            AND a.user_id=q.user_id AND a.to_revision=r.event_revision
        WHERE q.id IS NULL OR e.id IS NULL OR a.id IS NULL OR q.analysis_kind<>'life_event'""").fetchone()[0]
    bad_materials = db.execute("""SELECT COUNT(*) FROM task_materials r
        LEFT JOIN plan_tasks t ON t.id=r.task_id
        LEFT JOIN plans p ON p.id=t.plan_id
        LEFT JOIN member_materials m ON m.id=r.material_id
        WHERE t.id IS NULL OR p.id IS NULL OR m.id IS NULL
           OR m.member_id<>p.member_id OR m.user_id<>p.user_id""").fetchone()[0]
    return (required_tables <= tables and required_snapshots <= snapshot_columns
            and "analysis_kind" in query_columns and required_triggers <= triggers
            and bad_refs == 0 and bad_materials == 0)


def check_integrity(path=None):
    with transaction(path) as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        application_id = db.execute("PRAGMA application_id").fetchone()[0]
        journal_mode = db.execute("PRAGMA journal_mode").fetchone()[0]
        integrity = [row[0] for row in db.execute("PRAGMA integrity_check")]
        foreign_keys = [dict(row) for row in db.execute("PRAGMA foreign_key_check")]
        schema_valid = True
        if version == 8:
            columns = {row["name"] for row in db.execute("PRAGMA table_info(life_events)")}
            required_columns = {"provenance_status", "scene_decisions_json", "source_evidence_json"}
            tables = {row["name"] for row in db.execute(
                "SELECT name FROM sqlite_schema WHERE type='table' AND name='life_event_audit'")}
            triggers = {row["name"] for row in db.execute(
                "SELECT name FROM sqlite_schema WHERE type='trigger' AND tbl_name='life_event_audit'")}
            schema_valid = (required_columns <= columns and bool(tables) and
                            {"life_event_audit_scope", "life_event_audit_no_update",
                             "life_event_audit_no_delete"} <= triggers)
        if version == 9:
            schema_valid = _check_v9_schema(db)
    return {"ok": application_id == APPLICATION_ID and 1 <= version <= SCHEMA_VERSION
            and integrity == ["ok"] and not foreign_keys and schema_valid, "version": version,
            "journal_mode": journal_mode, "integrity": integrity, "foreign_keys": foreign_keys,
            "schema_valid": schema_valid}


def backup(path, destination):
    """Write and verify an online backup in a new file. Never replace a backup."""
    source, target = db_path(path), db_path(destination)
    if not check_integrity(source)["ok"]:
        raise ValueError("Source database did not pass follow-up integrity checks.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb"):
        pass
    try:
        with connect(source, readonly=True) as original, connect(target) as copy:
            original.backup(copy)
        if not check_integrity(target)["ok"]:
            raise ValueError("Backup database did not pass follow-up integrity checks.")
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return target


def restore(source, destination):
    """Restore to a verified new path, preserving the current data and backup."""
    return backup(source, destination)


def purge_private_snapshots(user_id, root_id, *, approved_by, reason, confirmation):
    """仅供经批准的离线隐私维护使用；此函数不会注册到任何业务 HTTP 路由。

    授权、许可、审计和删除处于同一 IMMEDIATE 事务。任一步失败全部回滚，
    普通业务 API 无法取得临时许可，也不能借此修改快照或事件审计。
    """
    if confirmation != "确认永久清除该查询全部私有结果快照":
        raise ValueError("Privacy maintenance requires explicit confirmation.")
    if not isinstance(approved_by, str) or not approved_by.strip():
        raise ValueError("Privacy maintenance requires a named approver.")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 500:
        raise ValueError("Privacy maintenance requires a reason of at most 500 characters.")
    from uuid import UUID
    try:
        if str(UUID(user_id)) != user_id or str(UUID(root_id)) != root_id:
            raise ValueError()
    except (ValueError, AttributeError):
        raise ValueError("Privacy maintenance identifiers are invalid.") from None
    now = time.time_ns() // 1_000_000
    with transaction(write=True) as db:
        root = db.execute("""SELECT q.id FROM queries q JOIN query_history h ON h.query_id=q.id
                             WHERE q.id=? AND q.user_id=? AND h.version=1""", (root_id, user_id)).fetchone()
        if root is None:
            raise ValueError("The approved query history was not found.")
        query_ids = [row[0] for row in db.execute(
            "SELECT query_id FROM query_history WHERE root_id=?", (root_id,))]
        placeholders = ",".join("?" for _ in query_ids)
        counts = {table: db.execute(
            f"SELECT COUNT(*) FROM {table} WHERE query_id IN ({placeholders})", query_ids).fetchone()[0]
                  for table in ("query_event_refs", "query_assessments", "query_snapshots")}
        permit_id = str(uuid4())
        db.execute("INSERT INTO privacy_maintenance_permits(permit_id,root_id,event_id,created_at) VALUES(?,?,NULL,?)", (permit_id, root_id, now))
        db.execute("""INSERT INTO privacy_maintenance_audit(
                          id,user_id,root_id,action,approved_by,reason,details_json,created_at)
                      VALUES(?,?,?,'purge_private_snapshots',?,?,?,?)""",
                   (str(uuid4()), user_id, root_id, approved_by.strip(), reason.strip(),
                    json.dumps(counts, sort_keys=True), now))
        try:
            for table in ("query_assessments", "query_event_refs", "query_snapshots"):
                db.execute(f"DELETE FROM {table} WHERE query_id IN ({placeholders})", query_ids)
        finally:
            db.execute("DELETE FROM privacy_maintenance_permits WHERE permit_id=?", (permit_id,))
        return {"rootId": root_id, "purged": counts, "auditRecorded": True}


def purge_private_event(user_id, event_id, *, approved_by, reason, confirmation):
    """清除事件及其关联私有快照；仅离线审批调用，不产生公共业务入口。"""
    if confirmation != "确认永久清除该生活事件及关联私有快照":
        raise ValueError("Event privacy maintenance requires explicit confirmation.")
    if not isinstance(approved_by, str) or not approved_by.strip():
        raise ValueError("Event privacy maintenance requires a named approver.")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 500:
        raise ValueError("Event privacy maintenance requires a valid reason.")
    from uuid import UUID
    try:
        if str(UUID(user_id)) != user_id or str(UUID(event_id)) != event_id:
            raise ValueError()
    except (ValueError, AttributeError):
        raise ValueError("Event privacy maintenance identifiers are invalid.") from None
    now = time.time_ns() // 1_000_000
    with transaction(write=True) as db:
        event = db.execute("SELECT id FROM life_events WHERE id=? AND user_id=?",
                           (event_id, user_id)).fetchone()
        if event is None:
            raise ValueError("The approved life event was not found.")
        roots = [row[0] for row in db.execute("""SELECT DISTINCT h.root_id FROM query_event_refs r
            JOIN query_history h ON h.query_id=r.query_id WHERE r.event_id=?""", (event_id,))]
        permits = [(str(uuid4()), root, None, now) for root in roots]
        permits.append((str(uuid4()), None, event_id, now))
        db.executemany("""INSERT INTO privacy_maintenance_permits(permit_id,root_id,event_id,created_at)
                          VALUES(?,?,?,?)""", permits)
        query_ids = [row[0] for row in db.execute(
            "SELECT query_id FROM query_history WHERE root_id IN (%s)" %
            ",".join("?" for _ in roots), roots)] if roots else []
        counts = {"queries": len(query_ids), "eventAudits": db.execute(
            "SELECT COUNT(*) FROM life_event_audit WHERE event_id=?", (event_id,)).fetchone()[0]}
        db.execute("""INSERT INTO privacy_maintenance_audit(
                          id,user_id,root_id,action,approved_by,reason,details_json,created_at)
                      VALUES(?,?,NULL,'purge_private_event',?,?,?,?)""",
                   (str(uuid4()), user_id, approved_by.strip(), reason.strip(),
                    json.dumps({"eventId": event_id, **counts}, sort_keys=True), now))
        try:
            if query_ids:
                placeholders = ",".join("?" for _ in query_ids)
                for table in ("query_assessments", "query_event_refs", "query_snapshots"):
                    db.execute(f"DELETE FROM {table} WHERE query_id IN ({placeholders})", query_ids)
            db.execute("DELETE FROM life_event_audit WHERE event_id=?", (event_id,))
            db.execute("DELETE FROM life_events WHERE id=? AND user_id=?", (event_id, user_id))
        finally:
            db.execute("DELETE FROM privacy_maintenance_permits WHERE permit_id IN (%s)" %
                       ",".join("?" for _ in permits), [row[0] for row in permits])
        return {"eventId": event_id, "purged": counts, "auditRecorded": True}


def initialize_preview(path=None):
    """Keep a verified pre-upgrade copy before the preview changes an existing schema."""
    source = db_path(path)
    if source.exists() and source.stat().st_size:
        state = check_integrity(source)
        if not state["ok"]:
            raise ValueError("Follow-up database did not pass the pre-upgrade check.")
        if state["version"] < SCHEMA_VERSION:
            backup(source, source.with_name(f"{source.stem}.before-v{SCHEMA_VERSION}-{uuid4().hex}.db"))
    return initialize(source)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check, back up or restore the local follow-up database.")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="Run integrity and foreign-key checks without writing.")
    check.add_argument("--db", help="Source database. Defaults to PF_FOLLOWUP_DB or the preview database.")
    save = commands.add_parser("backup", help="Copy a verified database into a new file.")
    save.add_argument("destination")
    save.add_argument("--db", help="Source database. Defaults to PF_FOLLOWUP_DB or the preview database.")
    recover = commands.add_parser("restore", help="Restore from a backup into a new file.")
    recover.add_argument("source")
    recover.add_argument("destination")
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            result = check_integrity(args.db)
        else:
            target = backup(args.db, args.destination) if args.command == "backup" else restore(
                args.source, args.destination
            )
            result = {"path": str(target), **check_integrity(target)}
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"Follow-up database operation failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
