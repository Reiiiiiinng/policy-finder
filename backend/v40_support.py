"""V4.0 共享支撑：创建类写入接口的 operationId 幂等。

前端 PFBusiness.write 为每次写入生成 operationId，并在网络失败重试时复用同一编号。
服务端创建类接口必须按 (user_id, operation_id) 去重：重试返回首次响应，不产生重复记录；
同一编号携带不同内容则明确拒绝（idempotency_conflict）。
未携带 operationId 的调用保持原有行为（服务内部调用与旧测试兼容）。
"""
import hashlib

from followup_api import FollowupError, _json, _load, _require
from followup_identity import principal


def idempotent_write(connection, body, path, now, produce):
    operation_id = body.get("operationId") if isinstance(body, dict) else None
    if not operation_id:
        return produce()
    _require(isinstance(operation_id, str) and operation_id.isascii() and 0 < len(operation_id) <= 64,
             "请提供有效的操作编号。", "invalid_operation_id")
    digest = hashlib.sha256(_json([path, body]).encode("utf-8")).hexdigest()
    old = connection.execute("SELECT * FROM operations WHERE user_id=? AND operation_id=?",
                             (principal.get()[0], operation_id)).fetchone()
    if old is not None:
        if digest != old["request_hash"]:
            raise FollowupError(409, "idempotency_conflict", "该操作编号已用于不同内容。")
        return _load(old["response_json"])
    result = produce()
    connection.execute("INSERT INTO operations VALUES (?, ?, ?, ?, ?)",
                       (principal.get()[0], operation_id, digest, _json(result), now))
    return result
