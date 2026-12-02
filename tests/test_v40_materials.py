"""V4.0 材料复用与政策核验记录测试。"""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import family_materials
import followup_db
import policy_verification
from followup_api import FollowupError
from followup_identity import LOCAL, scope

_shared = {}


def setUpModule():
    _shared["tmp"] = TemporaryDirectory()
    _shared["path"] = followup_db.initialize(Path(_shared["tmp"].name) / "materials.db")
    followup_db.bind_preview_database(_shared["path"])


def tearDownModule():
    followup_db._preview_database = None
    _shared["tmp"].cleanup()


class MaterialsBase(unittest.TestCase):
    def setUp(self):
        self.member = str(uuid4())
        self.other_member = str(uuid4())
        with followup_db.transaction(_shared["path"], write=True) as db:
            for member_id, name in ((self.member, "父亲"), (self.other_member, "母亲")):
                db.execute("INSERT INTO members(id, user_id, name, relationship, created_at, updated_at)"
                           " VALUES (?, ?, ?, ?, ?, ?)",
                           (member_id, followup_db.LOCAL_USER_ID, name, "father", 1, 1))

    def dispatch(self, method, path, body=None, query=None):
        with scope(LOCAL):
            return family_materials.dispatch(method, path, body or {}, query=query)

    def create(self, name="低保证明", member=None, **extra):
        result = self.dispatch("POST", "materials", {
            "memberId": member or self.member, "name": name, **extra})
        return result["material"]


