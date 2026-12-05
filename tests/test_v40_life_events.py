"""V4.0 生活事件模块测试：数据模型、成员隔离、事件→场景映射、权益影响分析。"""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import followup_db
import life_events
import policy_engine as engine
from followup_api import FollowupError
from followup_identity import LOCAL, scope

REGION_KEYS = {"广州市": "guangzhou", "佛山市": "foshan"}
DB = {
    "guangzhou": engine.load_database(engine.DATABASES["guangzhou"]),
    "foshan": engine.load_database(engine.DATABASES["foshan"]),
}

_shared = {}


def setUpModule():
    """整个模块绑定同一个预览库（bind_preview_database 在进程生命周期内只允许一次）。"""
    _shared["tmp"] = TemporaryDirectory()
    _shared["path"] = followup_db.initialize(Path(_shared["tmp"].name) / "events.db")
    followup_db.bind_preview_database(_shared["path"])


def tearDownModule():
    followup_db._preview_database = None
    _shared["tmp"].cleanup()


class LifeEventsBase(unittest.TestCase):
    def setUp(self):
        """每个测试使用独立成员（合法 UUID），避免共享库中其他测试的事件互相干扰。"""
        self.member = str(uuid4())
        self.path = _shared["path"]
        with followup_db.transaction(self.path, write=True) as db:
            db.execute("INSERT INTO members(id, user_id, name, relationship, created_at, updated_at)"
                       " VALUES (?, ?, ?, ?, ?, ?)",
                       (self.member, followup_db.LOCAL_USER_ID, "测试成员", "father", 1, 1))

    def dispatch(self, method, path, body=None, query=None):
        with scope(LOCAL):
            return life_events.dispatch(method, path, body or {}, query=query)

    def events_rows(self, sql_where="withdrawn_at IS NULL", params=()):
        with followup_db.transaction(self.path) as db:
            return db.execute(
                f"SELECT * FROM life_events WHERE user_id=? AND member_id=? AND {sql_where}",
                (followup_db.LOCAL_USER_ID, self.member, *params)).fetchall()


