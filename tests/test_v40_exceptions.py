"""V4.0 异常场景与恢复测试（第三轮 P1）。

覆盖：非法输入不落库、并发修改版本冲突、撤销事件不参与分析、
无已确认事件时分析返回空结果且不谎报、会话过期明确拒绝、
幂等重试（网络重试场景）不产生重复记录。
"""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import followup_db as fdb
import followup_identity as ident
import followup_api as api
import life_events
import family_materials
from followup_auth import authorized, issue

_tmp = TemporaryDirectory()
_shared = {}


def setUpModule():
    path = fdb.initialize(Path(_tmp.name) / "exceptions.db")
    _shared["path"] = path
    _shared["member"] = str(uuid4())
    fdb.bind_preview_database(path)
    with fdb.transaction(path, write=True) as db:
        db.execute("INSERT INTO members(id, user_id, name, relationship, created_at, updated_at)"
                   " VALUES (?, ?, '父亲', 'father', 1, 1)",
                   (_shared["member"], ident.LOCAL[0]))


def tearDownModule():
    fdb._preview_database = None
    _shared.pop("path", None)
    _tmp.cleanup()


class InvalidInputRejected(unittest.TestCase):
    """非法输入一律 400，且不产生任何记录。"""

    def test_event_invalid_type_and_missing_member(self):
        with ident.scope(ident.LOCAL):
            for body, code in (
                ({"memberId": _shared["member"], "eventType": "made_up", "description": "x"}, "invalid_event_type"),
                ({"memberId": str(uuid4()), "eventType": "retirement", "description": "x"}, "not_found"),
                ({"memberId": _shared["member"], "eventType": "retirement", "description": ""}, "invalid_input"),
                ({"memberId": _shared["member"], "eventType": "retirement",
                  "description": "x", "region": "深圳市"}, "invalid_region"),
            ):
                with self.assertRaises(api.FollowupError) as raised:
                    life_events.dispatch("POST", "events", body)
                self.assertEqual(raised.exception.code, code, body)
            # 非法输入不落库：不存在描述为 'x' 的事件
            listing = life_events.dispatch("GET", "events", {}, query={"memberId": _shared["member"]})
            self.assertFalse(any(row["description"] == "x" for row in listing["events"]))

    def test_material_invalid_payload(self):
        with ident.scope(ident.LOCAL):
            with self.assertRaises(api.FollowupError) as raised:
                family_materials.dispatch("POST", "materials", {"memberId": _shared["member"], "name": ""})
            self.assertEqual(raised.exception.code, "invalid_input")


class RevisionConflict(unittest.TestCase):
    def test_stale_revision_rejected_with_409(self):
        """模拟两处同时编辑：旧版本号提交必须被拒绝，数据不被覆盖。"""
        with ident.scope(ident.LOCAL):
            event = life_events.dispatch("POST", "events", {
                "memberId": _shared["member"], "eventType": "retirement",
                "description": "版本冲突测试事件。", "region": "佛山市"})["event"]
            life_events.dispatch("POST", f"events/{event['id']}", {"description": "第一次修改"})
            with self.assertRaises(api.FollowupError) as raised:
                life_events.dispatch("POST", f"events/{event['id']}", {"description": "过期版本修改",
                                                                       "expectedRevision": event["revision"]})
            self.assertEqual(raised.exception.status, 409)
            current = life_events.dispatch("GET", f"events/{event['id']}", {})
            self.assertEqual(current["event"]["description"], "第一次修改")


