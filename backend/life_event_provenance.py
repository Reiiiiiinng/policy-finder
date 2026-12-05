"""生活事件证据对象与官方来源白名单。

policy_source、family_fact、system_inference 是三个不兼容的对象；本模块不提供联网核验。
"""
import re
from urllib.parse import urlsplit, urlunsplit

from followup_api import FollowupError

EVIDENCE_KINDS = ("policy_source", "family_fact", "system_inference")
DIGEST = re.compile(r"^[0-9a-f]{64}$")

# 仅服务端代码评审可维护。机构匹配与精确域名缺一不可。
OFFICIAL_DOMAIN_RULES = {
    "www.foshan.gov.cn": {"issuers": {"佛山市医疗保障局", "佛山市民政局", "佛山市人民政府"}},
    "www.gd.gov.cn": {"issuers": {"广东省人民政府办公厅", "广东省人民政府"}},
    "www.gdzwfw.gov.cn": {"issuers": {"广东省政务服务数据管理局", "广东政务服务网"}},
    "mzj.gz.gov.cn": {"issuers": {"广州市民政局"}},
    "wjw.gz.gov.cn": {"issuers": {"广州市卫生健康委员会"}},
    "www.gz.gov.cn": {"issuers": {"广州市人民政府", "广州市医疗保障局", "广州市民政局"}},
    "www.nhc.gov.cn": {"issuers": {"国家卫生健康委员会"}},
    "www.lw.gov.cn": {"issuers": {"广州市荔湾区民政局", "广州市荔湾区人民政府"}},
}


def _error(message, code="invalid_source_evidence", status=400):
    raise FollowupError(status, code, message)


def _text(value, field, maximum=200):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        _error(f"证据字段 {field} 缺失或超长。")
    return value.strip()


def _official_url(value, issuer):
    """白名单按解析后的精确主机名匹配，不使用 gov.cn 子串或后缀作为证明。"""
    if not isinstance(value, str) or len(value) > 1000 or any(ord(c) < 32 for c in value):
        _error("官方证据地址无效。", "invalid_official_source")
    if "\\" in value or any(c.isspace() for c in value):
        _error("官方证据地址包含非法字符。", "invalid_official_source")
    try:
        parts = urlsplit(value)
        if (parts.scheme != "https" or parts.username is not None or parts.password is not None
                or not parts.hostname or parts.port not in (None, 443)):
            _error("官方证据必须使用白名单机构的 HTTPS 地址。", "invalid_official_source")
        host = parts.hostname.encode("idna").decode("ascii").lower().rstrip(".")
    except (ValueError, UnicodeError):
        _error("官方证据地址无法解析。", "invalid_official_source")
    rule = OFFICIAL_DOMAIN_RULES.get(host)
    if not rule or issuer not in rule["issuers"]:
        _error("官方域名或发布机构不在受信对应关系中。", "untrusted_official_domain", 422)
    normalized = urlunsplit(("https", host, parts.path, parts.query, ""))
    return normalized, host


def _common_material(evidence):
    issuer = _text(evidence.get("issuer"), "issuer")
    reference = _text(evidence.get("referenceNo"), "referenceNo")
    material_ref = _text(evidence.get("materialRef"), "materialRef", 300)
    digest = _text(evidence.get("materialSha256"), "materialSha256", 64).lower()
    if not DIGEST.fullmatch(digest):
        _error("原始材料内容摘要必须是 SHA-256。")
    url, host = _official_url(evidence.get("officialUrl"), issuer)
    return {
        "issuer": issuer,
        "referenceNo": reference,
        "officialUrl": url,
        "officialHost": host,
        "materialRef": material_ref,
        "materialSha256": digest,
        "issuedAt": _text(evidence.get("issuedAt"), "issuedAt", 30),
        "verifiedAt": _text(evidence.get("verifiedAt"), "verifiedAt", 40),
        "verifiedBy": _text(evidence.get("verifiedBy"), "verifiedBy"),
        "verificationMethod": _text(evidence.get("verificationMethod"), "verificationMethod"),
    }


