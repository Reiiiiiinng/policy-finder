"""V4.1 家庭生活事件：确认生命周期、保守场景映射与来源可信门禁。"""
import json
import re
from uuid import uuid4

import event_freshness
from followup_api import FollowupError, _json, _load, _member, _now, _require, _text, _uuid
from followup_db import transaction
from followup_identity import principal
from life_event_provenance import validate_family_fact, validate_system_inference
from life_event_semantics import EVENT_TYPES, RULE_ID, RULE_VERSION, analyze_events
from v40_support import idempotent_write
import policy_engine as engine

REGION_KEYS = {"广州市": "guangzhou", "佛山市": "foshan"}
SOURCES = ("user_stated", "system_inferred", "official")
SOURCE_LABELS = {
    "user_stated": "用户陈述（未经核实）",
    "system_inferred": "系统推断（待确认）",
    "official": "官方材料核实",
}
FACT_KEYS = ("hukou", "insurance", "disability", "family_economic", "expense_scope")
DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CONTENT_FIELDS = ("description", "event_type", "occurred_at", "region", "related_fields_json")


def _events_path(path):
    return [segment for segment in path.split("/") if segment]


def _source_label(row):
    source = row["source"]
    status = row["provenance_status"]
    if source == "user_stated":
        return "用户陈述（未经核实）"
    if source == "official":
        evidence = _load(row["source_evidence_json"], None)
        if status == "verified" and isinstance(evidence, dict) and evidence.get("evidenceKind") == "family_fact":
            return "官方材料核实"
        return "历史官方来源待复核" if status == "legacy_review_required" else "官方来源待复核"
    if status == "legacy_review_required":
        return "历史系统推断待复核"
    if status == "review_required":
        return "系统推断待复核"
    return "系统推断（待确认）"


def _eligible(row):
    if row["withdrawn_at"] is not None or not row["user_confirmed"]:
        return False
    if row["provenance_status"] not in ("current", "verified"):
        return False
    return row["source"] != "official" or row["provenance_status"] == "verified"


def _row_view(row):
    evidence = _load(row["source_evidence_json"], None)
    return {
        "id": row["id"], "memberId": row["member_id"], "eventType": row["event_type"],
        "eventTypeLabel": EVENT_TYPES.get(row["event_type"], {}).get("label", row["event_type"]),
        "occurredAt": row["occurred_at"], "description": row["description"],
        "source": row["source"], "sourceLabel": _source_label(row),
        "provenanceStatus": row["provenance_status"],
        "sourceEvidence": evidence if isinstance(evidence, dict) else None,
        "userConfirmed": bool(row["user_confirmed"]),
        "analysisEligible": _eligible(row),
        "relatedFields": _load(row["related_fields_json"], []), "region": row["region"],
        "withdrawnAt": row["withdrawn_at"], "revision": row["revision"],
        "createdAt": row["created_at"], "updatedAt": row["updated_at"],
    }


def _snapshot(row):
    return {key: row[key] for key in row.keys()} if row is not None else {}


