"""P1-10 复用 P1-07 隔离数据库和真实事件、计划测试夹具。"""
from uuid import uuid4

import test_v41_p107 as fixture

setUpModule = fixture.setUpModule
tearDownModule = fixture.tearDownModule


class ChangedConditions(fixture.P107Base):
    def invalidate(self, query_id):
        return self.call("POST", "/api/followup/event-queries/invalidate",
                         {"memberId": self.member, "queryId": query_id})

    def blocked(self, kind, body):
        with self.assertRaises(fixture.api.FollowupError) as error:
            self.command(kind, body)
        self.assertEqual(error.exception.code, "source_stale")

    def test_intents_and_pending_request(self):
        query_id = str(uuid4())
        self.assertEqual(self.invalidate(query_id), self.invalidate(query_id))
        body = {"memberId": self.member, "queryId": query_id}
        self.call("POST", "/api/followup/event-queries", {
            **body, "region": "佛山市", "age": 70, "operationId": str(uuid4())})
        for intent in ("later", "notmatch", "verify"):
            self.blocked("intent", {**body, "intent": intent, "policyId": "fs_med_001",
                                    "expectedRevision": 0})

    def test_plan_review_history_and_new_version(self):
        _, first = self.analysis()
        plan, tasks = self.make_plan(first)
        q = first["queryId"]
        path = "/api/followup/query-history/" + q
        before = self.call("GET", path)
        self.invalidate(q)
        saved = self.call("GET", path)
        self.assertEqual(before["result"], saved["result"])
        self.assertIn("conditions_changed", saved["sourceFreshness"]["reasons"])
        self.blocked("createPlan", {"memberId": self.member, "queryId": q, "ids": ["fs_med_001"]})
        review = {"planId": plan, "taskId": tasks[0]["id"], "memberId": self.member,
                  "policyId": "fs_med_001", "action": "review_submission",
                  "requirementsConfirmed": True, "expectedRevision": tasks[0]["revision"]}
        self.blocked("workflow", review)
        new = self.call("POST", "/api/followup/event-queries", {
            "memberId": self.member, "region": "佛山市", "age": 70,
            "facts": {"hukou": True, "insurance": True}, "previousQueryId": q,
            "expectedVersion": 1, "operationId": str(uuid4())})
        self.assertEqual((new["rootId"], new["version"]), (q, 2))
        self.assertNotEqual(new["queryId"], q)
        current = self.call("GET", "/api/followup/plans/" + plan, {"memberId": self.member})
        review["expectedRevision"] = current["plans"][plan]["tasks"][0]["revision"]
        ready = self.command("workflow", review)["data"]["plans"][plan]["tasks"][0]
        self.assertEqual(ready["stage"], "ready_to_submit")
        self.invalidate(new["queryId"])
        self.blocked("workflow", {**review, "action": "confirm_submission", "submitted": True,
                                  "expectedRevision": ready["revision"], "channel": "线下",
                                  "submittedDate": "2026-12-05"})
