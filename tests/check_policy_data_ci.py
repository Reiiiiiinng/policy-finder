# -*- coding: utf-8 -*-
"""CI 离线政策数据质量门禁（广州 10 + 佛山 7 = 17 条，纯离线、无联网抓取）。

与 pr3_review/check_policy_data_release.py 同口径的精简稳定版：
只保留结构、ID、URL 官方域名、状态词表与 007/008 关键内容断言；
不含实时官方来源可访问性检查（那属于定期独立核验，不适合每次 CI）。
"""
import json, re, sys, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
checks = []
def chk(name, ok, detail=""):
    checks.append((name, bool(ok), detail))

gz = json.load(open(os.path.join(ROOT, "data/guangzhou_elderly_policy_v1.1.json"), encoding="utf-8"))
fs = json.load(open(os.path.join(ROOT, "data/foshan_medical_assistance_v1.json"), encoding="utf-8"))

# ---------- 广州 ----------
pol = gz["policies"]
chk("广州 last_verified_at 格式", bool(re.match(r"^\d{4}-\d{2}-\d{2}$", gz.get("last_verified_at",""))))
chk("广州 政策数量=10", len(pol)==10, str(len(pol)))
ids = [p.get("policy_id") for p in pol]
chk("广州 ID 唯一", len(set(ids))==len(ids) and all(ids))
req = ["policy_id","policy_name","category","service_type","region","life_scenes","target_people",
       "description","conditions","match","missing_information","ai_reason","service_note",
       "application_process","source","verification","risk_notice","keywords","scene_reason_map"]
for p in pol:
    pid = p.get("policy_id")
    miss = [f for f in req if f not in p]
    chk(f"{pid} 19 项必需字段齐全", not miss, ",".join(miss))
    v = p.get("verification", {})
    st = v.get("status")
    chk(f"{pid} status 合法", st in ("verified","待核验"), str(st))
    if st == "verified":
        chk(f"{pid} checked_at 格式", bool(re.match(r"^\d{4}-\d{2}-\d{2}$", v.get("checked_at",""))))
        chk(f"{pid} note 非空", bool(v.get("note")))
    chk(f"{pid} risk_notice 存在", bool(p.get("risk_notice")))
    src = p.get("source", {})
    urls = [src.get("official_url","")] + re.findall(r"https?://[^\s）)\"]+", str(src.get("related_document","")))
    chk(f"{pid} URL 均 https 官方域名", all(u.startswith("https://") and ("gov.cn" in u) for u in urls))

p8 = next(p for p in pol if p["policy_id"]=="gz_elderly_008")
ar8 = "".join(p8.get("ai_reason", []))
chk("008 无未核验旧文案", "尚未核验" not in ar8)
chk("008 筛查不构成医疗诊断", "筛查不构成医疗诊断" in p8.get("risk_notice",""))

# ---------- 佛山 ----------
fp = fs["policies"]
chk("佛山 政策数量=7", len(fp)==7, str(len(fp)))
fids = [p.get("policy_id") for p in fp]
chk("佛山 ID 唯一", len(set(fids))==len(fids) and all(fids))
fs_req = ["policy_id","policy_name","policy_level","region","category","target_people","description",
          "life_scenes","conditions","match","ai_reason","application_process","source","validity","verification"]
for p in fp:
    pid = p.get("policy_id")
    miss = [f for f in fs_req if f not in p]
    chk(f"{pid} 15 项必需字段齐全", not miss, ",".join(miss))
    v = p.get("verification", {})
    st = v.get("status")
    chk(f"{pid} status 合法", st in ("verified","待核验"), str(st))
    chk(f"{pid} 办理路径存在", bool(p.get("channels") or p.get("application_process")))
    src = p.get("source", {})
    urls = [src.get("official_url","")] + re.findall(r"https?://[^\s）)\"]+", str(src.get("related_document","")))
    chk(f"{pid} URL 均 gov.cn 官方域名", all(("gov.cn" in u) and u.startswith("http") for u in urls))

# ---------- 全目录 ----------
all_ids = ids + fids
chk("全目录 17 条且唯一", len(all_ids)==17 and len(set(all_ids))==17, str(len(all_ids)))

fails = [c for c in checks if not c[1]]
print(f"CI 数据校验: {len(checks)} 项  通过 {len(checks)-len(fails)}  失败 {len(fails)}")
for name, ok, detail in checks:
    print(("PASS " if ok else "FAIL "), name, ("| "+str(detail)) if (detail and not ok) else "")
sys.exit(1 if fails else 0)