class MaterialCrud(MaterialsBase):
    def test_create_list_update(self):
        material = self.create(purpose="医疗救助申请", prepared=True)
        self.assertTrue(material["prepared"])
        listing = self.dispatch("GET", "materials", query={"memberId": self.member})
        self.assertEqual(len(listing["materials"]), 1)
        updated = self.dispatch("POST", f"materials/{material['id']}", {"needsUpdate": True})
        self.assertTrue(updated["material"]["needsUpdate"])
        self.assertEqual(updated["material"]["revision"], 2)

    def test_name_required(self):
        with self.assertRaises(FollowupError):
            self.create(name="")

    def test_member_isolation(self):
        material = self.create()
        other = ("00000000-0000-0000-0000-000000000009", "00000000-0000-0000-0000-000000000008")
        with scope(other):
            with self.assertRaises(FollowupError) as caught:
                family_materials.dispatch("GET", f"materials/{material['id']}", {})
            self.assertEqual(caught.exception.code, "not_found")
            listing = family_materials.dispatch("GET", "materials", {}, query={})
            self.assertEqual(listing["materials"], [])

    def test_task_link_requires_same_member(self):
        material = self.create()
        plan_id = str(uuid4())
        task_id = str(uuid4())
        with followup_db.transaction(_shared["path"], write=True) as db:
            db.execute("INSERT INTO queries(id, user_id, member_id, actor_member_id, region, mode,"
                       " structured_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (str(uuid4()), followup_db.LOCAL_USER_ID, self.member, self.member,
                        "佛山市", "self", "{}", 1))
            query_id = db.execute("SELECT id FROM queries WHERE user_id=?",
                                  (followup_db.LOCAL_USER_ID,)).fetchone()[0]
            db.execute("INSERT INTO policy_records(policy_id, region, policy_name, source_json)"
                       " VALUES (?, ?, ?, ?)", ("fs-test-policy", "佛山市", "测试政策", "{}"))
            db.execute("INSERT INTO cases(id, user_id, member_id, region, policy_id, intent,"
                       " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (str(uuid4()), followup_db.LOCAL_USER_ID, self.member, "佛山市",
                        "fs-test-policy", "verify", 1, 1))
            case_id = db.execute("SELECT id FROM cases WHERE user_id=?",
                                 (followup_db.LOCAL_USER_ID,)).fetchone()[0]
            db.execute("INSERT INTO plans(id, user_id, member_id, region, created_at, updated_at)"
                       " VALUES (?, ?, ?, ?, ?, ?)",
                       (plan_id, followup_db.LOCAL_USER_ID, self.member, "佛山市", 1, 1))
            db.execute("INSERT INTO plan_tasks(id, plan_id, case_id, requirements_json,"
                       " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                       (task_id, plan_id, case_id, "{}", 1, 1))
        linked = self.dispatch("POST", f"materials/{material['id']}/link-task", {"taskId": task_id})
        self.assertEqual(linked["material"]["taskIds"], [task_id])
        # 母亲成员的事项不能引用父亲的材料
        with followup_db.transaction(_shared["path"], write=True) as db:
            db.execute("INSERT INTO cases(id, user_id, member_id, region, policy_id, intent,"
                       " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (str(uuid4()), followup_db.LOCAL_USER_ID, self.other_member, "佛山市",
                        "fs-test-policy", "verify", 1, 1))
            other_case = db.execute("SELECT id FROM cases WHERE member_id=? AND user_id=?",
                                    (self.other_member, followup_db.LOCAL_USER_ID)).fetchone()[0]
            db.execute("INSERT INTO plans(id, user_id, member_id, region, created_at, updated_at)"
                       " VALUES (?, ?, ?, ?, ?, ?)",
                       (str(uuid4()), followup_db.LOCAL_USER_ID, self.other_member, "佛山市", 1, 1))
            other_plan = db.execute("SELECT id FROM plans WHERE member_id=?",
                                    (self.other_member,)).fetchone()[0]
            db.execute("INSERT INTO plan_tasks(id, plan_id, case_id, requirements_json,"
                       " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                       (str(uuid4()), other_plan, other_case, "{}", 1, 1))
        with followup_db.transaction(_shared["path"]) as db:
            other_task = db.execute(
                "SELECT pt.id FROM plan_tasks pt JOIN plans p ON p.id=pt.plan_id WHERE p.member_id=?",
                (self.other_member,)).fetchone()[0]
        with self.assertRaises(FollowupError) as caught:
            self.dispatch("POST", f"materials/{material['id']}/link-task", {"taskId": other_task})
        self.assertEqual(caught.exception.code, "member_conflict")
        unlinked = self.dispatch("POST", f"materials/{material['id']}/unlink-task", {"taskId": task_id})
        self.assertEqual(unlinked["material"]["taskIds"], [])


class VerificationLog(MaterialsBase):
    def dispatch(self, method, path, body=None, query=None):
        with scope(LOCAL):
            return policy_verification.dispatch(method, path, body or {}, query=query)

    def test_append_and_list(self):
        created = self.dispatch("POST", "policy-verification", {
            "policyId": "gz-elderly-meal", "region": "广州市",
            "newStatus": "verified", "previousStatus": "to_verify",
            "evidenceUrl": "https://www.gz.gov.cn/zwgk/wjk/qbwg/qjfh/page.html",
            "note": "2026-12 复核原文链接可访问。"})
        self.assertEqual(created["record"]["newStatus"], "verified")
        listed = self.dispatch("GET", "policy-verification", query={"policyId": "gz-elderly-meal"})
        self.assertEqual(len(listed["records"]), 1)
        self.assertEqual(listed["records"][0]["note"], "2026-12 复核原文链接可访问。")
        filtered = self.dispatch("GET", "policy-verification",
                                 query={"policyId": "gz-elderly-meal", "region": "佛山市"})
        self.assertEqual(filtered["records"], [])

    def test_invalid_inputs(self):
        for body, code in (
            ({"policyId": "x", "region": "深圳市", "newStatus": "verified"}, "invalid_region"),
            ({"policyId": "x", "region": "广州市", "newStatus": "fake"}, "invalid_status"),
            ({"policyId": "x", "region": "广州市", "newStatus": "verified",
              "evidenceUrl": "ftp://bad"}, "invalid_evidence_url"),
        ):
            with self.assertRaises(FollowupError) as caught:
                self.dispatch("POST", "policy-verification", body)
            self.assertEqual(caught.exception.code, code)

    def test_evidence_url_protocol_whitelist(self):
        """核验依据链接的服务端权威协议白名单（唯一写入点）。

        渲染层的 HTML 属性转义只防属性逃逸、不防协议，因此协议安全必须
        也只能在写入时强制：任何非 http(s) 绝对地址一律拒绝，包括绕过
        前端直接请求 API 的路径（本测试即 API 直连）。
        """
        rejected = [
            "javascript:alert(1)",
            "JAVASCRIPT:alert(1)",
            "JaVaScRiPt:alert(1)",
            "data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==",
            "vbscript:MsgBox(1)",
            "file:///C:/Windows/System32/drivers/etc/hosts",
            "FILE:///C:/x",
            "//example.com/path",
            "/relative/path",
            "relative.html",
            "https:",
            "https://example.com/x javascript:alert(1)",
            "https://example.com/\tjavascript:alert(1)",
            "",
            42,
            "https://" + "a" * 493,
        ]
        for evidence in rejected:
            with self.assertRaises(FollowupError) as caught:
                self.dispatch("POST", "policy-verification", {
                    "policyId": "fs_med_001", "region": "佛山市",
                    "newStatus": "verified", "evidenceUrl": evidence})
            self.assertEqual(caught.exception.code, "invalid_evidence_url", repr(evidence))
        # https 与 http 均允许（产品口径：核验依据可为任意官方来源链接）；
        # 恰好 500 字符的上界合法。
        accepted = [
            "https://www.gz.gov.cn/zwgk/wjk/page.html",
            "http://www.foshan.gov.cn/gfxwj/page.html",
            "https://" + "a" * 492,
        ]
        for evidence in accepted:
            record = self.dispatch("POST", "policy-verification", {
                "policyId": "fs_med_001", "region": "佛山市",
                "newStatus": "verified", "evidenceUrl": evidence})["record"]
            self.assertEqual(record["evidenceUrl"], evidence)


if __name__ == "__main__":
    unittest.main()