def _audit(connection, before, after, action, details=None):
    """只追加审计；完整快照留在私有 SQLite，不写应用日志。"""
    connection.execute(
        """INSERT INTO life_event_audit(id,user_id,event_id,action,from_revision,to_revision,
           before_json,after_json,details_json,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (str(uuid4()), after["user_id"], after["id"], action,
         before["revision"] if before is not None else None, after["revision"],
         _json(_snapshot(before)), _json(_snapshot(after)), _json(details or {}), after["updated_at"]),
    )


def _event(connection, event_id):
    row = connection.execute("SELECT * FROM life_events WHERE id=? AND user_id=?",
                             (_uuid(event_id, "未找到该生活事件。"), principal.get()[0])).fetchone()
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


def _public_source(body):
    source = body.get("source") or "user_stated"
    _require(source == "user_stated", "浏览器只能提交用户陈述，不能声明系统推断或官方核实。",
             "untrusted_event_source", 403)
    _require(not any(key in body for key in ("sourceEvidence", "evidence", "allowedDomains")),
             "客户端不能注入来源证据或官方域名白名单。", "untrusted_event_source", 403)


def _trusted_metadata(source, evidence, member_id, event_id, event_type, current_revision=None):
    if source == "user_stated":
        return "current", None
    if source == "system_inferred":
        provenance = validate_system_inference(evidence, member_id=member_id, event_id=event_id,
                                               current_revision=current_revision)
        return "current", _json(provenance)
    if source == "official":
        if not evidence:
            raise FollowupError(422, "official_evidence_unavailable",
                                "当前没有可追溯的真实家庭事实证据，不能标记官方核实。")
        verified = validate_family_fact(evidence, member_id=member_id, event_id=event_id,
                                        current_revision=current_revision)
        _require(verified["factType"] == event_type, "家庭事实证据与事件类型不匹配。",
                 "evidence_scope_mismatch", 422)
        return "verified", _json(verified)
    raise FollowupError(400, "invalid_source", "事件来源标记无效。")


def _create(body, *, trusted=False, evidence=None):
    _require(isinstance(body, dict), "请求格式无效。", "invalid_input")
    if trusted:
        fields = _validate_event(body)
    else:
        _public_source(body)
        fields = _validate_event(body)
    now = _now()
    with transaction(write=True) as connection:
        member = _member(connection, body.get("memberId"))

        def produce():
            event_id = _uuid(body.get("eventId"), "事件编号无效。") if trusted and body.get("eventId") else str(uuid4())
            status, source_evidence = _trusted_metadata(
                fields["source"], evidence, member["id"], event_id, fields["event_type"])
            connection.execute(
                """INSERT INTO life_events(id,user_id,member_id,event_type,occurred_at,description,
                   source,user_confirmed,related_fields_json,region,created_at,updated_at,
                   provenance_status,scene_decisions_json,source_evidence_json)
                   VALUES (?,?,?,?,?,?,?,0,?,?,?,?,?,'{}',?)""",
                (event_id, principal.get()[0], member["id"], fields["event_type"], fields["occurred_at"],
                 fields["description"], fields["source"], fields["related_fields_json"],
                 fields["region"], now, now, status, source_evidence),
            )
            row = connection.execute("SELECT * FROM life_events WHERE id=?", (event_id,)).fetchone()
            _audit(connection, None, row, "create", {"source": row["source"], "provenanceStatus": status})
            return {"event": _row_view(row)}

        operation_body = dict(body)
        if trusted and evidence is not None:
            operation_body["trustedEvidence"] = evidence
        return idempotent_write(connection, operation_body, "v40/events", now, produce)


def _same_value(key, fields, row):
    if key not in fields:
        return True
    if key == "related_fields_json":
        return sorted(_load(fields[key], [])) == sorted(_load(row[key], []))
    return fields[key] == row[key]


def _update(event_id, body, *, trusted=False, evidence=None):
    _require(isinstance(body, dict), "请求格式无效。", "invalid_input")
    if not trusted:
        _public_source(body)
    fields = _validate_event(body, partial=True)
    now = _now()
    with transaction(write=True) as connection:
        row = _event(connection, event_id)
        expected = body.get("expectedRevision")
        if expected is not None:
            _require(type(expected) is int and expected >= 0, "请提供有效的数据版本。", "invalid_input")
            _require(expected == row["revision"],
                     f"这条事件已在另一页面更新（当前版本 {row['revision']}）。请刷新后重试。",
                     "revision_conflict", 409)
        _require(row["withdrawn_at"] is None, "该事件已撤销，请先恢复再修改。", "event_withdrawn", 409)
        content_changed = any(not _same_value(key, fields, row) for key in CONTENT_FIELDS)
        source_changed = "source" in fields and fields["source"] != row["source"]
        evidence_reviewed = trusted and evidence is not None
        if source_changed and not trusted:
            raise FollowupError(409, "source_transition_requires_review", "来源变更必须走独立复核流程。")
        if not content_changed and not source_changed and not evidence_reviewed:
            return {"event": _row_view(row), "changed": False, "requiresReconfirmation": False}

        new_source = fields.get("source", row["source"])
        status = row["provenance_status"]
        source_evidence = row["source_evidence_json"]
        confirmed = row["user_confirmed"]
        decisions = row["scene_decisions_json"]
        if trusted and (source_changed or evidence_reviewed):
            target_revision = row["revision"] + (1 if content_changed else 0)
            status, source_evidence = _trusted_metadata(new_source, evidence, row["member_id"], row["id"],
                                                        fields.get("event_type", row["event_type"]), target_revision)
            confirmed = 0
        if content_changed:
            confirmed = 0
            decisions = "{}"
            if not trusted or evidence is None:
                source_evidence = None
                status = "current" if new_source == "user_stated" else "review_required"
        assignments = dict(fields)
        assignments.update({"user_confirmed": confirmed, "scene_decisions_json": decisions,
                            "provenance_status": status, "source_evidence_json": source_evidence})
        sql = ", ".join(f"{key}=?" for key in assignments)
        connection.execute(
            f"UPDATE life_events SET {sql},updated_at=?,revision=revision+1 WHERE id=?",
            (*assignments.values(), now, row["id"]))
        updated = connection.execute("SELECT * FROM life_events WHERE id=?", (row["id"],)).fetchone()
        changed_fields = [key for key in CONTENT_FIELDS if not _same_value(key, fields, row)]
        action = "content_changed" if content_changed else "evidence_reviewed" if evidence_reviewed else "source_changed"
        _audit(connection, row, updated, action,
               {"changedFields": changed_fields, "sourceChanged": source_changed})
        event_freshness.mark_event_references_stale(connection, row["id"])
    return {"event": _row_view(updated), "changed": True,
            "requiresReconfirmation": bool(content_changed or source_changed or evidence_reviewed),
            "message": "内容已变化，请重新确认" if content_changed else "来源复核已更新，请重新确认"}


def _set_confirmed(event_id, body):
    confirmed = body.get("userConfirmed")
    _require(confirmed in (True, False), "确认状态无效。", "invalid_confirm")
    now = _now()
    with transaction(write=True) as connection:
        row = _event(connection, event_id)
        _require(row["withdrawn_at"] is None, "已撤销的事件不能确认。", "event_withdrawn", 409)
        status = row["provenance_status"]
        if confirmed and status in ("legacy_review_required", "review_required"):
            if row["source"] == "user_stated" and status == "legacy_review_required":
                status = "current"
            elif row["source"] != "user_stated":
                raise FollowupError(409, "provenance_review_required",
                                    "请先完成该来源的对应复核，再重新确认。")
        _require(not confirmed or row["source"] != "official" or status == "verified",
                 "官方来源缺少真实有效证据，不能确认。", "official_evidence_unavailable", 422)
        connection.execute(
            "UPDATE life_events SET user_confirmed=?,provenance_status=?,updated_at=?,revision=revision+1 WHERE id=?",
            (1 if confirmed else 0, status, now, row["id"]))
        updated = connection.execute("SELECT * FROM life_events WHERE id=?", (row["id"],)).fetchone()
        _audit(connection, row, updated, "confirm" if confirmed else "unconfirm")
        event_freshness.mark_event_references_stale(connection, row["id"])
    return {"event": _row_view(updated)}


def _withdraw(event_id, body):
    action = body.get("action") or "withdraw"
    _require(action in ("withdraw", "restore"), "操作无效。", "invalid_action")
    now = _now()
    with transaction(write=True) as connection:
        row = _event(connection, event_id)
        if action == "withdraw":
            _require(row["withdrawn_at"] is None, "该事件已撤销。", "event_withdrawn", 409)
            withdrawn_at = now
        else:
            _require(row["withdrawn_at"] is not None, "该事件未被撤销。", "event_not_withdrawn", 409)
            withdrawn_at = None
        status = row["provenance_status"]
        evidence = row["source_evidence_json"]
        if row["source"] == "system_inferred":
            status = "review_required"
            evidence = None
        connection.execute(
            """UPDATE life_events SET withdrawn_at=?,user_confirmed=0,scene_decisions_json='{}',
               provenance_status=?,source_evidence_json=?,updated_at=?,revision=revision+1 WHERE id=?""",
            (withdrawn_at, status, evidence, now, row["id"]))
        updated = connection.execute("SELECT * FROM life_events WHERE id=?", (row["id"],)).fetchone()
        _audit(connection, row, updated, action, {"previousWithdrawnAt": row["withdrawn_at"]})
        event_freshness.mark_event_references_stale(connection, row["id"])
    return {"event": _row_view(updated)}


def _catalogue(region):
    return engine.load_database(engine.DATABASES[REGION_KEYS[region]])


def _event_scenes(event_rows, region):
    analysis = analyze_events(event_rows, region, _catalogue(region))
    return analysis["scenes"], analysis["contributors"]


def _analyze_impact(connection, body):
    """在调用方事务内读取并分析；不写数据库、不调用 AI。"""
    _require(isinstance(body, dict), "请求格式无效。", "invalid_input")
    member_id = _uuid(body.get("memberId"), "未找到家庭成员。")
    _require((body.get("scope") or "confirmed") == "confirmed",
             "事件分析只允许使用已确认且有效的数据。", "invalid_scope")
    region = body.get("region")
    _require(region in REGION_KEYS, "请先选择广州市或佛山市。", "invalid_region")
    age = body.get("age")
    _require(age is None or (type(age) is int and 0 <= age <= 120), "年龄须为 0 至 120 的整数。", "invalid_age")
    supplied = body.get("facts")
    facts = {key: supplied[key] for key in FACT_KEYS if isinstance(supplied, dict) and key in supplied}
    _member(connection, member_id)
    rows = connection.execute(
        "SELECT * FROM life_events WHERE user_id=? AND member_id=? AND withdrawn_at IS NULL "
        "ORDER BY updated_at DESC", (principal.get()[0], member_id)).fetchall()
    rows = [row for row in rows if _eligible(row)]
    catalogue = _catalogue(region)
    analysis = analyze_events(rows, region, catalogue)
    scenes = analysis["scenes"]
    contributors = analysis["contributors"]
    profile = engine.build_profile(text="", age=age, region=region)
    profile["scenes"] = sorted(scenes)
    for key, value in facts.items():
        profile[key] = value
    profile["missing_fields"] = engine.profile_missing_fields(profile)
    results = engine.match_policies(catalogue, profile) if scenes else []
    enriched = []
    for result in results:
        hit = result.get("matched_scenes") or []
        if not hit:
            continue
        event_ids = sorted({event_id for scene in hit for event_id in contributors.get(scene, [])})
        if not event_ids:
            continue
        enriched.append({**result, "hit_events": event_ids,
                         "hit_event_labels": [EVENT_TYPES.get(next(
                             (row["event_type"] for row in rows if row["id"] == event_id), ""), {}).get("label", "")
                             for event_id in event_ids]})
    if not rows:
        empty_reason = "no_confirmed_events"
    elif analysis["sceneConflicts"]:
        empty_reason = "scene_conflict"
    elif not scenes and analysis["sceneReview"]:
        empty_reason = "scene_confirmation_required"
    elif not scenes and analysis["negatedScenes"]:
        empty_reason = "negated_scenes_excluded"
    elif not scenes:
        empty_reason = "no_confirmed_scenes"
    elif not enriched:
        empty_reason = "no_matching_policies"
    else:
        empty_reason = None
    result = {
        "region": region, "memberId": member_id, "scenes": sorted(scenes),
        "eventsConsidered": [row["id"] for row in rows], "profile": profile,
        "sceneReview": analysis["sceneReview"], "negatedScenes": analysis["negatedScenes"],
        "sceneConflicts": analysis["sceneConflicts"], "results": enriched,
        "total": len(enriched), "emptyReason": empty_reason,
        "eventOnly": True, "generalNotices": [],
        "disclaimer": "以下为基于已确认有效生活事件的初步提示，不代表已符合政策资格，最终以主管部门核定为准。",
    }
    return result, rows


def impact(body):
    """V4.0 旧入口：保持即时、只读分析，不生成查询身份。"""
    with transaction() as connection:
        result, _ = _analyze_impact(connection, body)
    return result


def _set_scene_decision(event_id, body):
    scene = body.get("scene")
    region = body.get("region")
    decision = body.get("decision")
    _require(region in REGION_KEYS and isinstance(scene, str), "推断场景或地区无效。", "invalid_scene")
    _require(decision in ("confirmed", "rejected", "pending"), "场景确认状态无效。", "invalid_scene_decision")
    now = _now()
    with transaction(write=True) as connection:
        row = _event(connection, event_id)
        _require(row["withdrawn_at"] is None, "已撤销事件不能确认推断。", "event_withdrawn", 409)
        _require(_eligible(row), "请先确认事件，再逐项确认系统推断。", "event_not_confirmed", 409)
        expected = body.get("expectedRevision")
        _require(expected is None or expected == row["revision"], "事件已更新，请刷新后再确认推断。",
                 "revision_conflict", 409)
        analysis = analyze_events([row], region, _catalogue(region))
        candidate = next((item for item in analysis["sceneReview"] if item["scene"] == scene), None)
        _require(candidate is not None, "该场景不是当前事件可确认的系统推断。", "invalid_scene")
        provenance = validate_system_inference(candidate["provenance"], member_id=row["member_id"], event_id=row["id"])
        decisions = _load(row["scene_decisions_json"], {})
        decisions[f"{region}:{scene}"] = {"decision": decision, "provenance": provenance,
                                          "decidedAt": now}
        connection.execute(
            "UPDATE life_events SET scene_decisions_json=?,updated_at=?,revision=revision+1 WHERE id=?",
            (_json(decisions), now, row["id"]))
        updated = connection.execute("SELECT * FROM life_events WHERE id=?", (row["id"],)).fetchone()
        _audit(connection, row, updated, "scene_decision",
               {"region": region, "scene": scene, "decision": decision,
                "ruleId": RULE_ID, "ruleVersion": RULE_VERSION})
        event_freshness.mark_event_references_stale(connection, row["id"])
    return {"event": _row_view(updated), "sceneDecision": decisions[f"{region}:{scene}"]}


def list_events(query):
    member_id = query.get("memberId")
    include_withdrawn = query.get("includeWithdrawn") == "1"
    with transaction() as connection:
        if member_id:
            member = _member(connection, member_id, allow_archived=True)
            rows = connection.execute("SELECT * FROM life_events WHERE user_id=? AND member_id=? "
                                      "ORDER BY withdrawn_at IS NOT NULL,updated_at DESC",
                                      (principal.get()[0], member["id"])).fetchall()
        else:
            rows = connection.execute("SELECT * FROM life_events WHERE user_id=? "
                                      "ORDER BY withdrawn_at IS NOT NULL,updated_at DESC",
                                      (principal.get()[0],)).fetchall()
    events = [_row_view(row) for row in rows if include_withdrawn or row["withdrawn_at"] is None]
    return {"events": events,
            "eventTypes": [{"type": key, "label": item["label"], "scenes": item["scenes"],
                            "directScenes": item["direct"], "inferredScenes": item["inferred"],
                            "fields": item["fields"]} for key, item in EVENT_TYPES.items()],
            "sources": SOURCE_LABELS}


def _dispatch(method, path, body, query=None, trusted=False, evidence=None):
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
            return _create(body, trusted=trusted, evidence=evidence)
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
        if action == "scenes":
            return _set_scene_decision(event_id, body)
        if action == "impact":
            body = dict(body or {})
            body["eventId"] = event_id
            return impact(body)
        if action is None:
            return _update(event_id, body, trusted=trusted, evidence=evidence)
    raise FollowupError(405, "method_not_allowed", "该接口不支持此请求方式。")


def dispatch(method, path, body, query=None):
    """公共浏览器入口：不能通过参数提升为可信来源。"""
    return _dispatch(method, path, body, query=query, trusted=False)


def trusted_dispatch(method, path, body, query=None, *, evidence=None):
    """仅供服务端内部流程调用；official 仍须真实 family_fact 证据。"""
    return _dispatch(method, path, body, query=query, trusted=True, evidence=evidence)
