"""V4.0 家庭生活事件台账与事件驱动权益发现。

设计要点：
- 事件是持久实体（迁移 v7 的 life_events 表），支持新增、修改、确认、撤销与恢复。
- 事件来源必须区分：user_stated（用户陈述）/ system_inferred（系统推断）/
  official（官方材料核实）。用户陈述不等于已核实事实，user_confirmed 由用户显式操作。
- 事件到政策场景的映射是显式白名单（EVENT_TYPES），规则引擎（policy_engine）
  负责全部硬条件检查与分层；本模块不越过引擎产生资格结论。
- 权益影响分析（impact）只调用 engine.match_policies / build_evidence_chain，
  不依赖 DeepSeek；AI 仅在既有页面里做可选解释，不进入本闭环。
"""
import json
import re
from uuid import uuid4

from followup_api import FollowupError, _json, _load, _member, _now, _require, _text, _uuid
from followup_db import transaction
from followup_identity import principal
from v40_support import idempotent_write
import policy_engine as engine

REGION_KEYS = {"广州市": "guangzhou", "佛山市": "foshan"}

EVENT_TYPES = {
    "retirement": {
        "label": "退休",
        "scenes": {
            "广州市": ["经济压力", "年龄增长"],
            "佛山市": ["收入偏低", "家庭经济困难"],
        },
        "fields": ["family_economic"],
    },
    "age_stage": {
        "label": "年龄达到特定阶段",
        "scenes": {
            "广州市": ["年龄增长"],
            "佛山市": [],
        },
        "fields": [],
    },
    "income_drop": {
        "label": "家庭收入下降",
        "scenes": {
            "广州市": ["经济压力"],
            "佛山市": ["收入偏低", "家庭经济困难", "突发生活困难"],
        },
        "fields": ["family_economic"],
    },
    "illness": {
        "label": "家庭成员患病",
        "scenes": {
            "广州市": ["医疗护理压力"],
            "佛山市": ["长期服药", "门诊特定病种", "照护压力"],
        },
        "fields": ["insurance", "expense_scope"],
    },
    "hospital_expense": {
        "label": "住院或较高医疗支出",
        "scenes": {
            "广州市": ["医疗护理压力"],
            "佛山市": ["住院自付高", "大病医疗支出"],
        },
        "fields": ["insurance", "expense_scope"],
    },
    "mobility_decline": {
        "label": "行动能力下降",
        "scenes": {
            "广州市": ["行动不便", "身体能力下降", "跌倒风险"],
            "佛山市": ["照护压力"],
        },
        "fields": ["disability"],
    },
    "long_term_care": {
        "label": "需要长期照护",
        "scenes": {
            "广州市": ["需要照护", "长期卧床"],
            "佛山市": ["需要长期照护", "长期卧床", "照护压力", "洗澡不便"],
        },
        "fields": ["disability"],
    },
    "living_alone_change": {
        "label": "独居或家庭照护人员变化",
        "scenes": {
            "广州市": ["独居", "子女无法陪伴"],
            "佛山市": ["照护压力"],
        },
        "fields": [],
    },
    "unemployment": {
        "label": "失业",
        "scenes": {
            "广州市": ["经济压力"],
            "佛山市": ["收入偏低", "家庭经济困难", "突发生活困难"],
        },
        "fields": ["family_economic"],
    },
    "household_change": {
        "label": "家庭成员新增或减少",
        "scenes": {
            "广州市": [],
            "佛山市": ["突发生活困难"],
        },
        "fields": [],
    },
    "relocation": {
        "label": "居住地变化",
        "scenes": {
            "广州市": [],
            "佛山市": [],
        },
        "fields": ["hukou"],
    },
    "memory_decline": {
        "label": "记忆或认知变化",
        "scenes": {
            "广州市": ["记忆下降"],
            "佛山市": ["照护压力"],
        },
        "fields": [],
    },
    "meal_difficulty": {
        "label": "吃饭困难",
        "scenes": {
            "广州市": ["吃饭困难"],
            "佛山市": ["照护压力"],
        },
        "fields": [],
    },
}

