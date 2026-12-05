# -*- coding: utf-8 -*-
"""V4.1 P1-07：v9、事件持久化、来源新鲜度与完整办理闭环。"""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import family_materials
import followup_api as api
import followup_db as fdb
import life_events
import policy_catalogue
from followup_identity import LOCAL, scope


_shared = {}


def setUpModule():
    _shared["tmp"] = TemporaryDirectory()
    _shared["path"] = fdb.initialize(Path(_shared["tmp"].name) / "p107.db")
    fdb.bind_preview_database(_shared["path"])


def tearDownModule():
    fdb._preview_database = None
    _shared["tmp"].cleanup()


def build_old_schema(path, version):
    """用冻结的前序迁移构造 v6/v7/v8，不用最新 initialize 伪装旧库。"""
    path.touch()
    query_id = str(uuid4())
    with fdb.transaction(path, write=True) as db:
        db.execute(f"PRAGMA application_id={fdb.APPLICATION_ID}")
        for index in range(version):
            fdb._execute_migration(db, fdb.MIGRATIONS[index])
            if index == 0:
                fdb._scope_constraints(db)
                db.execute("INSERT INTO users VALUES(?,'旧用户',1)", (fdb.LOCAL_USER_ID,))
                db.execute("""INSERT INTO members(id,user_id,name,relationship,created_at,updated_at)
                              VALUES(?,?,'本人','self',1,1)""", (fdb.SELF_MEMBER_ID, fdb.LOCAL_USER_ID))
        if version >= 6:
            db.execute("""INSERT INTO queries(id,user_id,member_id,actor_member_id,region,mode,
                           structured_json,created_at) VALUES(?,?,?,?,'佛山市','self',?,1)""",
                       (query_id, fdb.LOCAL_USER_ID, fdb.SELF_MEMBER_ID, fdb.SELF_MEMBER_ID,
                        '{"age":70,"region":"佛山市"}'))
            db.execute("INSERT INTO query_snapshots VALUES(?,?,?,?)",
                       (query_id, '{"results":[]}', '{"text":"旧快照"}', 1))
        db.execute(f"PRAGMA user_version={version}")
    return query_id


