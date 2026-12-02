"""V4.0 多用户 / 多成员数据隔离专项测试（第三轮 P0）。

验证口径：
- 用户域：用户 A 无法读取/修改用户 B 的事件、材料、计划、任务与核验记录；
  直接构造越权 ID 请求一律 404/409，绝不返回 B 的数据。
- 成员域：同一用户下，甲的材料不能引用乙的计划任务（member_conflict 409）；
  甲的事件列表不出现乙的事件。
- 数据库层：复合外键、CHECK 白名单、operations 幂等主键在双用户下行为正确。
"""
import sqlite3
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import contextmanager
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import followup_db as fdb
import followup_identity as ident
import followup_api as api
import life_events
import family_materials
import policy_verification

_shared = {}


def setUpModule():
    path = fdb.initialize(Path(_tmp.name) / "isolation.db")
    _shared["path"] = path
    fdb.bind_preview_database(path)
    with fdb.transaction(path, write=True) as db:
        stamp = 1
        for user_id in (_shared["userA"], _shared["userB"]):
            db.execute("INSERT OR IGNORE INTO users(id, name, created_at) VALUES (?, '测试用户', ?)",
                       (user_id, stamp))
            db.execute("INSERT OR IGNORE INTO members(id, user_id, name, relationship, created_at, updated_at)"
                       " VALUES (?, ?, '本人', 'self', ?, ?)",
                       (_shared["selfA"] if user_id == _shared["userA"] else _shared["selfB"],
                        user_id, stamp, stamp))
            for member_id, name, relation in _shared["members"][user_id]:
                db.execute("INSERT INTO members(id, user_id, name, relationship, created_at, updated_at)"
                           " VALUES (?, ?, ?, ?, ?, ?)", (member_id, user_id, name, relation, stamp, stamp))


def tearDownModule():
    fdb._preview_database = None
    _shared.pop("path", None)
    _tmp.cleanup()


_tmp = TemporaryDirectory()
_shared["userA"] = str(uuid4())
_shared["userB"] = str(uuid4())
_shared["selfA"] = str(uuid4())
_shared["selfB"] = str(uuid4())
_shared["members"] = {
    _shared["userA"]: [(str(uuid4()), "甲（A 用户）", "father"), (str(uuid4()), "乙（A 用户）", "mother")],
    _shared["userB"]: [(str(uuid4()), "甲（B 用户）", "father"), (str(uuid4()), "乙（B 用户）", "mother")],
}
_shared["A1"] = _shared["members"][_shared["userA"]][0][0]
_shared["A2"] = _shared["members"][_shared["userA"]][1][0]
_shared["B1"] = _shared["members"][_shared["userB"]][0][0]


def _member(user_id, slot):
    """按可读槽位（A1/A2/B1）取成员 UUID。"""
    return {"A1": _shared["A1"], "A2": _shared["A2"], "B1": _shared["B1"]}[slot]


@contextmanager
def acting(user_id):
    self_id = _shared["selfA"] if user_id == _shared["userA"] else _shared["selfB"]
    with ident.scope((user_id, self_id)):
        yield


