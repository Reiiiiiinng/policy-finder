"""V4.0 家庭材料目录与跨事项复用。

规则：
- 材料属于成员（member_materials），同一成员的同一材料可在多个办理事项中引用。
- task_materials 只代表用户可减少重复整理，不代表任何部门必然接受相同材料。
- 甲成员的材料不能挂到乙成员的事项上（写入前做成员一致性校验）。
"""
import json

from followup_api import FollowupError, _json, _member, _now, _require, _text, _uuid
from followup_db import transaction
from followup_identity import principal
from v40_support import idempotent_write


def _material_view(row, links=None):
    return {
        "id": row["id"],
        "memberId": row["member_id"],
        "name": row["name"],
        "purpose": row["purpose"],
        "prepared": bool(row["prepared"]),
        "needsUpdate": bool(row["needs_update"]),
        "revision": row["revision"],
        "taskIds": links or [],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def _material(connection, material_id):
    row = connection.execute(
        "SELECT * FROM member_materials WHERE id=? AND user_id=?",
        (_uuid(material_id, "未找到该材料。"), principal.get()[0]),
    ).fetchone()
    _require(row is not None, "未找到该材料。", "not_found", 404)
    return row


def _task_links(connection, material_id):
    return [row["task_id"] for row in connection.execute(
        "SELECT task_id FROM task_materials WHERE material_id=? ORDER BY created_at",
        (material_id,))]


def _validate(body, *, partial=False):
    fields = {}
    if not partial or "name" in body:
        fields["name"] = _text(body.get("name"), "请填写材料名称。", 120)
    if not partial or "purpose" in body:
        purpose = body.get("purpose")
        _require(purpose is None or isinstance(purpose, str), "材料用途格式无效。", "invalid_purpose")
        fields["purpose"] = purpose
    if not partial or "prepared" in body:
        prepared = body.get("prepared")
        _require(prepared is None or isinstance(prepared, bool), "准备状态无效。", "invalid_prepared")
        if prepared is not None:
            fields["prepared"] = 1 if prepared else 0
    if not partial or "needsUpdate" in body:
        needs = body.get("needsUpdate")
        _require(needs is None or isinstance(needs, bool), "更新标记无效。", "invalid_needs_update")
        if needs is not None:
            fields["needs_update"] = 1 if needs else 0
    return fields


def _create(body):
    fields = _validate(body)
    now = _now()
    with transaction(write=True) as connection:
        member = _member(connection, body.get("memberId"))

        def produce():
            material_id = str(__import__("uuid").uuid4())
            connection.execute(
                """INSERT INTO member_materials (id, user_id, member_id, name, purpose, prepared,
                    needs_update, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (material_id, principal.get()[0], member["id"], fields["name"], fields["purpose"],
                 fields.get("prepared", 0), fields.get("needs_update", 0), now, now),
            )
            row = connection.execute("SELECT * FROM member_materials WHERE id=?", (material_id,)).fetchone()
            return {"material": _material_view(row)}

        # operationId 幂等：前端重试同一编号不会重复登记材料。
        return idempotent_write(connection, body, "v40/materials", now, produce)


def _update(material_id, body):
    _require(isinstance(body, dict), "请求格式无效。", "invalid_input")
    fields = _validate(body, partial=True)
    _require(fields, "没有需要更新的内容。", "invalid_input")
    now = _now()
    with transaction(write=True) as connection:
        row = _material(connection, material_id)
        assignments = ", ".join(f"{key} = ?" for key in fields)
        connection.execute(
            f"UPDATE member_materials SET {assignments}, updated_at = ?, revision = revision + 1 WHERE id = ?",
            (*fields.values(), now, row["id"]),
        )
        row = connection.execute("SELECT * FROM member_materials WHERE id=?", (row["id"],)).fetchone()
        return {"material": _material_view(row, _task_links(connection, row["id"]))}


def _link_task(material_id, body, linked):
    action = "link-task" if linked else "unlink-task"
    task_id = _uuid(body.get("taskId"), "未找到该办理事项。")
    with transaction(write=True) as connection:
        row = _material(connection, material_id)
        task = connection.execute(
            """SELECT pt.id, p.member_id FROM plan_tasks pt JOIN plans p ON p.id = pt.plan_id
               WHERE pt.id = ? AND p.user_id = ? AND pt.removed_at IS NULL""",
            (task_id, principal.get()[0]),
        ).fetchone()
        _require(task is not None, "未找到该办理事项。", "not_found", 404)
        if linked:
            # 成员一致性：甲成员的材料不能挂到乙成员的事项上。
            _require(task["member_id"] == row["member_id"],
                     "该事项属于其他成员，不能复用这份材料。", "member_conflict", 409)
            connection.execute(
                "INSERT OR IGNORE INTO task_materials (task_id, material_id, created_at) VALUES (?, ?, ?)",
                (task_id, row["id"], _now()),
            )
        else:
            connection.execute(
                "DELETE FROM task_materials WHERE task_id = ? AND material_id = ?",
                (task_id, row["id"]),
            )
        row = connection.execute("SELECT * FROM member_materials WHERE id=?", (row["id"],)).fetchone()
        return {"material": _material_view(row, _task_links(connection, row["id"]))}


def list_materials(query):
    member_id = query.get("memberId")
    with transaction() as connection:
        if member_id:
            member = _member(connection, member_id, allow_archived=True)
            rows = connection.execute(
                "SELECT * FROM member_materials WHERE user_id=? AND member_id=? ORDER BY updated_at DESC",
                (principal.get()[0], member["id"]),
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM member_materials WHERE user_id=? ORDER BY updated_at DESC",
                (principal.get()[0],),
            ).fetchall()
        return {"materials": [_material_view(row, _task_links(connection, row["id"])) for row in rows]}


def dispatch(method, path, body, query=None):
    parts = [segment for segment in path.split("/") if segment]
    _require(parts and parts[0] == "materials", "未知的材料接口。", "not_found", 404)
    if len(parts) == 1:
        if method == "GET":
            return list_materials(query or {})
        if method == "POST":
            return _create(body)
        raise FollowupError(405, "method_not_allowed", "该接口不支持此请求方式。")
    material_id = parts[1]
    action = parts[2] if len(parts) > 2 else None
    if method == "GET":
        with transaction() as connection:
            row = _material(connection, material_id)
            return {"material": _material_view(row, _task_links(connection, row["id"]))}
    if method == "POST":
        if action == "link-task":
            return _link_task(material_id, body, linked=True)
        if action == "unlink-task":
            return _link_task(material_id, body, linked=False)
        if action is None:
            return _update(material_id, body)
    raise FollowupError(405, "method_not_allowed", "该接口不支持此请求方式。")
