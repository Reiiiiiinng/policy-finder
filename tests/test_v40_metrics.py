"""V4.0 家庭服务效率指标测试（绿智共生）。

验证：口径正确（种类数/引用关系数/复用次数三者区分）、按用户隔离、按成员过滤、
来源标注为系统真实记录。数据通过真实 API 流程构造（查询→意向→计划→材料引用）。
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
import family_materials
import service_metrics

_tmp = TemporaryDirectory()
_shared = {}


def setUpModule():
    path = fdb.initialize(Path(_tmp.name) / "metrics.db")
    _shared["path"] = path
    fdb.bind_preview_database(path)
    user = ident.LOCAL[0]
    _shared["user"] = user
    _shared["self"] = ident.LOCAL[1]
    _shared["A1"] = str(uuid4())
    _shared["A2"] = str(uuid4())
    with fdb.transaction(path, write=True) as db:
        for member_id, name, relation in ((_shared["A1"], "甲", "father"), (_shared["A2"], "乙", "mother")):
            db.execute("INSERT INTO members(id, user_id, name, relationship, created_at, updated_at)"
                       " VALUES (?, ?, ?, ?, 1, 1)", (member_id, user, name, relation))


def tearDownModule():
    fdb._preview_database = None
    _shared.pop("path", None)
    _tmp.cleanup()


def post(path, body):
    return api.dispatch("POST", path, body)


class MetricsAccuracy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with ident.scope(ident.LOCAL):
            cls.query_id = str(uuid4())
            post("/api/followup/queries", {
                "queryId": cls.query_id, "memberId": _shared["A1"], "mode": "family",
                "region": "佛山市", "profile": {"age": 68, "region": "佛山市"},
                "operationId": str(uuid4())})
            post("/api/followup/commands", {
                "type": "intent", "queryId": cls.query_id, "memberId": _shared["A1"],
                "policyId": "fs_med_001", "intent": "verify", "expectedRevision": 0,
                "operationId": str(uuid4())})
            created = post("/api/followup/commands", {
                "type": "createPlan", "queryId": cls.query_id, "memberId": _shared["A1"],
                "ids": ["fs_med_001"], "operationId": str(uuid4())})
            cls.plan_id = created["planId"]
            context = created["data"]["plans"][cls.plan_id]
            cls.task_id = next(task["id"] for task in context["tasks"]
                               if task["policyId"] == "fs_med_001")
            # 甲：两份材料，一份引用到任务（1 条引用关系）
            cls.material_linked = family_materials.dispatch("POST", "materials", {
                "memberId": _shared["A1"], "name": "低保证明", "purpose": "医疗救助"})["material"]
            family_materials.dispatch("POST", "materials", {
                "memberId": _shared["A1"], "name": "住院结算单", "purpose": "医疗救助"})
            family_materials.dispatch("POST", f"materials/{cls.material_linked['id']}/link-task",
                                      {"taskId": cls.task_id})

    def metrics_of(self, member_id=None):
        with ident.scope(ident.LOCAL):
            return service_metrics.compute(member_id)

    def test_baseline_counts_and_scope_semantics(self):
        metrics = self.metrics_of()["metrics"]
        self.assertEqual(metrics["materialTaskLinks"], 1)
        self.assertEqual(metrics["materialsReused"], 0)  # 只引用 1 个事项，不算复用
        self.assertEqual(metrics["reuseExtra"], 0)
        self.assertEqual(metrics["tasksPending"], 1)
        self.assertEqual(metrics["casesVerify"], 1)
        # 建第二个计划（同一成员另一政策）并把同一材料引用过去 → 复用 +1
        with ident.scope(ident.LOCAL):
            query_id = str(uuid4())
            post("/api/followup/queries", {
                "queryId": query_id, "memberId": _shared["A1"], "mode": "family",
                "region": "佛山市", "profile": {"age": 68, "region": "佛山市"},
                "operationId": str(uuid4())})
            post("/api/followup/commands", {
                "type": "intent", "queryId": query_id, "memberId": _shared["A1"],
                "policyId": "fs_med_002", "intent": "verify", "expectedRevision": 0,
                "operationId": str(uuid4())})
            created = post("/api/followup/commands", {
                "type": "createPlan", "queryId": query_id, "memberId": _shared["A1"],
                "ids": ["fs_med_002"], "operationId": str(uuid4())})
            context = created["data"]["plans"][created["planId"]]
            task_id = next(task["id"] for task in context["tasks"]
                           if task["policyId"] == "fs_med_002")
            family_materials.dispatch("POST",
                                      f"materials/{self.material_linked['id']}/link-task",
                                      {"taskId": task_id})
        metrics = self.metrics_of()["metrics"]
        self.assertEqual(metrics["materialTaskLinks"], 2)
        self.assertEqual(metrics["materialsReused"], 1)   # 一份材料被两个事项引用
        self.assertEqual(metrics["reuseExtra"], 1)        # 复用次数 = 2 − 1

    def test_member_filter_scopes_counts(self):
        metrics = self.metrics_of(_shared["A1"])["metrics"]
        self.assertEqual(metrics["materialTaskLinks"], 2)
        # 乙名下没有任何记录
        other = self.metrics_of(_shared["A2"])["metrics"]
        self.assertEqual(other["materialTaskLinks"], 0)
        self.assertEqual(other["casesVerify"], 0)

    def test_response_carries_definitions_and_source_label(self):
        result = self.metrics_of()
        keys = [item["key"] for item in result["definitions"]]
        self.assertEqual(keys, [item["key"] for item in service_metrics.METRIC_DEFINITIONS])
        self.assertIn("系统真实操作记录", result["source"])
        self.assertIn("不含估算与节省量换算", result["source"])

    def test_other_user_sees_nothing(self):
        with ident.scope(("other-user-" + "0" * 8, str(uuid4()))):
            # 其他用户没有成员行，任何 member 过滤都会 404；不过滤则全为 0
            with self.assertRaises(api.FollowupError):
                service_metrics.compute(_shared["A1"])


if __name__ == "__main__":
    unittest.main()