class MigrationV9(unittest.TestCase):
    def test_v6_v7_v8_backup_restore_and_unrecoverable_old_catalogue(self):
        with TemporaryDirectory() as directory:
            for version in (6, 7, 8):
                with self.subTest(version=version):
                    path = Path(directory) / f"v{version}.db"
                    query_id = build_old_schema(path, version)
                    backup = fdb.backup(path, Path(directory) / f"v{version}-backup.db")
                    self.assertEqual(fdb.check_integrity(backup)["version"], version)
                    fdb.initialize_preview(path)
                    self.assertTrue(fdb.check_integrity(path)["ok"])
                    self.assertEqual(fdb.check_integrity(path)["version"], 9)
                    with fdb.connect(path, readonly=True) as db:
                        saved = db.execute("SELECT * FROM query_snapshots WHERE query_id=?", (query_id,)).fetchone()
                        self.assertEqual(saved["catalogue_recoverable"], 0)
                        self.assertIsNone(saved["catalogue_sha256"])
                        self.assertIn("无法恢复", saved["catalogue_note"])
                    restored = fdb.restore(backup, Path(directory) / f"v{version}-restored.db")
                    self.assertEqual(fdb.check_integrity(restored)["version"], version)

    def test_fault_rolls_back_v9_and_restores_to_new_file(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "source.db"
            build_old_schema(path, 8)
            backup = fdb.backup(path, Path(directory) / "backup.db")
            original = fdb._migrate_v8_history

            def fail_after_migration(db):
                original(db)
                raise RuntimeError("injected v9 failure")

            fdb._migrate_v8_history = fail_after_migration
            try:
                with self.assertRaisesRegex(RuntimeError, "injected v9"):
                    fdb.initialize(path)
            finally:
                fdb._migrate_v8_history = original
            self.assertEqual(fdb.check_integrity(path)["version"], 8)
            with fdb.connect(path, readonly=True) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM sqlite_schema WHERE name='query_event_refs'").fetchone()[0], 0)
            restored = fdb.restore(backup, Path(directory) / "restored.db")
            self.assertEqual(fdb.check_integrity(restored)["version"], 8)
            self.assertTrue(Path(backup).exists())

    def test_catalogue_hash_is_order_and_process_independent(self):
        left = json.loads('{"version":"T"," policies ":[],"z":"政策","a":[1,true,null]}')
        right = json.loads('{"a":[1,true,null],"z":"政策"," policies ":[],"version":"T"}')
        self.assertEqual(policy_catalogue.canonical_bytes(left), policy_catalogue.canonical_bytes(right))
        expected = "0d123de42ea8481b681794931d2f02df54db63278363a26c94fdd7478cf1f100"
        self.assertEqual(policy_catalogue.catalogue_digest(left), expected)
        code = "import sys;sys.path.insert(0,'backend');import policy_catalogue as p;print(p.catalogue_digest({'version':'T',' policies ':[],'z':'政策','a':[1,True,None]}))"
        for seed in ("0", "1", "random"):
            output = subprocess.check_output([sys.executable, "-c", code], cwd=ROOT,
                env={**os.environ, "PYTHONHASHSEED": seed}, text=True).strip()
            self.assertEqual(output, expected)

    def test_same_version_new_content_never_overwrites_history(self):
        with TemporaryDirectory() as directory:
            path = fdb.initialize(Path(directory) / "catalogue.db")
            original_loader = policy_catalogue.load_current
            original = original_loader("佛山市")
            try:
                with fdb.transaction(path, write=True) as db:
                    first = policy_catalogue.register_current(db, "佛山市", 1)
                    policy_catalogue.load_current = lambda region: {**original, "syntheticChange": "仅内存测试"}
                    second = policy_catalogue.register_current(db, "佛山市", 2)
                self.assertEqual(first["catalogue_version"], second["catalogue_version"])
                self.assertNotEqual(first["catalogue_sha256"], second["catalogue_sha256"])
                with fdb.transaction(path, write=True) as db:
                    rows = db.execute("""SELECT * FROM policy_catalogue_snapshots
                        WHERE region='佛山市' ORDER BY created_at""").fetchall()
                    self.assertEqual(len(rows), 2)
                    self.assertEqual(json.loads(rows[0]["content_json"]), original)
                    with self.assertRaises(sqlite3.IntegrityError):
                        db.execute("UPDATE policy_catalogue_snapshots SET content_json=NULL WHERE catalogue_sha256=?",
                                   (first["catalogue_sha256"],))
            finally:
                policy_catalogue.load_current = original_loader


class P107Base(unittest.TestCase):
    def setUp(self):
        self.member = str(uuid4())
        with fdb.transaction(_shared["path"], write=True) as db:
            db.execute("""INSERT INTO members(id,user_id,name,relationship,created_at,updated_at)
                          VALUES(?,?,'父亲','father',1,1)""", (self.member, fdb.LOCAL_USER_ID))

    def call(self, method, path, body=None, identity=LOCAL):
        with scope(identity):
            return api.dispatch(method, path, body or {})

    def analysis(self, member=None, operation=None):
        member = member or self.member
        with scope(LOCAL):
            event = life_events.dispatch("POST", "events", {
                "memberId": member, "eventType": "hospital_expense",
                "description": "住院后自付费用较高。", "region": "佛山市"})["event"]
            life_events.dispatch("POST", f"events/{event['id']}/confirm", {"userConfirmed": True})
            result = self.call("POST", "/api/followup/event-queries", {
                "memberId": member, "region": "佛山市", "age": 70,
                "facts": {"hukou": True, "insurance": True},
                "operationId": operation or str(uuid4())})
        return event, result

    def command(self, kind, body):
        return self.call("POST", "/api/followup/commands", {
            "type": kind, "operationId": str(uuid4()), **body})

    def make_plan(self, result, policies=("fs_med_001",)):
        for policy_id in policies:
            self.command("intent", {"queryId": result["queryId"], "memberId": result["memberId"],
                                    "policyId": policy_id, "intent": "verify", "expectedRevision": 0})
        created = self.command("createPlan", {"queryId": result["queryId"],
                                              "memberId": result["memberId"], "ids": sorted(policies)})
        return created["planId"], created["data"]["plans"][created["planId"]]["tasks"]


class EventQueryPersistence(P107Base):
    def test_self_child_idempotency_and_legacy_impact_unchanged(self):
        for member, expected_mode in ((LOCAL[1], "self"), (self.member, "family")):
            with self.subTest(mode=expected_mode):
                operation = str(uuid4())
                event, result = self.analysis(member, operation)
                self.assertEqual(result["analysisKind"], "life_event")
                self.assertEqual(result["version"], 1)
                self.assertEqual(result["rootId"], result["queryId"])
                retry = self.call("POST", "/api/followup/event-queries", {
                    "memberId": member, "region": "佛山市", "age": 70,
                    "facts": {"hukou": True, "insurance": True}, "operationId": operation})
                self.assertEqual(retry, result)
                with self.assertRaises(api.FollowupError) as conflict:
                    self.call("POST", "/api/followup/event-queries", {
                        "memberId": member, "region": "佛山市", "age": 69,
                        "facts": {"hukou": True, "insurance": True}, "operationId": operation})
                self.assertEqual(conflict.exception.code, "idempotency_conflict")
                history = self.call("GET", "/api/followup/query-history/" + result["queryId"],
                                    {"memberId": member})
                self.assertEqual(history["mode"], expected_mode)
                self.assertEqual(history["actorMemberId"], LOCAL[1])
                self.assertTrue(history["sourceFreshness"]["fresh"])
                self.assertEqual(history["eventRefs"][0]["event_revision"], 2)
                with fdb.transaction(_shared["path"]) as db:
                    before = db.execute("SELECT COUNT(*) FROM queries").fetchone()[0]
                    old = life_events.dispatch("POST", "events/impact", {
                        "memberId": member, "region": "佛山市", "age": 70})
                    after = db.execute("SELECT COUNT(*) FROM queries").fetchone()[0]
                self.assertNotIn("queryId", old)
                self.assertEqual(before, after)

    def test_immutable_references_and_audited_privacy_maintenance(self):
        _, result = self.analysis()
        with fdb.transaction(_shared["path"], write=True) as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE query_snapshots SET result_json='{}' WHERE query_id=?", (result["queryId"],))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM query_snapshots WHERE query_id=?", (result["queryId"],))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE query_event_refs SET event_revision=99 WHERE query_id=?", (result["queryId"],))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM query_event_refs WHERE query_id=?", (result["queryId"],))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE policy_catalogue_snapshots SET content_json='{}' WHERE region='佛山市'")
        with self.assertRaises(api.FollowupError) as denied:
            self.call("POST", "/api/followup/privacy-maintenance", {"rootId": result["rootId"]})
        self.assertEqual(denied.exception.status, 404)
        purged = fdb.purge_private_snapshots(
            LOCAL[0], result["rootId"], approved_by="测试数据保护负责人", reason="用户合法删除请求",
            confirmation="确认永久清除该查询全部私有结果快照")
        self.assertTrue(purged["auditRecorded"])
        with fdb.transaction(_shared["path"]) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM query_snapshots WHERE query_id=?",
                                        (result["queryId"],)).fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM privacy_maintenance_audit WHERE root_id=?",
                                        (result["rootId"],)).fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM privacy_maintenance_permits").fetchone()[0], 0)
        self.assertTrue(fdb.check_integrity(_shared["path"])["ok"])
        private_event, private_result = self.analysis()
        fdb.purge_private_event(LOCAL[0], private_event["id"], approved_by="测试数据保护负责人",
            reason="事件原文合法删除请求", confirmation="确认永久清除该生活事件及关联私有快照")
        with fdb.transaction(_shared["path"]) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM life_events WHERE id=?",
                                        (private_event["id"],)).fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM life_event_audit WHERE event_id=?",
                                        (private_event["id"],)).fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM query_snapshots WHERE query_id=?",
                                        (private_result["queryId"],)).fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM privacy_maintenance_audit WHERE action='purge_private_event'").fetchone()[0], 1)
        self.assertTrue(fdb.check_integrity(_shared["path"])["ok"])


