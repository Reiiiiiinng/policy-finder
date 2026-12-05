"""V4.1 事件状态、否定语义、逐项推断和来源可信度专项测试。"""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import followup_db as fdb
import life_events
import life_event_provenance as provenance
from followup_api import FollowupError
from followup_identity import LOCAL, scope

_shared = {}


def setUpModule():
    _shared["tmp"] = TemporaryDirectory()
    _shared["path"] = fdb.initialize(Path(_shared["tmp"].name) / "credibility.db")
    fdb.bind_preview_database(_shared["path"])


def tearDownModule():
    fdb._preview_database = None
    _shared["tmp"].cleanup()


class CredibilityBase(unittest.TestCase):
    def setUp(self):
        self.member = str(uuid4())
        with fdb.transaction(_shared["path"], write=True) as db:
            db.execute("INSERT INTO members(id,user_id,name,relationship,created_at,updated_at) "
                       "VALUES (?,?,'专项成员','father',1,1)", (self.member, LOCAL[0]))

    def call(self, method, path, body=None, query=None):
        with scope(LOCAL):
            return life_events.dispatch(method, path, body or {}, query=query)

    def create(self, event_type, description, region="佛山市", confirm=True):
        event = self.call("POST", "events", {"memberId": self.member, "eventType": event_type,
                                             "description": description, "region": region})["event"]
        if confirm:
            event = self.call("POST", f"events/{event['id']}/confirm", {"userConfirmed": True})["event"]
        return event

    def impact(self, region="佛山市", age=68, **extra):
        return self.call("POST", "events/impact", {"memberId": self.member, "region": region,
                                                   "age": age, "scope": "confirmed", **extra})

    def audits(self, event_id):
        with fdb.transaction(_shared["path"]) as db:
            return db.execute("SELECT * FROM life_event_audit WHERE event_id=? ORDER BY created_at",
                              (event_id,)).fetchall()


class EventState(CredibilityBase):
    def test_empty_pending_and_age_only_never_produce_event_results(self):
        empty = self.impact(region="广州市", age=70, eventOnly=False)
        self.assertEqual(empty["results"], [])
        self.assertEqual(empty["emptyReason"], "no_confirmed_events")
        event = self.create("retirement", "已经退休。", region="广州市", confirm=False)
        pending = self.impact(region="广州市", age=70)
        self.assertEqual(pending["eventsConsidered"], [])
        self.assertEqual(pending["results"], [])
        with self.assertRaises(FollowupError) as rejected:
            self.impact(region="广州市", scope="all")
        self.assertEqual(rejected.exception.code, "invalid_scope")
        confirmed = self.call("POST", f"events/{event['id']}/confirm", {"userConfirmed": True})
        self.assertEqual(confirmed["event"]["sourceLabel"], "用户陈述（未经核实）")
        result = self.impact(region="广州市", age=70)
        self.assertEqual(result["eventsConsidered"], [event["id"]])
        self.assertEqual(result["results"], [])
        self.assertNotIn("年龄增长", result["scenes"])

    def test_substantive_edits_reset_and_noop_preserves_confirmation(self):
        changes = [
            {"description": "退休后的新事实。"},
            {"eventType": "income_drop"},
            {"occurredAt": "2026-11-02"},
            {"region": "广州市"},
            {"relatedFields": ["insurance"]},
        ]
        for body in changes:
            with self.subTest(body=body):
                self.member = str(uuid4())
                with fdb.transaction(_shared["path"], write=True) as db:
                    db.execute("INSERT INTO members(id,user_id,name,relationship,created_at,updated_at) "
                               "VALUES (?,?,'字段测试','father',1,1)", (self.member, LOCAL[0]))
                event = self.create("retirement", "已经退休。")
                original_revision = event["revision"]
                noop = self.call("POST", f"events/{event['id']}", {"description": "已经退休。"})
                self.assertFalse(noop["changed"])
                self.assertEqual(noop["event"]["revision"], original_revision)
                self.assertTrue(noop["event"]["userConfirmed"])
                updated = self.call("POST", f"events/{event['id']}", body)
                self.assertTrue(updated["requiresReconfirmation"])
                self.assertFalse(updated["event"]["userConfirmed"])
                self.assertEqual(updated["event"]["revision"], original_revision + 1)
                self.assertEqual(self.impact()["eventsConsidered"], [])
                actions = [row["action"] for row in self.audits(event["id"])]
                self.assertIn("content_changed", actions)

    def test_withdraw_refresh_restore_requires_reconfirmation(self):
        event = self.create("meal_difficulty", "老人吃饭困难。", region="广州市")
        self.call("POST", f"events/{event['id']}/withdraw", {"action": "withdraw"})
        default = self.call("GET", "events", query={"memberId": self.member})
        self.assertEqual(default["events"], [])
        included = self.call("GET", "events", query={"memberId": self.member, "includeWithdrawn": "1"})
        self.assertEqual(len(included["events"]), 1)
        restored = self.call("POST", f"events/{event['id']}/withdraw", {"action": "restore"})["event"]
        self.assertIsNone(restored["withdrawnAt"])
        self.assertFalse(restored["userConfirmed"])
        self.assertFalse(restored["analysisEligible"])
        self.assertEqual(self.impact(region="广州市")["eventsConsidered"], [])
        self.call("POST", f"events/{event['id']}/confirm", {"userConfirmed": True})
        self.assertEqual(self.impact(region="广州市")["eventsConsidered"], [event["id"]])
        actions = [row["action"] for row in self.audits(event["id"])]
        self.assertIn("withdraw", actions)
        self.assertIn("restore", actions)