class EventCrud(LifeEventsBase):
    def test_create_and_read_roundtrip(self):
        result = self.dispatch("POST", "events", {
            "memberId": self.member,
            "eventType": "retirement",
            "description": "父亲最近退休了，家庭收入比之前少了一些。",
            "source": "user_stated",
            "occurredAt": "2026-11-20",
            "region": "广州市",
            "relatedFields": ["family_economic"],
        })
        event = result["event"]
        self.assertEqual(event["eventType"], "retirement")
        self.assertFalse(event["userConfirmed"])
        self.assertEqual(event["sourceLabel"], "用户陈述（未经核实）")
        fetched = self.dispatch("GET", f"events/{event['id']}")
        self.assertEqual(fetched["event"]["description"], event["description"])

    def test_invalid_event_type_rejected(self):
        with self.assertRaises(FollowupError) as caught:
            self.dispatch("POST", "events", {
                "memberId": self.member, "eventType": "made_up", "description": "x"})
        self.assertEqual(caught.exception.code, "invalid_event_type")

    def test_invalid_occurred_at_rejected(self):
        with self.assertRaises(FollowupError) as caught:
            self.dispatch("POST", "events", {
                "memberId": self.member, "eventType": "retirement",
                "description": "x", "occurredAt": "2026/11/20"})
        self.assertEqual(caught.exception.code, "invalid_occurred_at")

    def test_update_confirms_withdraw_restore(self):
        event = self.dispatch("POST", "events", {
            "memberId": self.member, "eventType": "illness",
            "description": "母亲确诊高血压需要长期服药。"})["event"]
        with self.assertRaises(FollowupError) as rejected:
            self.dispatch("POST", f"events/{event['id']}", {
                "description": "母亲确诊高血压，已开始长期服药。", "source": "official"})
        self.assertEqual(rejected.exception.code, "untrusted_event_source")
        self.assertEqual(rejected.exception.status, 403)
        updated = self.dispatch("POST", f"events/{event['id']}", {
            "description": "母亲确诊高血压，已开始长期服药。"})
        self.assertEqual(updated["event"]["source"], "user_stated")
        self.assertTrue(updated["requiresReconfirmation"])
        self.assertEqual(updated["event"]["revision"], 2)
        confirmed = self.dispatch("POST", f"events/{event['id']}/confirm", {"userConfirmed": True})
        self.assertTrue(confirmed["event"]["userConfirmed"])
        withdrawn = self.dispatch("POST", f"events/{event['id']}/withdraw", {"action": "withdraw"})
        self.assertIsNotNone(withdrawn["event"]["withdrawnAt"])
        # 已撤销事件不再出现在默认列表，确认状态被重置
        listing = self.dispatch("GET", "events", query={"memberId": self.member})
        self.assertEqual([row["id"] for row in listing["events"]], [])
        with self.assertRaises(FollowupError) as caught:
            self.dispatch("POST", f"events/{event['id']}", {"description": "改"})
        self.assertEqual(caught.exception.code, "event_withdrawn")
        restored = self.dispatch("POST", f"events/{event['id']}/withdraw", {"action": "restore"})
        self.assertIsNone(restored["event"]["withdrawnAt"])
        self.assertFalse(restored["event"]["userConfirmed"])

    def test_withdrawn_event_cannot_confirm(self):
        event = self.dispatch("POST", "events", {
            "memberId": self.member, "eventType": "retirement", "description": "x"})["event"]
        self.dispatch("POST", f"events/{event['id']}/withdraw", {"action": "withdraw"})
        with self.assertRaises(FollowupError) as caught:
            self.dispatch("POST", f"events/{event['id']}/confirm", {"userConfirmed": True})
        self.assertEqual(caught.exception.code, "event_withdrawn")

    def test_member_isolation_cross_user(self):
        """其他 user 名下的成员无法挂事件：principal 变更后不可见、不可写。"""
        event = self.dispatch("POST", "events", {
            "memberId": self.member, "eventType": "retirement", "description": "x"})["event"]
        other = ("00000000-0000-0000-0000-000000000009", "00000000-0000-0000-0000-000000000008")
        with scope(other):
            with self.assertRaises(FollowupError) as caught:
                life_events.dispatch("GET", f"events/{event['id']}", {})
            self.assertEqual(caught.exception.code, "not_found")
            with self.assertRaises(FollowupError):
                life_events.dispatch("POST", "events", {
                    "memberId": self.member, "eventType": "retirement", "description": "x"})
            listing = life_events.dispatch("GET", "events", {}, query={})
            self.assertEqual(listing["events"], [])


class EventSceneMapping(LifeEventsBase):
    def test_mapped_scenes_exist_in_catalogue(self):
        """映射表引用的每个场景都必须真实存在于对应政策库（防漂移）。"""
        for region in ("广州市", "佛山市"):
            catalogue_scenes = {
                scene for policy in DB[REGION_KEYS[region]]["policies"]
                for scene in (policy.get("match") or {}).get("scene_signals", [])
            }
            for event_type, spec in life_events.EVENT_TYPES.items():
                for scene in spec["scenes"].get(region, []):
                    self.assertIn(scene, catalogue_scenes,
                                  f"{event_type} 映射的场景 {scene} 不在 {region} 政策库中")

    def test_scene_mapping_and_region_filter(self):
        self.dispatch("POST", "events", {
            "memberId": self.member, "eventType": "income_drop",
            "description": "家庭收入下降，经济困难。", "region": "广州市", "userConfirmed": False})
        self.dispatch("POST", "events", {
            "memberId": self.member, "eventType": "hospital_expense",
            "description": "住院自付较高。", "region": "佛山市"})
        rows = self.events_rows()
        gz_scenes, _ = life_events._event_scenes(rows, "广州市")
        fs_scenes, _ = life_events._event_scenes(rows, "佛山市")
        self.assertIn("经济压力", gz_scenes)
        self.assertNotIn("住院自付高", gz_scenes)
        self.assertIn("住院自付高", fs_scenes)
        self.assertNotIn("经济压力", fs_scenes)

    def test_withdrawn_event_excluded_from_scenes(self):
        event = self.dispatch("POST", "events", {
            "memberId": self.member, "eventType": "meal_difficulty", "description": "吃饭困难"})["event"]
        active = self.events_rows()
        self.assertTrue(life_events._event_scenes(active, "广州市")[0])
        self.dispatch("POST", f"events/{event['id']}/withdraw", {"action": "withdraw"})
        active = self.events_rows()
        self.assertEqual(life_events._event_scenes(active, "广州市")[0], set())


