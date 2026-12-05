"""确定性的生活事件场景语义：直接事实、明确否定与逐项系统推断。"""
import json

import policy_engine as engine

RULE_ID = "life-event-scene-map"
RULE_VERSION = "v41.1"


def _spec(label, direct, inferred, fields):
    scenes = {region: sorted(set(direct.get(region, [])) | set(inferred.get(region, [])))
              for region in ("广州市", "佛山市")}
    return {"label": label, "direct": direct, "inferred": inferred,
            "scenes": scenes, "fields": fields}


EVENT_TYPES = {
    "retirement": _spec("退休", {"广州市": [], "佛山市": []},
                        {"广州市": ["经济压力"], "佛山市": ["收入偏低", "家庭经济困难"]},
                        ["family_economic"]),
    "age_stage": _spec("年龄达到特定阶段", {"广州市": ["年龄增长"], "佛山市": []},
                       {"广州市": [], "佛山市": []}, []),
    "income_drop": _spec("家庭收入下降", {"广州市": [], "佛山市": []},
                         {"广州市": ["经济压力"],
                          "佛山市": ["收入偏低", "家庭经济困难", "突发生活困难"]},
                         ["family_economic"]),
    "illness": _spec("家庭成员患病", {"广州市": ["医疗护理压力"], "佛山市": []},
                     {"广州市": [], "佛山市": ["长期服药", "门诊特定病种", "照护压力"]},
                     ["insurance", "expense_scope"]),
    "hospital_expense": _spec("住院或较高医疗支出", {"广州市": ["医疗护理压力"], "佛山市": []},
                              {"广州市": [], "佛山市": ["住院自付高", "大病医疗支出"]},
                              ["insurance", "expense_scope"]),
    "mobility_decline": _spec("行动能力下降", {"广州市": ["行动不便", "身体能力下降"], "佛山市": []},
                              {"广州市": ["跌倒风险"], "佛山市": ["照护压力"]}, ["disability"]),
    "long_term_care": _spec("需要长期照护", {"广州市": ["需要照护"], "佛山市": ["需要长期照护"]},
                            {"广州市": ["长期卧床"],
                             "佛山市": ["长期卧床", "照护压力", "洗澡不便"]}, ["disability"]),
    "living_alone_change": _spec("独居或家庭照护人员变化", {"广州市": [], "佛山市": []},
                                 {"广州市": ["独居", "子女无法陪伴"], "佛山市": ["照护压力"]}, []),
    "unemployment": _spec("失业", {"广州市": [], "佛山市": []},
                          {"广州市": ["经济压力"],
                           "佛山市": ["收入偏低", "家庭经济困难", "突发生活困难"]},
                          ["family_economic"]),
    "household_change": _spec("家庭成员新增或减少", {"广州市": [], "佛山市": []},
                              {"广州市": [], "佛山市": ["突发生活困难"]}, []),
    "relocation": _spec("居住地变化", {"广州市": [], "佛山市": []},
                        {"广州市": [], "佛山市": []}, ["hukou"]),
    "memory_decline": _spec("记忆或认知变化", {"广州市": ["记忆下降"], "佛山市": []},
                            {"广州市": [], "佛山市": ["照护压力"]}, []),
    "meal_difficulty": _spec("吃饭困难", {"广州市": ["吃饭困难"], "佛山市": []},
                             {"广州市": [], "佛山市": ["照护压力"]}, []),
}

EXTRA_PHRASES = {
    "住院自付高": ["自付费用较高", "自付较高", "个人负担较高"],
    "身体能力下降": ["身体能力下降", "身体机能下降"],
    "照护压力": ["照护压力", "照顾压力", "照护负担", "照顾负担"],
    "洗澡不便": ["洗澡不便", "洗澡困难", "无法洗澡", "不能洗澡", "需要助浴"],
}
NEGATION_EQUIVALENTS = {
    "收入下降": ["收入偏低", "家庭经济困难", "经济压力"],
    "收入减少": ["收入偏低", "家庭经济困难", "经济压力"],
    "收入降低": ["收入偏低", "家庭经济困难", "经济压力"],
    "经济困难": ["家庭经济困难", "经济压力"],
}