class Semantics(CredibilityBase):
    def test_negative_retirement_and_mixed_medical_description(self):
        self.create("retirement", "已经退休，没有经济困难，也没有收入下降。")
        negative = self.impact()
        self.assertEqual(negative["results"], [])
        self.assertTrue({"家庭经济困难", "收入偏低"} <= set(negative["negatedScenes"]))
        self.assertNotIn("家庭经济困难", negative["scenes"])

    def test_long_care_preserves_negations_and_direct_recommendation(self):
        self.create("long_term_care", "老人需要长期照护，没有长期卧床，也不需要助浴。")
        result = self.impact(age=80)
        self.assertEqual(result["scenes"], ["需要长期照护"])
        self.assertIn("fs_care_001", {row["policy_id"] for row in result["results"]})
        self.assertTrue({"长期卧床", "洗澡不便"} <= set(result["negatedScenes"]))
        self.assertFalse(any(row["scene"] in ("长期卧床", "洗澡不便") for row in result["sceneReview"]))

    def test_inferred_scene_requires_individual_confirmation_and_persists(self):
        event = self.create("income_drop", "家庭收入下降。")
        before = self.impact(age=45)
        self.assertEqual(before["results"], [])
        candidate = next(row for row in before["sceneReview"] if row["scene"] == "收入偏低")
        self.assertEqual(candidate["decision"], "pending")
        self.assertEqual(candidate["provenance"]["evidenceKind"], "system_inference")
        decided = self.call("POST", f"events/{event['id']}/scenes",
                            {"region": "佛山市", "scene": "收入偏低", "decision": "confirmed",
                             "expectedRevision": event["revision"]})
        self.assertEqual(decided["sceneDecision"]["decision"], "confirmed")
        after = self.impact(age=45)
        self.assertEqual(after["scenes"], ["收入偏低"])
        self.assertTrue({"fs_med_002", "fs_med_005"} <= {row["policy_id"] for row in after["results"]})
        self.assertEqual(self.impact(age=45)["scenes"], ["收入偏低"])
        self.assertIn("scene_decision", [row["action"] for row in self.audits(event["id"])])

    def test_explicit_positive_mapping_remains_available(self):
        self.create("hospital_expense", "老人住院，自付费用比较高。")
        result = self.impact()
        self.assertIn("住院自付高", result["scenes"])
        self.assertIn("fs_med_001", {row["policy_id"] for row in result["results"]})