def validate_family_fact(evidence, *, member_id, event_id, current_revision=None):
    """验证家庭事实证据的对象边界；不在此处虚构现实世界的核验结果。"""
    if not isinstance(evidence, dict) or evidence.get("evidenceKind") != "family_fact":
        _error("生活事件 official 只能引用 family_fact 证据。", "evidence_kind_mismatch", 422)
    if evidence.get("memberId") != member_id or evidence.get("eventId") != event_id:
        _error("家庭事实证据与当前成员或事件不匹配。", "evidence_scope_mismatch", 422)
    event_revision = evidence.get("eventRevision")
    if type(event_revision) is not int or event_revision < 1:
        _error("家庭事实证据必须绑定事件 revision。", "evidence_scope_mismatch", 422)
    if current_revision is not None and event_revision != current_revision:
        _error("家庭事实证据对应的事件版本已失效。", "stale_evidence_revision", 409)
    if any(key in evidence for key in ("rawContent", "fileContent", "materialContent", "imageBase64")):
        _error("不得在事件证据中存储原始材料正文或图片。", "excessive_evidence_content")
    result = {
        "evidenceKind": "family_fact",
        "evidenceId": _text(evidence.get("evidenceId"), "evidenceId"),
        "memberId": member_id,
        "eventId": event_id,
        "eventRevision": event_revision,
        "factType": _text(evidence.get("factType"), "factType"),
        "factScope": _text(evidence.get("factScope"), "factScope", 300),
    }
    result.update(_common_material(evidence))
    return result


def validate_policy_source(evidence):
    """政策来源证据独立校验；其结果不得写入生活事件来源。"""
    if not isinstance(evidence, dict) or evidence.get("evidenceKind") != "policy_source":
        _error("政策来源核验只能引用 policy_source 证据。", "evidence_kind_mismatch", 422)
    result = {
        "evidenceKind": "policy_source",
        "policyId": _text(evidence.get("policyId"), "policyId"),
        "title": _text(evidence.get("title"), "title", 300),
    }
    result.update(_common_material(evidence))
    return result


def validate_system_inference(provenance, *, member_id=None, event_id=None, current_revision=None):
    """系统推断只记录规则、输入和版本，不具有官方事实证明效力。"""
    if not isinstance(provenance, dict) or provenance.get("evidenceKind") != "system_inference":
        _error("系统推断必须使用 system_inference provenance。", "evidence_kind_mismatch", 422)
    inputs = provenance.get("inputEvents")
    if not isinstance(inputs, list) or not inputs:
        _error("系统推断缺少输入事件。")
    normalized_inputs = []
    for item in inputs:
        if (not isinstance(item, dict) or not isinstance(item.get("eventId"), str)
                or type(item.get("revision")) is not int or item["revision"] < 1):
            _error("系统推断输入事件或 revision 无效。")
        normalized_inputs.append({"eventId": item["eventId"], "revision": item["revision"]})
    if event_id and (len(normalized_inputs) != 1 or normalized_inputs[0]["eventId"] != event_id):
        _error("系统推断输入与当前事件不匹配。", "evidence_scope_mismatch", 422)
    if current_revision is not None and any(item["revision"] != current_revision for item in normalized_inputs):
        _error("系统推断对应的输入事件版本已失效。", "stale_evidence_revision", 409)
    return {
        "evidenceKind": "system_inference",
        "ruleId": _text(provenance.get("ruleId"), "ruleId"),
        "ruleVersion": _text(provenance.get("ruleVersion"), "ruleVersion"),
        "inputEvents": normalized_inputs,
        "inputFacts": provenance.get("inputFacts") if isinstance(provenance.get("inputFacts"), list) else [],
        "memberId": member_id or provenance.get("memberId"),
        "scene": _text(provenance.get("scene"), "scene"),
        "region": _text(provenance.get("region"), "region", 30),
        "generatedAt": _text(str(provenance.get("generatedAt") or ""), "generatedAt", 40),
    }