def _row_value(row, key, default=None):
    return row[key] if key in row.keys() else default


def _explicit_and_negated(description, catalogue_scenes):
    explicit = set(engine.detect_scenes(description)) & catalogue_scenes
    negated = set()
    phrases = {scene: list(words) for scene, words in engine.SCENE_KEYWORDS.items()}
    for scene, words in EXTRA_PHRASES.items():
        phrases.setdefault(scene, []).extend(words)
    for scene, words in phrases.items():
        if scene not in catalogue_scenes:
            continue
        for word in words:
            if engine._has_word(description, word) and engine._negated(description, word):
                negated.add(scene)
            elif (scene in EXTRA_PHRASES and engine._has_word(description, word)
                  and not engine._superseded(description, word)):
                explicit.add(scene)
    for phrase, scenes in NEGATION_EQUIVALENTS.items():
        if phrase in description and engine._negated(description, phrase):
            negated.update(scene for scene in scenes if scene in catalogue_scenes)
    return explicit - negated, negated


def _decisions(row):
    try:
        value = json.loads(_row_value(row, "scene_decisions_json", "{}") or "{}")
        return value if isinstance(value, dict) else {}
    except (TypeError, json.JSONDecodeError):
        return {}


def _provenance(row, region, scene):
    return {
        "evidenceKind": "system_inference",
        "ruleId": RULE_ID,
        "ruleVersion": RULE_VERSION,
        "inputEvents": [{"eventId": row["id"], "revision": row["revision"]}],
        "inputFacts": [{"eventId": row["id"], "fields": ["eventType", "description"]}],
        "memberId": row["member_id"],
        "scene": scene,
        "region": region,
        "generatedAt": str(row["updated_at"]),
    }


def analyze_events(event_rows, region, catalogue):
    """返回有效场景、贡献事件、待确认推断、否定与冲突；不调用 AI。"""
    catalogue_scenes = {
        scene for policy in catalogue["policies"]
        for scene in (policy.get("match") or {}).get("scene_signals", [])
    }
    active = set()
    contributors = {}
    negative_contributors = {}
    all_negated = set()
    review = []
    for row in event_rows:
        if row["withdrawn_at"] is not None or (row["region"] and row["region"] != region):
            continue
        explicit, negated = _explicit_and_negated(row["description"], catalogue_scenes)
        spec = EVENT_TYPES.get(row["event_type"], {})
        direct = set(spec.get("direct", {}).get(region, [])) & catalogue_scenes
        row_active = (explicit | direct) - negated
        active.update(row_active)
        for scene in row_active:
            contributors.setdefault(scene, []).append(row["id"])
        for scene in negated:
            negative_contributors.setdefault(scene, []).append(row["id"])
        all_negated.update(negated)
        decisions = _decisions(row)
        for scene in spec.get("inferred", {}).get(region, []):
            if scene not in catalogue_scenes or scene in row_active or scene in negated:
                continue
            key = f"{region}:{scene}"
            stored = decisions.get(key) or {}
            decision = stored.get("decision") if isinstance(stored, dict) else None
            provenance = stored.get("provenance") if isinstance(stored, dict) else None
            if not isinstance(provenance, dict) or provenance.get("ruleVersion") != RULE_VERSION:
                decision = None
                provenance = _provenance(row, region, scene)
            if decision not in ("confirmed", "rejected"):
                decision = "pending"
            if decision == "confirmed":
                active.add(scene)
                contributors.setdefault(scene, []).append(row["id"])
            review.append({"eventId": row["id"], "region": region, "scene": scene,
                           "decision": decision, "source": "system_inferred",
                           "provenance": provenance, "revision": row["revision"]})
    conflicts = []
    for scene in sorted(active & all_negated):
        conflicts.append({"scene": scene, "eventIds": sorted(set(contributors.get(scene, []))),
                          "negativeEventIds": sorted(set(negative_contributors.get(scene, [])))})
        active.remove(scene)
        contributors.pop(scene, None)
    return {"scenes": active, "contributors": contributors, "sceneReview": review,
            "negatedScenes": sorted(all_negated), "sceneConflicts": conflicts}