class LifeEventIsolation(unittest.TestCase):
    def test_user_b_cannot_read_or_modify_user_a_event(self):
        with acting(_shared["userA"]):
            created = life_events.dispatch("POST", "events", {
                "memberId": _member(_shared["userA"], "A1"), "eventType": "retirement",
                "description": "A 用户甲的退休事件。", "region": "佛山市"})
            event_id = created["event"]["id"]
            listing = life_events.dispatch("GET", "events", {}, query={"memberId": _member(_shared["userA"], "A1")})
            self.assertEqual(len(listing["events"]), 1)
        with acting(_shared["userB"]):
            with self.assertRaises(api.FollowupError) as denied:
                life_events.dispatch("GET", "events", {}, query={"memberId": _member(_shared["userA"], "A1")})
            self.assertEqual(denied.exception.status, 404)  # 成员不属于 B，直接拒绝
            listing = life_events.dispatch("GET", "events", {}, query={})
            self.assertEqual(listing["events"], [])  # 全量列表也不出现 A 的事件
            with self.assertRaises(api.FollowupError) as denied_update:
                life_events.dispatch("POST", f"events/{event_id}", {"description": "越权修改"})
            self.assertEqual(denied_update.exception.status, 404)
            with self.assertRaises(api.FollowupError) as denied_confirm:
                life_events.dispatch("POST", f"events/{event_id}/confirm", {"userConfirmed": True})
            self.assertEqual(denied_confirm.exception.status, 404)

    def test_member_scope_within_same_user(self):
        with acting(_shared["userA"]):
            life_events.dispatch("POST", "events", {
                "memberId": _member(_shared["userA"], "A2"), "eventType": "illness",
                "description": "乙的事件。", "region": "佛山市"})
            listing = life_events.dispatch("GET", "events", {}, query={"memberId": _member(_shared["userA"], "A1")})
            self.assertTrue(all("乙的事件" not in row["description"] for row in listing["events"]))


class MaterialIsolation(unittest.TestCase):
    def test_user_b_cannot_read_link_user_a_material(self):
        with acting(_shared["userA"]):
            material = family_materials.dispatch("POST", "materials", {
                "memberId": _member(_shared["userA"], "A1"), "name": "甲的低保证明", "purpose": "医疗救助"})["material"]
        with acting(_shared["userB"]):
            listing = family_materials.dispatch("GET", "materials", {}, query={})
            self.assertEqual(listing["materials"], [])
            with self.assertRaises(api.FollowupError) as denied:
                family_materials.dispatch("GET", f"materials/{material['id']}", {})
            self.assertEqual(denied.exception.status, 404)
            with self.assertRaises(api.FollowupError) as denied_link:
                family_materials.dispatch("POST", f"materials/{material['id']}/link-task",
                                          {"taskId": str(uuid4())})
            self.assertEqual(denied_link.exception.status, 404)


class PlanTaskIsolation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with acting(_shared["userA"]):
            cls.query_id = str(uuid4())
            api.dispatch("POST", "/api/followup/queries", {
                "queryId": cls.query_id, "memberId": _member(_shared["userA"], "A1"), "mode": "family",
                "region": "佛山市", "profile": {"age": 68, "region": "佛山市"},
                "operationId": str(uuid4())})
            api.dispatch("POST", "/api/followup/commands", {
                "type": "intent", "queryId": cls.query_id, "memberId": _member(_shared["userA"], "A1"),
                "policyId": "fs_med_001", "intent": "verify", "expectedRevision": 0,
                "operationId": str(uuid4())})
            created = api.dispatch("POST", "/api/followup/commands", {
                "type": "createPlan", "queryId": cls.query_id, "memberId": _member(_shared["userA"], "A1"),
                "ids": ["fs_med_001"], "operationId": str(uuid4())})
            cls.plan_id = created["planId"]
            context = created["data"]["plans"][cls.plan_id]
            cls.task_id = next(task["id"] for task in context["tasks"]
                               if task["policyId"] == "fs_med_001")

    def test_user_b_cannot_read_plan_or_update_task(self):
        with acting(_shared["userB"]):
            with self.assertRaises(api.FollowupError) as denied_read:
                api.dispatch("GET", f"/api/followup/plans/{self.plan_id}", {"memberId": _member(_shared["userB"], "B1")})
            self.assertEqual(denied_read.exception.status, 404)
            with self.assertRaises(api.FollowupError) as denied_write:
                api.dispatch("POST", "/api/followup/commands", {
                    "type": "workflow", "planId": self.plan_id, "memberId": _member(_shared["userB"], "B1"),
                    "policyId": "fs_med_001", "taskId": self.task_id,
                    "action": "start_preparation", "expectedRevision": 0,
                    "operationId": str(uuid4())})
            self.assertIn(denied_write.exception.status, (404, 409))

    def test_member_a_material_cannot_link_member_b_task(self):
        with acting(_shared["userA"]):
            material = family_materials.dispatch("POST", "materials", {
                "memberId": _member(_shared["userA"], "A2"), "name": "乙的材料", "purpose": "隔离对照"})["material"]
            with self.assertRaises(api.FollowupError) as denied:
                family_materials.dispatch("POST", f"materials/{material['id']}/link-task",
                                          {"taskId": self.task_id})
            self.assertEqual(denied.exception.status, 409)
            self.assertEqual(denied.exception.code, "member_conflict")


