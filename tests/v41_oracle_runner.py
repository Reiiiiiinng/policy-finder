# -*- coding: utf-8 -*-
"""V4.1 独立政策 Oracle 执行器。

预期只来自 tests/fixtures/v41_policy_oracle.json；本文件不生成或修改 Oracle。
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import followup_db as fdb
import life_events
from followup_identity import LOCAL, scope


def pending_texts(result):
    pending = result.get("pending_evidence") or {}
    texts = []
    if isinstance(pending, dict) and pending:
        for group in ("user_facts", "policy_conditions"):
            for item in pending.get(group, []) or []:
                texts.append(str(item.get("text") or ""))
    else:
        for item in result.get("missing_information", []) or []:
            texts.append(str(item))
        for item in (result.get("evidence") or {}).get("policy_conditions", []) or []:
            if (item.get("state") or "unknown") in ("unknown", "unmet", "failed", "official_required"):
                texts.extend(str(item.get(key) or "") for key in ("label", "requirement"))
    return texts


def summarize(response):
    results = {}
    for row in response.get("results", []) or []:
        results[row["policy_id"]] = {
            "matchedScenes": row.get("matched_scenes", []),
            "tier": row.get("tier"),
            "status": row.get("status"),
            "nextStep": row.get("next_step"),
            "pendingTexts": pending_texts(row),
        }
    return {
        "eventsConsidered": response.get("eventsConsidered", []),
        "scenes": response.get("scenes", []),
        "negatedScenes": response.get("negatedScenes", []),
        "sceneConflicts": response.get("sceneConflicts", []),
        "emptyReason": response.get("emptyReason"),
        "results": results,
    }


def evaluate(case, actual, expected, phase):
    failures = []
    for policy_id, wanted in expected.items():
        hit = policy_id in actual["results"]
        if hit != (wanted == "hit"):
            failures.append(f"{phase}:{policy_id} 预期 {wanted}，实际 {'hit' if hit else 'no_hit'}")
    scenes = set(actual["scenes"])
    for scene in case.get("requiredScenes", []) or []:
        if scene not in scenes:
            failures.append(f"{phase}:缺少明确场景 {scene}")
    for scene in case.get("forbiddenScenes", []) or []:
        if scene in scenes:
            failures.append(f"{phase}:出现禁止场景 {scene}")
    for text in case.get("requiredPending", []) or []:
        policy_ids = [pid for pid in expected if expected[pid] == "hit"]
        for policy_id in policy_ids:
            row = actual["results"].get(policy_id)
            if row and not any(text in candidate for candidate in row["pendingTexts"]):
                failures.append(f"{phase}:{policy_id} 丢失待核项 {text}")
    return failures


def apply_decisions(event, case):
    current = event
    for scene in case.get("confirmScenes", []) or []:
        current = life_events.dispatch(
            "POST", f"events/{current['id']}/scenes",
            {"region": case["region"], "scene": scene, "decision": "confirmed",
             "expectedRevision": current["revision"]},
        )["event"]
    return current


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--allow-fail", action="store_true")
    args = parser.parse_args()
    oracle_path = ROOT / "tests" / "fixtures" / "v41_policy_oracle.json"
    raw = oracle_path.read_bytes()
    oracle = json.loads(raw)
    records = []
    failures = []
    with TemporaryDirectory() as directory:
        path = fdb.initialize(Path(directory) / "oracle.db")
        fdb.bind_preview_database(path)
        for case in oracle["cases"]:
            member_id = str(uuid4())
            with fdb.transaction(path, write=True) as connection:
                connection.execute(
                    "INSERT INTO members(id,user_id,name,relationship,created_at,updated_at) "
                    "VALUES (?,?,'Oracle成员','father',1,1)", (member_id, LOCAL[0]))
            with scope(LOCAL):
                created = life_events.dispatch("POST", "events", {
                    "memberId": member_id, "eventType": case["eventType"],
                    "description": case["description"], "region": case["region"],
                    "source": "user_stated",
                })["event"]
                confirmed = life_events.dispatch(
                    "POST", f"events/{created['id']}/confirm", {"userConfirmed": True})["event"]
                body = {"memberId": member_id, "region": case["region"],
                        "age": case.get("age"), "facts": case.get("facts", {}),
                        "scope": "confirmed", "eventOnly": True}
                before = summarize(life_events.dispatch("POST", "events/impact", body))
                record = {"oracleId": case["oracleId"], "region": case["region"],
                          "before": before, "afterDecision": None, "decisionUnsupported": False}
                case_failures = evaluate(case, before, case["expected"], "before")
                if case.get("confirmScenes"):
                    try:
                        confirmed = apply_decisions(confirmed, case)
                        after = summarize(life_events.dispatch("POST", "events/impact", body))
                        record["afterDecision"] = after
                        case_failures += evaluate(case, after, case["expectedAfter"], "afterDecision")
                    except Exception as error:
                        record["decisionUnsupported"] = True
                        case_failures.append(f"afterDecision:场景确认不可用 {type(error).__name__}")
                record["failures"] = case_failures
                records.append(record)
                failures.extend(f"{case['oracleId']}:{item}" for item in case_failures)
        fdb._preview_database = None
    try:
        code_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    except Exception:
        code_sha = "unknown"
    output = {
        "oracleVersion": oracle["version"],
        "oracleSha256": hashlib.sha256(raw).hexdigest(),
        "codeSha": code_sha,
        "policyCoverage": 17,
        "caseCount": len(records),
        "records": records,
        "failures": failures,
    }
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"output": str(target), "cases": len(records),
                      "failures": len(failures), "oracleSha256": output["oracleSha256"]}, ensure_ascii=False))
    for failure in failures:
        print("FAIL", failure)
    return 1 if failures and not args.allow_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