class DegradedScenarios(unittest.TestCase):
    def test_no_confirmed_events_returns_empty_without_fabrication(self):
        with ident.scope(ident.LOCAL):
            member_id = str(uuid4())
            with fdb.transaction(write=True) as db:
                db.execute("INSERT INTO members(id,user_id,name,relationship,created_at,updated_at) "
                           "VALUES (?,?,'空事件成员','father',1,1)", (member_id, ident.LOCAL[0]))
            result = life_events.dispatch("POST", "events/impact", {
                "memberId": member_id, "region": "佛山市", "scope": "confirmed"})
            self.assertEqual(result["results"], [])
            self.assertIn("不代表", result["disclaimer"])

    def test_ai_unavailable_does_not_affect_rule_engine_loop(self):
        """事件驱动发现链路完全不依赖 AI（无 DeepSeek Key 也必须可用）。"""
        import os
        saved = os.environ.pop("DEEPSEEK_API_KEY", None)
        try:
            with ident.scope(ident.LOCAL):
                event = life_events.dispatch("POST", "events", {
                    "memberId": _shared["member"], "eventType": "hospital_expense",
                    "description": "住院自付较高。", "region": "佛山市"})["event"]
                life_events.dispatch("POST", "events/impact", {
                    "memberId": _shared["member"], "region": "佛山市", "scope": "confirmed"})
                with self.assertRaises(api.FollowupError) as rejected:
                    life_events.dispatch("POST", "events/impact", {
                        "memberId": _shared["member"], "region": "佛山市", "scope": "all"})
                self.assertEqual(rejected.exception.code, "invalid_scope")
                life_events.dispatch("POST", f"events/{event['id']}/confirm", {"userConfirmed": True})
                result = life_events.dispatch("POST", "events/impact", {
                    "memberId": _shared["member"], "region": "佛山市", "scope": "confirmed"})
                self.assertGreater(result["total"], 0)
        finally:
            if saved is not None:
                os.environ["DEEPSEEK_API_KEY"] = saved

    def test_withdrawn_event_excluded_from_analysis(self):
        with ident.scope(ident.LOCAL):
            event = life_events.dispatch("POST", "events", {
                "memberId": _shared["member"], "eventType": "hospital_expense",
                "description": "撤销后不应参与分析。", "region": "佛山市"})["event"]
            life_events.dispatch("POST", f"events/{event['id']}/withdraw", {"action": "withdraw"})
            impact = life_events.dispatch("POST", "events/impact", {
                "memberId": _shared["member"], "region": "佛山市", "scope": "confirmed"})
            self.assertNotIn(event["id"], impact["eventsConsidered"])


class SessionExpiry(unittest.TestCase):
    def test_expired_session_rejected(self):
        import os
        os.environ["PF_FOLLOWUP_ACCESS_TOKEN"] = "x" * 40
        try:
            cookie_value = issue("x" * 40, 20000)
            self.assertTrue(cookie_value)
            name_value = cookie_value.split(";", 1)[0]
            self.assertTrue(authorized(f"{name_value.split('=')[0]}={name_value.split('=')[1]}", 20000))
            # 伪造过期时间（签名不匹配 → 拒绝）
            name, value = name_value.split("=")
            expires, _ = value.split(".", 1)
            expired = f"{name}={int(expires) - 100000}.deadbeef"
            self.assertFalse(authorized(expired, 20000))
        finally:
            del os.environ["PF_FOLLOWUP_ACCESS_TOKEN"]


class IdempotentRetry(unittest.TestCase):
    def test_same_operation_id_never_duplicates(self):
        """网络重试场景：同一 operationId 重放返回首次响应，不产生第二条记录。"""
        with ident.scope(ident.LOCAL):
            operation_id = str(uuid4())
            body = {"memberId": _shared["member"], "eventType": "income_drop",
                    "description": "幂等重试事件。", "region": "佛山市", "operationId": operation_id}
            first = life_events.dispatch("POST", "events", body)
            second = life_events.dispatch("POST", "events", body)
            self.assertEqual(first["event"]["id"], second["event"]["id"])
            listing = life_events.dispatch("GET", "events", {}, query={"memberId": _shared["member"]})
            self.assertEqual(len([row for row in listing["events"] if row["description"] == "幂等重试事件。"]), 1)


if __name__ == "__main__":
    unittest.main()
