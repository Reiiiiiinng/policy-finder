"""V4.1 三类待核集合、去重完整性、分层和下一步测试。"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import policy_engine as engine


class PendingEvidence(unittest.TestCase):
    def policy(self, policy_id):
        for db in engine.DATABASES.values():
            catalogue = engine.load_database(db)
            found = engine.find_policy(catalogue, policy_id)
            if found:
                return found
        raise AssertionError(policy_id)

    def profile(self, region, scene, age=70, **facts):
        profile = engine.build_profile(text="", age=age, region=region)
        profile["scenes"] = [scene]
        profile.update(facts)
        return profile

    def test_health_missing_information_drives_pending_and_next(self):
        result = engine.score_policy(self.policy("gz_elderly_007"), self.profile("广州市", "年龄增长"))
        pending = result["pending_evidence"]
        self.assertGreaterEqual(len(pending["user_facts"]), 3)
        self.assertNotEqual(result["tier"], "强相关")
        self.assertNotIn("条件均已满足", result["next_step"])
        self.assertIn("用户信息", result["next_step"])
        self.assertEqual(result["pending_summary"]["qualification_total"],
                         result["evidence"]["pending_count"])

    def test_conditions_other_prevent_strong_and_are_not_hidden(self):
        result = engine.score_policy(self.policy("fs_care_001"),
                                     self.profile("佛山市", "需要长期照护", age=80))
        conditions = result["pending_evidence"]["policy_conditions"]
        self.assertEqual(len(conditions), 3)
        self.assertEqual({row["category"] for row in conditions}, {"policy_condition_pending"})
        self.assertNotEqual(result["tier"], "强相关")
        self.assertIn("3 项政策资格条件", result["next_step"])
        self.assertNotIn("条件均已满足", result["next_step"])

    def test_same_text_across_categories_is_retained_and_raw_ids_survive_dedup(self):
        policy = {
            "policy_id": "synthetic_pending", "policy_name": "合成待核测试", "category": "测试",
            "region": {"scope": "广州市"}, "life_scenes": ["需要照护"],
            "conditions": {"age_min": None, "other": ["同一待核事项", "同一待核事项"]},
            "missing_information": ["同一待核事项", "同一待核事项"],
            "match": {"scene_signals": ["需要照护"]},
            "source": {"department": "测试部门", "official_url": "https://www.gz.gov.cn/test"},
            "verification": {"status": "to_verify"},
            "validity": {"status": "active", "effective_from": "2025-01-01", "expires_at": "2030-01-01"},
        }
        result = engine.score_policy(policy, self.profile("广州市", "需要照护"))
        pending = result["pending_evidence"]
        self.assertEqual(len(pending["policy_conditions"]), 1)
        self.assertEqual(len(pending["user_facts"]), 1)
        self.assertEqual(len(pending["policy_conditions"][0]["rawItemIds"]), 2)
        self.assertEqual(len(pending["user_facts"][0]["rawItemIds"]), 2)
        self.assertNotEqual(pending["policy_conditions"][0]["category"],
                            pending["user_facts"][0]["category"])
        self.assertGreaterEqual(len(pending["official_sources"]), 1)

    def test_only_all_checkable_conditions_met_can_show_satisfied(self):
        policy = {
            "policy_id": "synthetic_met", "policy_name": "合成已满足测试", "category": "测试",
            "region": {"scope": "广州市"}, "conditions": {"age_min": 65, "other": []},
            "missing_information": [], "match": {"scene_signals": ["需要照护"]},
            "source": {"department": "广州市民政局", "official_url": "https://www.gz.gov.cn/test"},
            "verification": {"status": "verified", "checked_at": "2026-12-01"},
            "validity": {"status": "active", "effective_from": "2025-01-01", "expires_at": "2030-01-01"},
        }
        result = engine.score_policy(policy, self.profile("广州市", "需要照护"))
        self.assertEqual(result["tier"], "强相关")
        self.assertEqual(result["pending_summary"]["qualification_total"], 0)
        self.assertIn("当前可核对条件已满足", result["next_step"])
        self.assertIn("以核定为准", result["next_step"])

    def test_official_source_pending_is_separate_and_blocks_ready_next_step(self):
        policy = {
            "policy_id": "synthetic_source", "policy_name": "合成来源测试", "category": "测试",
            "region": {"scope": "广州市"}, "conditions": {"age_min": 65, "other": []},
            "missing_information": [], "match": {"scene_signals": ["需要照护"]},
            "source": {"department": "", "official_url": ""}, "verification": {"status": "to_verify"},
            "validity": {"status": "unknown"},
        }
        result = engine.score_policy(policy, self.profile("广州市", "需要照护"))
        pending = result["pending_evidence"]
        self.assertEqual(pending["user_facts"], [])
        self.assertEqual(pending["policy_conditions"], [])
        self.assertEqual(len(pending["official_sources"]), 3)
        self.assertIn("先核验", result["next_step"])
        self.assertNotIn("可进入办理准备", result["next_step"])

    def test_hard_condition_behavior_is_unchanged(self):
        result = engine.score_policy(self.policy("gz_elderly_007"),
                                     self.profile("广州市", "年龄增长", age=60))
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
