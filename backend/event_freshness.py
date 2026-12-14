# -*- coding: utf-8 -*-
"""P1-07 事件查询来源的新鲜度核验与旧来源标记。"""
import json

import policy_catalogue


REASON_LABELS = {
    "conditions_changed": "分析条件已变更，请重新分析",
    "query_archived": "查询来源已从历史中移除",
    "snapshot_missing": "查询结果快照不存在",
    "event_missing": "原生活事件不存在或不属于当前成员",
    "event_revision_changed": "生活事件内容或状态版本已变化",
    "event_unconfirmed": "生活事件已取消确认",
    "event_withdrawn": "生活事件已撤销",
    "event_provenance_ineligible": "生活事件来源尚未满足分析门禁",
    "event_audit_mismatch": "生活事件审计引用不完整",
    "catalogue_changed": "政策目录版本或内容已变化",
    "newer_query_version": "同一查询已有更新版本",
}


def _event_eligible(row):
    if row is None or row["withdrawn_at"] is not None or not row["user_confirmed"]:
        return False
    if row["provenance_status"] not in ("current", "verified"):
        return False
    return row["source"] != "official" or row["provenance_status"] == "verified"


def _add(details, code, reference=None):
    item = {"code": code, "message": REASON_LABELS[code]}
    if reference is not None:
        item.update(eventId=reference["event_id"], expectedRevision=reference["event_revision"])
    details.append(item)


def invalidation_key(member_id, query_id):
    # 操作日志使用独立命名空间，普通客户端操作编号只能是 UUID。
    return f"event-input:{member_id}:{query_id}"


def check_event_source(connection, query, *, require_head=True):
    """只做确定性检查，不修改快照；任何目录读取失败都按不可提交处理。"""
    if query["analysis_kind"] != "life_event":
        return {"analysisKind": query["analysis_kind"], "fresh": True,
                "status": "current", "reasons": [], "details": []}
    details = []
    if connection.execute("SELECT 1 FROM operations WHERE user_id=? AND operation_id=?",
                          (query["user_id"], invalidation_key(query["member_id"], query["id"]))).fetchone():
        _add(details, "conditions_changed")
    history = connection.execute("""SELECT h.*,a.archived_at FROM query_history h
        LEFT JOIN query_archives a USING(root_id) WHERE h.query_id=?""", (query["id"],)).fetchone()
    if history is None or history["archived_at"] is not None:
        _add(details, "query_archived")
    snapshot = connection.execute("SELECT * FROM query_snapshots WHERE query_id=?", (query["id"],)).fetchone()
    if snapshot is None:
        _add(details, "snapshot_missing")
    latest = connection.execute("""SELECT q.id,h.version FROM queries q JOIN query_history h ON h.query_id=q.id
        WHERE h.root_id=(SELECT root_id FROM query_history WHERE query_id=?)
        ORDER BY h.version DESC LIMIT 1""", (query["id"],)).fetchone()
    if require_head and latest is not None and latest["id"] != query["id"]:
        _add(details, "newer_query_version")
    references = connection.execute(
        "SELECT * FROM query_event_refs WHERE query_id=? ORDER BY event_id", (query["id"],)).fetchall()
    for reference in references:
        event = connection.execute("SELECT * FROM life_events WHERE id=? AND user_id=? AND member_id=?",
                                   (reference["event_id"], query["user_id"], query["member_id"])).fetchone()
        if event is None:
            _add(details, "event_missing", reference)
            continue
        if event["revision"] != reference["event_revision"]:
            _add(details, "event_revision_changed", reference)
        if event["withdrawn_at"] is not None:
            _add(details, "event_withdrawn", reference)
        elif not event["user_confirmed"]:
            _add(details, "event_unconfirmed", reference)
        if not _event_eligible(event) and event["withdrawn_at"] is None and event["user_confirmed"]:
            _add(details, "event_provenance_ineligible", reference)
        audit = connection.execute("""SELECT 1 FROM life_event_audit
            WHERE id=? AND event_id=? AND user_id=? AND to_revision=?""",
            (reference["audit_id"], reference["event_id"], query["user_id"],
             reference["event_revision"])).fetchone()
        if audit is None:
            _add(details, "event_audit_mismatch", reference)
    if snapshot is not None and not policy_catalogue.current_matches(
            query["region"], snapshot["catalogue_version"], snapshot["catalogue_sha256"]):
        _add(details, "catalogue_changed")
    reasons = list(dict.fromkeys(item["code"] for item in details))
    return {
        "analysisKind": "life_event", "fresh": not details,
        "status": "current" if not details else "stale",
        "reasons": reasons, "details": details,
        "latestQueryId": latest["id"] if latest else None,
        "latestVersion": latest["version"] if latest else None,
        "eventRefs": [dict(row) for row in references],
        "catalogueVersion": snapshot["catalogue_version"] if snapshot else None,
        "catalogueSha256": snapshot["catalogue_sha256"] if snapshot else None,
        "catalogueRecoverable": bool(snapshot["catalogue_recoverable"]) if snapshot else False,
        "catalogueNote": snapshot["catalogue_note"] if snapshot else "快照已清理或不存在",
    }


def mark_event_references_stale(connection, event_id):
    """事件 revision 变化后只标记旧来源；不修改快照、不删除计划。"""
    references = connection.execute(
        "SELECT * FROM query_event_refs WHERE event_id=?", (event_id,)).fetchall()
    changed = []
    for reference in references:
        query = connection.execute("SELECT * FROM queries WHERE id=?", (reference["query_id"],)).fetchone()
        if query is None:
            continue
        freshness = check_event_source(connection, query, require_head=False)
        if freshness["fresh"]:
            continue
        payload = json.dumps(freshness["details"], ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"))
        for table in ("case_sources", "query_plan_sources"):
            connection.execute(
                f"UPDATE {table} SET needs_reanalysis=1,stale_reason_json=? WHERE query_id=?",
                (payload, query["id"]),
            )
        changed.append(query["id"])
    return changed