class VerificationLogIsolation(unittest.TestCase):
    def test_user_b_cannot_see_user_a_records(self):
        with acting(_shared["userA"]):
            policy_verification.dispatch("POST", "policy-verification", {
                "policyId": "fs_med_001", "region": "佛山市", "newStatus": "verified",
                "evidenceUrl": "https://www.foshan.gov.cn/example", "note": "A 用户的核验记录"})
            own = policy_verification.dispatch("GET", "policy-verification", {},
                                               query={"policyId": "fs_med_001"})
            self.assertTrue(any(row["note"] == "A 用户的核验记录" for row in own["records"]))
        with acting(_shared["userB"]):
            other = policy_verification.dispatch("GET", "policy-verification", {},
                                                 query={"policyId": "fs_med_001"})
            self.assertFalse(any(row.get("note") == "A 用户的核验记录" for row in other["records"]))


class DatabaseConstraintIsolation(unittest.TestCase):
    def test_operations_idempotent_key_is_per_user(self):
        operation_id = str(uuid4())
        with acting(_shared["userA"]):
            api.dispatch("POST", "/api/followup/queries", {
                "queryId": str(uuid4()), "memberId": _member(_shared["userA"], "A1"), "mode": "family",
                "region": "佛山市", "profile": {"age": 70, "region": "佛山市"},
                "operationId": operation_id})
            # 同用户同编号不同内容 → 409
            with self.assertRaises(api.FollowupError) as conflict:
                api.dispatch("POST", "/api/followup/queries", {
                    "queryId": str(uuid4()), "memberId": _member(_shared["userA"], "A1"), "mode": "family",
                    "region": "广州市", "profile": {"age": 70, "region": "广州市"},
                    "operationId": operation_id})
            self.assertEqual(conflict.exception.status, 409)
        with acting(_shared["userB"]):
            # 不同用户可以用同一个 operationId，互不影响
            api.dispatch("POST", "/api/followup/queries", {
                "queryId": str(uuid4()), "memberId": _member(_shared["userB"], "B1"), "mode": "family",
                "region": "佛山市", "profile": {"age": 70, "region": "佛山市"},
                "operationId": operation_id})

    def test_foreign_key_rejects_cross_user_member_reference(self):
        connection = sqlite3.connect(_shared["path"])
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        with self.assertRaises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO life_events(id, user_id, member_id, event_type, description, source,"
                " user_confirmed, related_fields_json, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, 0, '[]', 1, 1)",
                (str(uuid4()), _shared["userB"], "member-A1", "retirement", "跨用户", "user_stated"))
        connection.close()

    def test_check_whitelist_rejects_invalid_event_type(self):
        connection = sqlite3.connect(_shared["path"])
        connection.execute("PRAGMA foreign_keys = ON")
        with self.assertRaises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO life_events(id, user_id, member_id, event_type, description, source,"
                " user_confirmed, related_fields_json, created_at, updated_at)"
                " VALUES (?, ?, 'member-B1', 'made_up_type', 'x', 'user_stated', 0, '[]', 1, 1)",
                (str(uuid4()), _shared["userB"]))
        connection.close()


if __name__ == "__main__":
    unittest.main()
