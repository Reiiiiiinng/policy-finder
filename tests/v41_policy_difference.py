# -*- coding: utf-8 -*-
"""比较冻结基线与修复后 Oracle 实际命中；预期仍只由独立 Oracle 决定。"""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def hit(record, phase, policy_id):
    view = record.get(phase) or record.get("before") or {}
    return policy_id in (view.get("results") or {})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--after", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    baseline = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
    after = json.loads(Path(args.after).read_text(encoding="utf-8"))
    oracle_path = ROOT / "tests" / "fixtures" / "v41_policy_oracle.json"
    oracle_raw = oracle_path.read_bytes()
    oracle = json.loads(oracle_raw)
    if baseline["oracleSha256"] != hashlib.sha256(oracle_raw).hexdigest() or after["oracleSha256"] != baseline["oracleSha256"]:
        raise SystemExit("Oracle 哈希不一致，拒绝生成差异报告")
    if after["failures"]:
        raise SystemExit("修复后 Oracle 仍有失败，拒绝标记通过")
    before_by_id = {row["oracleId"]: row for row in baseline["records"]}
    after_by_id = {row["oracleId"]: row for row in after["records"]}
    rows = []
    coverage = {}
    for case in oracle["cases"]:
        oracle_id = case["oracleId"]
        before = before_by_id[oracle_id]
        current = after_by_id[oracle_id]
        expected = case.get("expectedAfter", case["expected"])
        phase = "afterDecision" if case.get("confirmScenes") else "before"
        for policy_id, wanted in expected.items():
            old_hit = hit(before, "before", policy_id)
            new_hit = hit(current, phase, policy_id)
            change = ("retained" if old_hit and new_hit else "removed" if old_hit else
                      "added" if new_hit else "still_absent")
            row = {"oracleId":oracle_id, "policyId":policy_id, "expected":wanted,
                   "beforeHit":old_hit, "afterHit":new_hit, "change":change,
                   "beforeScenes":before["before"]["results"].get(policy_id, {}).get("matchedScenes", []),
                   "afterScenes":current[phase]["results"].get(policy_id, {}).get("matchedScenes", []),
                   "rationale":case["rationale"]}
            rows.append(row)
            item = coverage.setdefault(policy_id, {"cases":0, "expectedHits":0, "retainedExpected":0,
                                                   "unexpected":0})
            item["cases"] += 1
            if wanted == "hit":
                item["expectedHits"] += 1
                item["retainedExpected"] += int(new_hit)
            item["unexpected"] += int(new_hit != (wanted == "hit"))
    expected_hits = sum(item["expectedHits"] for item in coverage.values())
    retained = sum(item["retainedExpected"] for item in coverage.values())
    unexpected = sum(item["unexpected"] for item in coverage.values())
    summary = {"policyCoverage":len(coverage), "cases":len(oracle["cases"]),
               "expectedHits":expected_hits, "retainedExpectedHits":retained,
               "expectedRetentionRate":retained / expected_hits if expected_hits else 0,
               "unexpectedResults":unexpected,
               "removed":sum(row["change"] == "removed" for row in rows),
               "added":sum(row["change"] == "added" for row in rows),
               "retained":sum(row["change"] == "retained" for row in rows),
               "passed":len(coverage) == 17 and unexpected == 0 and retained == expected_hits}
    report = {"oracleVersion":oracle["version"], "oracleSha256":baseline["oracleSha256"],
              "baselineCodeSha":baseline["codeSha"], "afterCodeSha":after["codeSha"],
              "summary":summary, "coverage":coverage, "rows":rows}
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# V4.1 17 条政策推荐差异报告", "",
             f"- Oracle：`{oracle['version']}` / `{baseline['oracleSha256']}`",
             f"- 修复前提交：`{baseline['codeSha']}`", f"- 修复后提交：`{after['codeSha']}`",
             f"- 政策覆盖：**{len(coverage)}/17**；场景：**{len(oracle['cases'])}**",
             f"- 应保留命中：**{retained}/{expected_hits}**；非预期结果：**{unexpected}**",
             f"- 保留：**{summary['retained']}**；移除：**{summary['removed']}**；新增：**{summary['added']}**", "",
             "## 有变化的命中", "", "| Oracle | 政策 | 变化 | 修复前场景 | 修复后场景 | 独立理由 |",
             "|---|---|---|---|---|---|"]
    for row in rows:
        if row["change"] in ("removed", "added"):
            lines.append("| {oracleId} | {policyId} | {change} | {beforeScenes} | {afterScenes} | {rationale} |".format(
                **{**row, "beforeScenes":"、".join(row["beforeScenes"]) or "—",
                   "afterScenes":"、".join(row["afterScenes"]) or "—"}))
    lines += ["", "## 逐政策覆盖", "", "| 政策 | Oracle 数 | 应命中 | 实际符合 | 非预期 |",
              "|---|---:|---:|---:|---:|"]
    for policy_id, item in coverage.items():
        lines.append(f"| {policy_id} | {item['cases']} | {item['expectedHits']} | "
                     f"{item['retainedExpected']} | {item['unexpected']} |")
    target.with_suffix(".md").write_text("\n".join(lines)+"\n", encoding="utf-8")
    print(json.dumps({"output":str(target), "markdown":str(target.with_suffix('.md')),
                      "summary":summary}, ensure_ascii=False))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