class EventWorkflow(P107Base):
    def test_reanalysis_keeps_old_snapshot_plan_and_unblocks_only_new_source(self):
        event, result = self.analysis()
        plan_id, tasks = self.make_plan(result)
        task = tasks[0]
        with fdb.transaction(_shared["path"]) as db:
            old_snapshot = db.execute("SELECT result_json FROM query_snapshots WHERE query_id=?",
                                      (result["queryId"],)).fetchone()[0]
        with scope(LOCAL):
            life_events.dispatch("POST", f"events/{event['id']}", {
                "description": "住院费用情况有变化。", "expectedRevision": 2})
        old_history = self.call("GET", "/api/followup/query-history/" + result["queryId"],
                                {"memberId": self.member})
        self.assertIn("event_revision_changed", old_history["sourceFreshness"]["reasons"])
        with self.assertRaises(api.FollowupError) as blocked:
            self.command("workflow", {"planId": plan_id, "memberId": self.member,
                                      "policyId": "fs_med_001", "taskId": task["id"],
                                      "action": "review_submission", "requirementsConfirmed": True,
                                      "expectedRevision": task["revision"]})
        self.assertEqual(blocked.exception.code, "source_stale")
        with scope(LOCAL):
            life_events.dispatch("POST", f"events/{event['id']}/confirm", {"userConfirmed": True})
        second = self.call("POST", "/api/followup/event-queries", {
            "memberId": self.member, "region": "佛山市", "age": 70,
            "facts": {"hukou": True, "insurance": True}, "previousQueryId": result["queryId"],
            "expectedVersion": 1, "operationId": str(uuid4())})
        self.assertEqual((second["rootId"], second["version"]), (result["rootId"], 2))
        with fdb.transaction(_shared["path"]) as db:
            self.assertEqual(db.execute("SELECT result_json FROM query_snapshots WHERE query_id=?",
                                        (result["queryId"],)).fetchone()[0], old_snapshot)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM plans WHERE id=?", (plan_id,)).fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT needs_reanalysis FROM case_sources WHERE query_id=?",
                                        (result["queryId"],)).fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT needs_reanalysis FROM case_sources WHERE query_id=?",
                                        (second["queryId"],)).fetchone()[0], 0)
        current = self.call("GET", "/api/followup/plans/" + plan_id, {"memberId": self.member})
        current_task = current["plans"][plan_id]["tasks"][0]
        self.assertEqual(current_task["effectiveQueryId"], second["queryId"])
        self.assertTrue(current_task["sourceFreshness"]["fresh"])
        reviewed = self.command("workflow", {"planId": plan_id, "memberId": self.member,
            "policyId": "fs_med_001", "taskId": task["id"], "action": "review_submission",
            "requirementsConfirmed": True, "expectedRevision": current_task["revision"]})
        self.assertEqual(reviewed["data"]["plans"][plan_id]["tasks"][0]["stage"], "ready_to_submit")

    def test_material_reuse_consultation_supplement_pause_resume_and_correction(self):
        _, result = self.analysis()
        plan_id, tasks = self.make_plan(result, ("fs_med_001", "fs_med_002"))
        self.assertEqual(len(tasks), 2)
        with scope(LOCAL):
            material = family_materials.dispatch("POST", "materials", {
                "memberId": self.member, "name": "医疗费用票据", "prepared": True})["material"]
            for task in tasks:
                family_materials.dispatch("POST", f"materials/{material['id']}/link-task", {"taskId": task["id"]})
        with fdb.transaction(_shared["path"]) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM member_materials WHERE id=?",
                                        (material["id"],)).fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM task_materials WHERE material_id=?",
                                        (material["id"],)).fetchone()[0], 2)
            requirements = [json.loads(row[0]) for row in db.execute(
                "SELECT requirements_json FROM plan_tasks WHERE id IN (?,?)",
                (tasks[0]["id"], tasks[1]["id"]))]
            self.assertTrue(all("materials" not in row for row in requirements))
        task = next(row for row in tasks if row["policyId"] == "fs_med_001")
        consulted = self.command("consult", {"planId": plan_id, "memberId": self.member,
            "policyId": task["policyId"], "taskId": task["id"], "queryId": result["queryId"], "form": {
                "sourceType": "official_reply_recorded", "date": "2026-12-05", "channel": "电话",
                "institution": "受理机构", "content": "核对补件要求", "responseStatus": "received",
                "answer": "以实际受理答复为准", "result": "", "pending": "",
                "followUpMaterials": "补充票据", "followUpStatus": "pending", "time": "10:30"}})
        self.assertIn("consultationId", consulted)
        stage_actions = [
            ("start_preparation", {}),
            ("review_submission", {"requirementsConfirmed": True}),
            ("confirm_submission", {"submitted": True, "submittedDate": "2026-12-05", "channel": "线下"}),
            ("record_result", {"result": "needs_supplement", "note": "收到补件要求"}),
            ("confirm_submission", {"submitted": True, "submittedDate": "2026-12-05", "channel": "补件窗口"}),
            ("pause", {}), ("resume", {}),
            ("record_result", {"result": "completed", "note": "记录实际办理结果"}),
            ("correct_result", {"correctionConfirmed": True, "correctionReason": "更正结果记录"}),
        ]
        revision = task["revision"]
        for action, extra in stage_actions:
            saved = self.command("workflow", {"planId": plan_id, "memberId": self.member,
                "policyId": task["policyId"], "taskId": task["id"], "action": action,
                "expectedRevision": revision, **extra})
            current = saved["data"]["plans"][plan_id]["tasks"]
            revision = next(row for row in current if row["id"] == task["id"])["revision"]
        final = self.call("GET", "/api/followup/plans/" + plan_id, {"memberId": self.member})
        final_task = next(row for row in final["plans"][plan_id]["tasks"] if row["id"] == task["id"])
        self.assertEqual(final_task["stage"], "in_progress")
        self.assertGreaterEqual(len(final_task["workflowHistory"]), 9)
        self.assertEqual(final["plans"][plan_id]["consultations"][0]["sourceType"], "official_reply_recorded")

    def test_direct_cross_member_task_material_is_rejected(self):
        _, result = self.analysis()
        _, tasks = self.make_plan(result)
        other = str(uuid4())
        with fdb.transaction(_shared["path"], write=True) as db:
            db.execute("""INSERT INTO members(id,user_id,name,relationship,created_at,updated_at)
                          VALUES(?,?,'母亲','mother',1,1)""", (other, LOCAL[0]))
            db.execute("""INSERT INTO member_materials(id,user_id,member_id,name,created_at,updated_at)
                          VALUES(?,?,?,'其他成员材料',1,1)""", (str(uuid4()), LOCAL[0], other))
            material_id = db.execute("SELECT id FROM member_materials WHERE member_id=?", (other,)).fetchone()[0]
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO task_materials VALUES(?,?,1)", (tasks[0]["id"], material_id))

    def test_event_revision_allows_only_one_concurrent_update(self):
        event, _ = self.analysis()
        barrier = threading.Barrier(2)
        outcomes = []

        def update(text):
            with scope(LOCAL):
                barrier.wait()
                try:
                    life_events.dispatch("POST", f"events/{event['id']}",
                                         {"description": text, "expectedRevision": 2})
                    outcomes.append("saved")
                except api.FollowupError as error:
                    outcomes.append(error.code)

        threads = [threading.Thread(target=update, args=(f"并发更新 {index}",)) for index in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(outcomes.count("saved"), 1)
        self.assertEqual(outcomes.count("revision_conflict"), 1)
        with fdb.transaction(_shared["path"]) as db:
            self.assertEqual(db.execute("SELECT revision FROM life_events WHERE id=?", (event["id"],)).fetchone()[0], 3)


if __name__ == "__main__":
    unittest.main()
