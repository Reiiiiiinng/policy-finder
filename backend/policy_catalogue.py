# -*- coding: utf-8 -*-
"""政策目录的确定性序列化、内容寻址和只追加快照。"""
import hashlib
import json
import math
from pathlib import Path

import policy_engine as engine


ALGORITHM = "policy-catalogue-canonical-json-v1"
REGION_KEYS = {"广州市": "guangzhou", "佛山市": "foshan"}


def _validate_json(value):
    """拒绝非有限浮点数和非字符串键，避免平台相关的 JSON 表现。"""
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Policy catalogues cannot contain non-finite numbers.")
        return
    if isinstance(value, list):
        for item in value:
            _validate_json(item)
        return
    if isinstance(value, dict) and all(isinstance(key, str) for key in value):
        for key, item in value.items():
            _validate_json(key)
            _validate_json(item)
        return
    raise ValueError("Policy catalogues must contain only deterministic JSON values.")


def canonical_bytes(catalogue):
    """RFC 8259 数据模型；UTF-8、无 BOM、键排序、无空白，跨平台一致。"""
    _validate_json(catalogue)
    text = json.dumps(catalogue, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)
    return text.encode("utf-8")


def catalogue_digest(catalogue):
    return hashlib.sha256(canonical_bytes(catalogue)).hexdigest()


def load_current(region):
    key = REGION_KEYS.get(region)
    if key is None:
        raise ValueError("Unsupported policy catalogue region.")
    path = Path(engine.DATABASES[key])
    with path.open("r", encoding="utf-8-sig", newline=None) as stream:
        catalogue = json.load(stream)
    version = catalogue.get("version")
    if not isinstance(version, str) or not version:
        raise ValueError("Policy catalogue version is missing.")
    return catalogue


def metadata(catalogue, region):
    return {
        "region": region,
        "catalogue_version": catalogue["version"],
        "catalogue_sha256": catalogue_digest(catalogue),
        "canonicalization": ALGORITHM,
    }


def register_current(connection, region, now):
    """按内容哈希只追加；相同 version 的不同内容也绝不会覆盖旧快照。"""
    catalogue = load_current(region)
    values = metadata(catalogue, region)
    content = canonical_bytes(catalogue).decode("utf-8")
    connection.execute(
        """INSERT INTO policy_catalogue_snapshots(
               region,catalogue_version,catalogue_sha256,canonicalization,
               content_json,recoverable,unavailable_reason,created_at)
           VALUES(?,?,?,?,?,1,NULL,?) ON CONFLICT(region,catalogue_sha256) DO NOTHING""",
        (region, values["catalogue_version"], values["catalogue_sha256"],
         ALGORITHM, content, now),
    )
    return {**values, "catalogue_recoverable": 1, "catalogue_note": None}


def current_matches(region, version, digest):
    if not version or not isinstance(digest, str):
        return False
    try:
        current = metadata(load_current(region), region)
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return (current["catalogue_version"], current["catalogue_sha256"]) == (version, digest)