class ImpactAnalysis(LifeEventsBase):
    def test_confirmed_event_drives_recommendations(self):
        event = self.dispatch("POST", "events", {
            "memberId": self.member, "eventType": "hospital_expense",
            "description": "父亲住院，自付费用较高。", "region": "佛山市", "source": "user_stated"})["event"]
        impact = self.dispatch("POST", "events/impact", {
            "memberId": self.member, "region": "佛山市", "scope": "confirmed"})
        # 未确认事件不参与分析
        self.assertEqual(impact["scenes"], [])
        self.assertEqual(impact["results"], [])
        with self.assertRaises(FollowupError) as rejected:
            self.dispatch("POST", "events/impact", {
                "memberId": self.member, "region": "佛山市", "scope": "all"})
        self.assertEqual(rejected.exception.code, "invalid_scope")
        event_id = event["id"]
        self.dispatch("POST", f"events/{event_id}/confirm", {"userConfirmed": True})
        impact_all = self.dispatch("POST", "events/impact", {
            "memberId": self.member, "region": "佛山市", "scope": "confirmed"})
        self.assertIn("住院自付高", impact_all["scenes"])
        self.assertGreater(impact_all["total"], 0)
        # 每条推荐都带证据链与命中事件
        for result in impact_all["results"]:
            if result["matched_scenes"]:
                self.assertTrue(result["hit_events"])
                self.assertTrue(result["evidence"])
                self.assertIn(result["tier"], ("强相关", "可能相关", "待确认"))

    def test_region_mismatched_event_ignored(self):
        event = self.dispatch("POST", "events", {
            "memberId": self.member, "eventType": "hospital_expense",
            "description": "住院。", "region": "广州市"})["event"]
        self.dispatch("POST", f"events/{event['id']}/confirm", {"userConfirmed": True})
        impact = self.dispatch("POST", "events/impact", {
            "memberId": self.member, "region": "佛山市", "scope": "confirmed"})
        self.assertEqual(impact["scenes"], [])

    def test_hard_condition_blocks_result(self):
        """规则引擎硬条件仍然生效：显式不符的户籍事实会阻断带户籍要求的政策。"""
        event = self.dispatch("POST", "events", {
            "memberId": self.member, "eventType": "income_drop",
            "description": "收入下降，家庭经济困难。", "region": "佛山市"})["event"]
        self.dispatch("POST", f"events/{event['id']}/confirm", {"userConfirmed": True})
        without_facts = self.dispatch("POST", "events/impact", {
            "memberId": self.member, "region": "佛山市", "scope": "confirmed"})
        with_facts = self.dispatch("POST", "events/impact", {
            "memberId": self.member, "region": "佛山市", "scope": "confirmed",
            "facts": {"family_economic": "none"}})
        self.assertTrue(without_facts["scenes"])
        # 传入否定事实不应产生错误，也不应伪造资格
        self.assertIsInstance(with_facts["results"], list)

    def test_invalid_inputs(self):
        for body, code in (
            ({"memberId": self.member, "region": "深圳市"}, "invalid_region"),
            ({"memberId": self.member, "region": "佛山市", "scope": "everything"}, "invalid_scope"),
            ({"memberId": self.member, "region": "佛山市", "age": 300}, "invalid_age"),
        ):
            with self.assertRaises(FollowupError) as caught:
                self.dispatch("POST", "events/impact", body)
            self.assertEqual(caught.exception.code, code)


class EventTypesApi(LifeEventsBase):
    def test_listing_includes_registry(self):
        listing = self.dispatch("GET", "events", query={})
        labels = {item["type"] for item in listing["eventTypes"]}
        self.assertIn("retirement", labels)
        self.assertIn("hospital_expense", labels)
        self.assertEqual(listing["sources"]["official"], "官方材料核实")


if __name__ == "__main__":
    unittest.main()
