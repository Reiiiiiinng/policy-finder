"""V4.1 v8 迁移：备份、历史来源审计、故障回滚、恢复与重复初始化。"""
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import followup_db as fdb
import life_events


def build_v7(path):
    """按冻结的 v7 迁移构造合成历史库，不调用最新 initialize。"""
    path.touch()
    member_id = str(uuid4())
    with fdb.transaction(path, write=True) as db:
        db.execute(f"PRAGMA application_id = {fdb.APPLICATION_ID}")
        for index, sql in enumerate(fdb.MIGRATIONS[:7]):
            fdb._execute_migration(db, sql)
            if index == 0:
                fdb._scope_constraints(db)
                db.execute("INSERT INTO users VALUES (?, '合成用户', 1)", (fdb.LOCAL_USER_ID,))
                db.execute(
                    "INSERT INTO members(id,user_id,name,relationship,created_at,updated_at) "
                    "VALUES (?,?,'历史成员','father',1,1)", (member_id, fdb.LOCAL_USER_ID))
        for source in ("official", "system_inferred", "user_stated"):
            db.execute(
                """INSERT INTO life_events(id,user_id,member_id,event_type,occurred_at,description,
                   source,user_confirmed,related_fields_json,region,withdrawn_at,revision,created_at,updated_at)
                   VALUES (?,?,?,'retirement','2026-01-02',?,?,1,'[]','广州市',NULL,1,1,1)""",
                (str(uuid4()), fdb.LOCAL_USER_ID, member_id, f"{source} 原始描述", source))
        db.execute("PRAGMA user_version = 7")
    return member_id


class V8Migration(unittest.TestCase):
    def test_backup_history_audit_and_repeated_initialize(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "history.db"
            build_v7(path)
            with fdb.connect(path, readonly=True) as db:
                before = [dict(row) for row in db.execute(
                    "SELECT * FROM life_events ORDER BY source").fetchall()]
            backup = fdb.backup(path, Path(directory) / "verified-backup.db")
            self.assertEqual(fdb.check_integrity(backup)["version"], 7)

            fdb.initialize_preview(path)
            state = fdb.check_integrity(path)
            self.assertTrue(state["ok"], state)
            self.assertEqual(state["version"], 9)
            with fdb.connect(path, readonly=True) as db:
                rows = [dict(row) for row in db.execute(
                    "SELECT * FROM life_events ORDER BY source").fetchall()]
                audits = [dict(row) for row in db.execute(
                    "SELECT * FROM life_event_audit ORDER BY action").fetchall()]
            self.assertEqual(len(audits), 3)
            self.assertEqual([row["source"] for row in rows], [row["source"] for row in before])
            self.assertEqual([row["description"] for row in rows], [row["description"] for row in before])
            for row in rows:
                self.assertFalse(row["user_confirmed"])
                self.assertEqual(row["provenance_status"], "legacy_review_required")
                self.assertEqual(row["revision"], 2)
            labels = {row["source"]: life_events._row_view(row)["sourceLabel"] for row in rows}
            self.assertEqual(labels, {
                "official": "历史官方来源待复核",
                "system_inferred": "历史系统推断待复核",
                "user_stated": "用户陈述（未经核实）",
            })
            by_action = {row["action"]: row for row in audits}
            self.assertIn("legacy_official_review_required", by_action)
            self.assertIn("legacy_system_inference_review_required", by_action)
            self.assertIn("legacy_user_statement_confirmation_reset", by_action)
            for row in audits:
                snapshot = json.loads(row["before_json"])
                self.assertEqual(snapshot["description"], f"{snapshot['source']} 原始描述")
                self.assertTrue(snapshot["user_confirmed"])
                details = json.loads(row["details_json"])
                self.assertEqual(details["originalSource"], snapshot["source"])

            # 重复初始化不改变 revision、审计或备份数量。
            fdb.initialize_preview(path)
            with fdb.connect(path, readonly=True) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM life_event_audit").fetchone()[0], 3)
                self.assertEqual(db.execute("SELECT MAX(revision) FROM life_events").fetchone()[0], 2)
            backups = list(Path(directory).glob("history.before-v9-*.db"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(fdb.check_integrity(backups[0])["version"], 7)

    def test_fault_rolls_back_and_backup_restores_to_new_file(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "fault.db"
            build_v7(path)
            backup = fdb.backup(path, Path(directory) / "fault-backup.db")
            original = fdb._migrate_v7_history

            def fail_after_history(db):
                original(db)
                raise RuntimeError("injected migration failure")

            fdb._migrate_v7_history = fail_after_history
            try:
                with self.assertRaisesRegex(RuntimeError, "injected"):
                    fdb.initialize(path)
            finally:
                fdb._migrate_v7_history = original
            self.assertEqual(fdb.check_integrity(path)["version"], 7)
            with fdb.connect(path, readonly=True) as db:
                self.assertEqual(db.execute(
                    "SELECT COUNT(*) FROM sqlite_schema WHERE type='table' AND name='life_event_audit'"
                ).fetchone()[0], 0)
                self.assertEqual(db.execute(
                    "SELECT COUNT(*) FROM life_events WHERE user_confirmed=1").fetchone()[0], 3)
                columns = {row["name"] for row in db.execute("PRAGMA table_info(life_events)")}
                self.assertNotIn("provenance_status", columns)

            restored = fdb.restore(backup, Path(directory) / "restored.db")
            self.assertEqual(fdb.check_integrity(restored)["version"], 7)
            with fdb.connect(restored, readonly=True) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM life_events").fetchone()[0], 3)
            self.assertTrue(Path(backup).exists())

            fdb.initialize(path)
            with fdb.transaction(path, write=True) as db:
                audit_id = db.execute("SELECT id FROM life_event_audit LIMIT 1").fetchone()[0]
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("UPDATE life_event_audit SET action='overwritten' WHERE id=?", (audit_id,))
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("DELETE FROM life_event_audit WHERE id=?", (audit_id,))
    def test_schema_shape_and_audit_scope_are_enforced(self):
        with TemporaryDirectory() as directory:
            path = fdb.initialize(Path(directory) / "shape.db")
            event_id = str(uuid4())
            other_user = str(uuid4())
            with fdb.transaction(path, write=True) as db:
                db.execute("INSERT INTO users VALUES (?,'其他合成用户',1)", (other_user,))
                db.execute(
                    """INSERT INTO life_events(id,user_id,member_id,event_type,description,source,
                       related_fields_json,created_at,updated_at)
                       VALUES (?,?,?,'retirement','合成事件','user_stated','[]',1,1)""",
                    (event_id, fdb.LOCAL_USER_ID, fdb.SELF_MEMBER_ID))
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(
                        """INSERT INTO life_event_audit(id,user_id,event_id,action,to_revision,
                           before_json,after_json,created_at) VALUES (?,?,?,'bad',1,'{}','{}',1)""",
                        (str(uuid4()), other_user, event_id))
                db.execute("DROP TRIGGER life_event_audit_no_delete")
            state = fdb.check_integrity(path)
            self.assertFalse(state["ok"])
            self.assertFalse(state["schema_valid"])


if __name__ == "__main__":
    unittest.main()
