"""V4.0 政策核验记录：只追加的核验历史（谁、何时、依据什么、结论如何变化）。

不自动改写政策内容。核验记录由用户/维护者显式提交，政策 JSON 本体保持原样。
"""
import re
from uuid import uuid4

from followup_api import FollowupError, _now, _require, _text, _uuid
from followup_db import transaction
from followup_identity import principal

STATUSES = ("verified", "to_verify", "expired", "superseded", "unreachable")
URL_PATTERN = re.compile(r"^https?://[^\s]+$")


def _view(row):
    return {
        "id": row["id"],
        "policyId": row["policy_id"],
        "region": row["region"],
        "previousStatus": row["previous_status"],
        "newStatus": row["new_status"],
        "evidenceUrl": row["evidence_url"],
        "note": row["note"],
        "createdAt": row["created_at"],
    }


def _append(body):
    _require(isinstance(body, dict), "请求格式无效。", "invalid_input")
    policy_id = _text(body.get("policyId"), "请提供政策编号。", 120)
    region = body.get("region")
    _require(region in ("广州市", "佛山市"), "地区仅支持广州市或佛山市。", "invalid_region")
    new_status = body.get("newStatus")
    _require(new_status in STATUSES, "核验结论无效。", "invalid_status")
    previous = body.get("previousStatus")
    _require(previous is None or previous in STATUSES, "原状态无效。", "invalid_status")
    evidence = body.get("evidenceUrl")
    _require(evidence is None or (isinstance(evidence, str) and len(evidence) <= 500
             and URL_PATTERN.match(evidence)), "核验依据链接无效。", "invalid_evidence_url")
    note = body.get("note")
    _require(note is None or isinstance(note, str), "备注格式无效。", "invalid_note")
    record_id = str(uuid4())
    with transaction(write=True) as connection:
        connection.execute(
            """INSERT INTO policy_verification_log
               (id, user_id, policy_id, region, previous_status, new_status, evidence_url, note, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (record_id, principal.get()[0], policy_id, region, previous, new_status,
             evidence, (note[:500] if isinstance(note, str) else None), _now()),
        )
        row = connection.execute("SELECT * FROM policy_verification_log WHERE id=?", (record_id,)).fetchone()
    return {"record": _view(row)}


def _list(query):
    policy_id = query.get("policyId")
    region = query.get("region")
    _require(region in (None, "广州市", "佛山市"), "地区仅支持广州市或佛山市。", "invalid_region")
    with transaction() as connection:
        if policy_id:
            rows = connection.execute(
                """SELECT * FROM policy_verification_log WHERE user_id=? AND policy_id=?
                   ORDER BY created_at DESC LIMIT 200""",
                (principal.get()[0], policy_id),
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM policy_verification_log WHERE user_id=? ORDER BY created_at DESC LIMIT 200",
                (principal.get()[0],),
            ).fetchall()
    records = [_view(row) for row in rows if region is None or row["region"] == region]
    return {"records": records}


def dispatch(method, path, body, query=None):
    parts = [segment for segment in path.split("/") if segment]
    _require(parts and parts[0] == "policy-verification", "未知的核验记录接口。", "not_found", 404)
    if len(parts) == 1:
        if method == "GET":
            return _list(query or {})
        if method == "POST":
            return _append(body)
    raise FollowupError(405, "method_not_allowed", "该接口不支持此请求方式。")