SOURCES = ("user_stated", "system_inferred", "official")
SOURCE_LABELS = {
    "user_stated": "用户陈述（未经核实）",
    "system_inferred": "系统推断（待确认）",
    "official": "官方材料核实",
}
FACT_KEYS = ("hukou", "insurance", "disability", "family_economic", "expense_scope")
DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _events_path(path):
    """拆分 /api/followup/v40/events... 的剩余路径段。"""
    return [segment for segment in path.split("/") if segment]


def _row_view(row):
    return {
        "id": row["id"],
        "memberId": row["member_id"],
        "eventType": row["event_type"],
        "eventTypeLabel": EVENT_TYPES.get(row["event_type"], {}).get("label", row["event_type"]),
        "occurredAt": row["occurred_at"],
        "description": row["description"],
        "source": row["source"],
        "sourceLabel": SOURCE_LABELS.get(row["source"], row["source"]),
        "userConfirmed": bool(row["user_confirmed"]),
        "relatedFields": _load(row["related_fields_json"], []),
        "region": row["region"],
        "withdrawnAt": row["withdrawn_at"],
        "revision": row["revision"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def _event(connection, event_id):
    row = connection.execute(
        "SELECT * FROM life_events WHERE id=? AND user_id=?",
        (_uuid(event_id, "未找到该生活事件。"), principal.get()[0]),
    ).fetchone()
    _require(row is not None, "未找到该生活事件。", "not_found", 404)
    return row


def _validate_event(body, *, partial=False):
    fields = {}
    if not partial or "eventType" in body:
        event_type = body.get("eventType")
        _require(event_type in EVENT_TYPES, "生活事件类型无效。", "invalid_event_type")
        fields["event_type"] = event_type
    if not partial or "description" in body:
        fields["description"] = _text(body.get("description"), "请填写事件描述。", 500)
    if not partial or "source" in body:
        source = body.get("source") or "user_stated"
        _require(source in SOURCES, "事件来源标记无效。", "invalid_source")
        fields["source"] = source
    if not partial or "occurredAt" in body:
        occurred = body.get("occurredAt")
        _require(occurred is None or (isinstance(occurred, str) and DATE_PATTERN.match(occurred)),
                 "发生时间格式应为 YYYY-MM-DD。", "invalid_occurred_at")
        fields["occurred_at"] = occurred
    if not partial or "region" in body:
        region = body.get("region")
        _require(region is None or region in REGION_KEYS, "地区仅支持广州市或佛山市。", "invalid_region")
        fields["region"] = region
    if not partial or "relatedFields" in body:
        related = body.get("relatedFields")
        _require(related is None or (isinstance(related, list)
                 and all(item in FACT_KEYS for item in related)
                 and len(related) == len(set(related))),
                 "关联画像字段无效。", "invalid_related_fields")
        fields["related_fields_json"] = _json(related or [])
    return fields


def _event_scenes(event_rows, region):
    """事件 -> 场景信号。只映射目标地区政策库里真实存在的场景。"""
    catalogue_scenes = {
        scene for policy in _catalogue(region)["policies"]
        for scene in (policy.get("match") or {}).get("scene_signals", [])
    }
    scenes = set()
    contributors = {}
    for row in event_rows:
        if row["withdrawn_at"] is not None:
            continue
        if row["region"] and row["region"] != region:
            continue
        for scene in EVENT_TYPES.get(row["event_type"], {}).get("scenes", {}).get(region, []):
            if scene in catalogue_scenes:
                scenes.add(scene)
                contributors.setdefault(scene, []).append(row["id"])
    return scenes, contributors


def _catalogue(region):
    return engine.load_database(engine.DATABASES[REGION_KEYS[region]])


def impact(body):
    """事件驱动的权益影响分析：规则引擎出结论，事件只提供场景证据。"""
    _require(isinstance(body, dict), "请求格式无效。", "invalid_input")
    member_id = _uuid(body.get("memberId"), "未找到家庭成员。")
    scope_mode = body.get("scope") or "confirmed"
    _require(scope_mode in ("confirmed", "all"), "分析范围无效。", "invalid_scope")
    region = body.get("region")
    _require(region in ("广州市", "佛山市"), "请先选择广州市或佛山市。", "invalid_region")
    age = body.get("age")
    _require(age is None or (type(age) is int and 0 <= age <= 120), "年龄须为 0 至 120 的整数。", "invalid_age")
    supplied = body.get("facts")
    facts = {key: supplied[key] for key in FACT_KEYS if isinstance(supplied, dict) and key in supplied}
    event_only = body.get("eventOnly") is True

    with transaction() as connection:
        _member(connection, member_id)
        rows = connection.execute(
            "SELECT * FROM life_events WHERE user_id=? AND member_id=? AND withdrawn_at IS NULL "
            "ORDER BY updated_at DESC",
            (principal.get()[0], member_id),
        ).fetchall()
        if scope_mode == "confirmed":
            rows = [row for row in rows if row["user_confirmed"]]

    catalogue = _catalogue(region)
    scenes, contributors = _event_scenes(rows, region)
    profile = engine.build_profile(text="", age=age, region=region)
    profile["scenes"] = sorted(scenes)
    for key, value in facts.items():
        profile[key] = value
    profile["missing_fields"] = engine.profile_missing_fields(profile)

    results = engine.match_policies(catalogue, profile)
    event_only_results = [result for result in results if result.get("matched_scenes")] if event_only else results
    enriched = []
    for result in event_only_results:
        hit = result.get("matched_scenes") or []
        event_ids = sorted({event_id for scene in hit for event_id in contributors.get(scene, [])})
        enriched.append({
            **result,
            "hit_events": event_ids,
            "hit_event_labels": [EVENT_TYPES.get(next(
                (row["event_type"] for row in rows if row["id"] == event_id), ""), {}).get("label", "")
                for event_id in event_ids],
        })
    return {
        "region": region,
        "memberId": member_id,
        "scenes": sorted(scenes),
        "eventsConsidered": [row["id"] for row in rows],
        "profile": profile,
        "results": enriched,
        "total": len(enriched),
        "disclaimer": "以下为基于已记录生活事件的初步提示，不代表已符合政策资格，最终以主管部门核定为准。",
    }


def _create(body):
    fields = _validate_event(body)
    now = _now()
    with transaction(write=True) as connection:
        member = _member(connection, body.get("memberId"))

        def produce():
            event_id = str(uuid4())
            connection.execute(
                """INSERT INTO life_events (id, user_id, member_id, event_type, occurred_at, description,
                    source, user_confirmed, related_fields_json, region, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (event_id, principal.get()[0], member["id"], fields["event_type"], fields["occurred_at"],
                 fields["description"], fields["source"], 0, fields["related_fields_json"],
                 fields["region"], now, now),
            )
            row = connection.execute("SELECT * FROM life_events WHERE id=?", (event_id,)).fetchone()
            return {"event": _row_view(row)}

        # operationId 幂等：前端重试同一编号不会重复创建事件。
        return idempotent_write(connection, body, "v40/events", now, produce)


def _update(event_id, body):
    _require(isinstance(body, dict), "请求格式无效。", "invalid_input")
    fields = _validate_event(body, partial=True)
    now = _now()
    with transaction(write=True) as connection:
        row = _event(connection, event_id)
        # 乐观并发：两处同时编辑同一条事件时，过期版本被拒绝（409），数据不被覆盖。
        expected = body.get("expectedRevision")
        if expected is not None:
            _require(type(expected) is int and expected >= 0, "请提供有效的数据版本。", "invalid_input")
            _require(expected == row["revision"],
                     f"这条事件已在另一页面更新（当前版本 {row['revision']}）。请刷新后重试。",
                     "revision_conflict", 409)
        _require(row["withdrawn_at"] is None, "该事件已撤销，请先恢复再修改。", "event_withdrawn", 409)
        assignments = ", ".join(f"{key} = ?" for key in fields)
        connection.execute(
            f"UPDATE life_events SET {assignments}, updated_at = ?, revision = revision + 1 WHERE id = ?",
            (*fields.values(), now, row["id"]),
        )
        row = connection.execute("SELECT * FROM life_events WHERE id=?", (row["id"],)).fetchone()
    return {"event": _row_view(row)}


def _set_confirmed(event_id, body):
    confirmed = body.get("userConfirmed")
    _require(confirmed in (True, False), "确认状态无效。", "invalid_confirm")
    now = _now()
    with transaction(write=True) as connection:
        row = _event(connection, event_id)
        _require(row["withdrawn_at"] is None, "已撤销的事件不能确认。", "event_withdrawn", 409)
        connection.execute(
            "UPDATE life_events SET user_confirmed = ?, updated_at = ?, revision = revision + 1 WHERE id = ?",
            (1 if confirmed else 0, now, row["id"]),
        )
        row = connection.execute("SELECT * FROM life_events WHERE id=?", (row["id"],)).fetchone()
    return {"event": _row_view(row)}


def _withdraw(event_id, body):
    action = body.get("action") or "withdraw"
    _require(action in ("withdraw", "restore"), "操作无效。", "invalid_action")
    now = _now()
    with transaction(write=True) as connection:
        row = _event(connection, event_id)
        if action == "withdraw":
            _require(row["withdrawn_at"] is None, "该事件已撤销。", "event_withdrawn", 409)
            connection.execute(
                "UPDATE life_events SET withdrawn_at = ?, user_confirmed = 0, updated_at = ?, "
                "revision = revision + 1 WHERE id = ?",
                (now, now, row["id"]),
            )
        else:
            _require(row["withdrawn_at"] is not None, "该事件未被撤销。", "event_not_withdrawn", 409)
            connection.execute(
                "UPDATE life_events SET withdrawn_at = NULL, updated_at = ?, revision = revision + 1 WHERE id = ?",
                (now, row["id"]),
            )
        row = connection.execute("SELECT * FROM life_events WHERE id=?", (row["id"],)).fetchone()
    return {"event": _row_view(row)}


def list_events(query):
    member_id = query.get("memberId")
    include_withdrawn = query.get("includeWithdrawn") == "1"
    with transaction() as connection:
        if member_id:
            member = _member(connection, member_id, allow_archived=True)
            rows = connection.execute(
                "SELECT * FROM life_events WHERE user_id=? AND member_id=? "
                "ORDER BY withdrawn_at IS NOT NULL, updated_at DESC",
                (principal.get()[0], member["id"]),
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM life_events WHERE user_id=? "
                "ORDER BY withdrawn_at IS NOT NULL, updated_at DESC",
                (principal.get()[0],),
            ).fetchall()
    events = [_row_view(row) for row in rows if include_withdrawn or row["withdrawn_at"] is None]
    return {
        "events": events,
        "eventTypes": [
            {"type": key, "label": item["label"], "scenes": item["scenes"], "fields": item["fields"]}
            for key, item in EVENT_TYPES.items()
        ],
        "sources": SOURCE_LABELS,
    }


def dispatch(method, path, body, query=None):
    """路由 /api/followup/v40/events*。query 为 GET 查询参数字典。"""
    parts = _events_path(path)
    _require(parts and parts[0] == "events", "未知的生活事件接口。", "not_found", 404)
    if len(parts) == 2 and parts[1] == "impact":
        if method == "POST":
            return impact(body)
        raise FollowupError(405, "method_not_allowed", "该接口不支持此请求方式。")
    if len(parts) == 1:
        if method == "GET":
            return list_events(query or {})
        if method == "POST":
            return _create(body)
        raise FollowupError(405, "method_not_allowed", "该接口不支持此请求方式。")
    event_id = parts[1]
    action = parts[2] if len(parts) > 2 else None
    if method == "GET":
        with transaction() as connection:
            return {"event": _row_view(_event(connection, event_id))}
    if method == "POST":
        if action == "confirm":
            return _set_confirmed(event_id, body)
        if action == "withdraw":
            return _withdraw(event_id, body)
        if action == "impact":
            body = dict(body or {})
            body["eventId"] = event_id
            return impact(body)
        if action is None:
            return _update(event_id, body)
    raise FollowupError(405, "method_not_allowed", "该接口不支持此请求方式。")
