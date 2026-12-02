"""V4.0 家庭服务效率指标（绿智共生）。

口径原则（全部来自系统真实记录，不估算、不编造节省量）：
- 材料种类数：登记在 member_materials 中、被至少一个办理任务引用的材料数量。
- 引用关系数：task_materials 中「任务↔材料」的引用记录条数。
- 复用次数：引用关系数 − 已被引用材料种类数（同一材料每多挂一个事项记一次复用）。
- 任务状态计数：plan_tasks 按现有状态机统计（准备中/已办结/待办理）。
- 待核实事项数：cases 中 intent='verify' 的条数。

所有统计按当前用户隔离，可按成员过滤；不含任何碳排放、金额或出行节省换算。
"""
from followup_api import FollowupError, _member, _require, _uuid
from followup_db import transaction
from followup_identity import principal

METRIC_DEFINITIONS = [
    {"key": "materialsReused", "label": "跨事项复用的材料",
     "definition": "被 2 个及以上办理事项引用的家庭材料种类数。"},
    {"key": "materialTaskLinks", "label": "材料引用关系",
     "definition": "「办理事项 ↔ 家庭材料」的引用记录条数。"},
    {"key": "reuseExtra", "label": "少重复整理次数",
     "definition": "引用关系数 − 已被引用的材料种类数：同一份材料每多用于一个事项记一次。"},
    {"key": "tasksPreparing", "label": "准备中的办理任务",
     "definition": "当前处于「准备材料中」状态的计划任务数。"},
    {"key": "tasksCompleted", "label": "已办结的办理任务",
     "definition": "已记录办理结果且结果为「已办结」的任务数。"},
    {"key": "tasksPending", "label": "待办理的任务",
     "definition": "尚未开始准备的计划任务数。"},
    {"key": "casesVerify", "label": "待核实的权益事项",
     "definition": "标记「打算去核实」的政策事项数。"},
]


def compute(member_id=None):
    with transaction() as connection:
        user_id = principal.get()[0]
        member_column = None
        if member_id:
            member = _member(connection, member_id, allow_archived=True)
            member_column = member["id"]
        material_clause = " AND m.member_id = ?" if member_column else ""
        task_clause = " AND p.member_id = ?" if member_column else ""
        case_clause = " AND c.member_id = ?" if member_column else ""
        member_params = (member_column,) if member_column else ()

        def scalar(sql):
            return connection.execute(sql, (user_id, *member_params)).fetchone()[0]

        materials_reused = scalar(
            "SELECT COUNT(*) FROM member_materials m WHERE m.user_id = ?" + material_clause +
            " AND (SELECT COUNT(DISTINCT tm.task_id) FROM task_materials tm"
            " WHERE tm.material_id = m.id) >= 2")
        material_task_links = scalar(
            "SELECT COUNT(*) FROM task_materials tm JOIN member_materials m ON m.id = tm.material_id"
            " WHERE m.user_id = ?" + material_clause)
        materials_linked = scalar(
            "SELECT COUNT(DISTINCT tm.material_id) FROM task_materials tm"
            " JOIN member_materials m ON m.id = tm.material_id WHERE m.user_id = ?" + material_clause)
        tasks_preparing = scalar(
            "SELECT COUNT(*) FROM plan_tasks pt JOIN plans p ON p.id = pt.plan_id"
            " WHERE p.user_id = ?" + task_clause +
            " AND pt.removed_at IS NULL AND pt.status = 'preparing'")
        tasks_completed = scalar(
            "SELECT COUNT(*) FROM plan_tasks pt JOIN plans p ON p.id = pt.plan_id"
            " WHERE p.user_id = ?" + task_clause +
            " AND pt.removed_at IS NULL AND pt.status = 'completed'")
        tasks_pending = scalar(
            "SELECT COUNT(*) FROM plan_tasks pt JOIN plans p ON p.id = pt.plan_id"
            " WHERE p.user_id = ?" + task_clause +
            " AND pt.removed_at IS NULL AND pt.status = 'pending'")
        cases_verify = scalar(
            "SELECT COUNT(*) FROM cases c WHERE c.user_id = ?" + case_clause +
            " AND c.intent = 'verify'")
        metrics = {
            "materialsReused": materials_reused,
            "materialTaskLinks": material_task_links,
            "reuseExtra": max(material_task_links - materials_linked, 0),
            "tasksPreparing": tasks_preparing,
            "tasksCompleted": tasks_completed,
            "tasksPending": tasks_pending,
            "casesVerify": cases_verify,
        }
    return {
        "metrics": metrics,
        "definitions": METRIC_DEFINITIONS,
        "source": "系统真实操作记录（材料引用、计划任务状态、核实意向），不含估算与节省量换算。",
        "memberId": member_id or None,
    }


def dispatch(method, path, body, query=None):
    _require(method == "GET" and path in ("", "metrics"), "未知的服务指标接口。", "not_found", 404)
    member_id = (query or {}).get("memberId")
    if member_id:
        _uuid(member_id, "成员编号无效。")
    return compute(member_id or None)