class Provenance(CredibilityBase):
    def test_public_create_and_update_cannot_escalate_source(self):
        for source in ("official", "system_inferred"):
            with self.subTest(source=source):
                with self.assertRaises(FollowupError) as rejected:
                    self.call("POST", "events", {"memberId": self.member, "eventType": "retirement",
                                                 "description": "伪造来源", "source": source})
                self.assertEqual(rejected.exception.status, 403)
        event = self.create("retirement", "正常用户陈述。", confirm=False)
        self.assertEqual(event["sourceLabel"], "用户陈述（未经核实）")
        with self.assertRaises(FollowupError) as rejected:
            self.call("POST", f"events/{event['id']}", {"source": "official"})
        self.assertEqual(rejected.exception.code, "untrusted_event_source")
        with self.assertRaises(FollowupError):
            self.call("POST", "events", {"memberId": self.member, "eventType": "retirement",
                                         "description": "注入证据", "evidence": {"evidenceKind": "family_fact"}})

    def test_trusted_system_inference_is_not_official(self):
        event_id = str(uuid4())
        proof = {"evidenceKind": "system_inference", "ruleId": "life-event-scene-map",
                 "ruleVersion": "v41.1", "inputEvents": [{"eventId": event_id, "revision": 1}],
                 "inputFacts": [{"eventId": event_id, "fields": ["eventType"]}],
                 "scene": "收入偏低", "region": "佛山市", "generatedAt": "2026-12-05T10:00:00+08:00"}
        with scope(LOCAL):
            event = life_events.trusted_dispatch("POST", "events", {
                "eventId": event_id, "memberId": self.member, "eventType": "income_drop",
                "description": "系统根据收入下降生成待确认推断。", "region": "佛山市",
                "source": "system_inferred"}, evidence=proof)["event"]
        self.assertEqual(event["source"], "system_inferred")
        self.assertEqual(event["sourceLabel"], "系统推断（待确认）")
        self.assertNotEqual(event["sourceLabel"], "官方材料核实")
        self.assertEqual(event["sourceEvidence"]["evidenceKind"], "system_inference")

        self.call("POST", f"events/{event_id}/withdraw", {"action": "withdraw"})
        restored = self.call("POST", f"events/{event_id}/withdraw", {"action": "restore"})["event"]
        with scope(LOCAL):
            with self.assertRaises(FollowupError) as stale:
                life_events.trusted_dispatch("POST", f"events/{event_id}",
                                             {"source": "system_inferred"}, evidence=proof)
        self.assertEqual(stale.exception.code, "stale_evidence_revision")
        proof["inputEvents"][0]["revision"] = restored["revision"]
        with scope(LOCAL):
            reviewed = life_events.trusted_dispatch("POST", f"events/{event_id}",
                                                    {"source": "system_inferred"}, evidence=proof)["event"]
        self.assertEqual(reviewed["provenanceStatus"], "current")
        self.assertFalse(reviewed["userConfirmed"])
        confirmed = self.call("POST", f"events/{event_id}/confirm", {"userConfirmed": True})["event"]
        self.assertTrue(confirmed["analysisEligible"])

        # 内容与复核同时变化时，provenance 必须绑定修改后的 revision。
        proof["inputEvents"][0]["revision"] = confirmed["revision"] + 1
        with scope(LOCAL):
            changed = life_events.trusted_dispatch("POST", f"events/{event_id}", {
                "description": "系统根据新的输入事实重新生成推断。", "source": "system_inferred"},
                evidence=proof)
        self.assertTrue(changed["requiresReconfirmation"])
        self.assertFalse(changed["event"]["userConfirmed"])
        self.assertEqual(changed["event"]["sourceEvidence"]["inputEvents"][0]["revision"],
                         changed["event"]["revision"])

    def test_official_requires_real_family_fact_and_rejects_policy_source(self):
        base = {"eventId": str(uuid4()), "memberId": self.member, "eventType": "retirement",
                "description": "没有真实家庭事实证据。", "region": "佛山市", "source": "official"}
        with scope(LOCAL):
            with self.assertRaises(FollowupError) as missing:
                life_events.trusted_dispatch("POST", "events", base)
            self.assertEqual(missing.exception.code, "official_evidence_unavailable")
            with self.assertRaises(FollowupError) as wrong_kind:
                life_events.trusted_dispatch("POST", "events", base,
                                             evidence={"evidenceKind": "policy_source"})
            self.assertEqual(wrong_kind.exception.code, "evidence_kind_mismatch")
            wrong_member = {"evidenceKind": "family_fact", "memberId": str(uuid4()), "eventId": base["eventId"]}
            with self.assertRaises(FollowupError) as wrong_scope:
                life_events.trusted_dispatch("POST", "events", base, evidence=wrong_member)
            self.assertEqual(wrong_scope.exception.code, "evidence_scope_mismatch")

    def test_official_domain_requires_exact_server_whitelist_and_issuer(self):
        valid = "https://www.foshan.gov.cn/gfxwj/policy.html"
        url, host = provenance._official_url(valid, "佛山市医疗保障局")
        self.assertEqual(host, "www.foshan.gov.cn")
        self.assertEqual(url, valid)
        rejected = [
            "http://www.foshan.gov.cn/gfxwj/policy.html",
            "https://www.foshan.gov.cn.evil.example/policy.html",
            "https://www.foshan.gov.cn@evil.example/policy.html",
            "https://evil.example/www.foshan.gov.cn/policy.html",
            "https://www.foshan.gov.cn:8443/policy.html",
        ]
        for value in rejected:
            with self.subTest(value=value), self.assertRaises(FollowupError):
                provenance._official_url(value, "佛山市医疗保障局")
        with self.assertRaises(FollowupError) as wrong_issuer:
            provenance._official_url(valid, "合成机构")
        self.assertEqual(wrong_issuer.exception.code, "untrusted_official_domain")


if __name__ == "__main__":
    unittest.main()
