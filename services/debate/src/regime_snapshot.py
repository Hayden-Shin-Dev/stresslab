"""Shared integrity checks for the dashboard and market-regime debate evidence."""
import hashlib
import json

class SnapshotRejected(Exception):
    """조회한 행을 쓸 수 없음. 메시지는 코드만 담습니다(DB 오류 내용은 응답에 넣지 않음)."""


def validate_snapshot_row(row) -> dict:
    if not row:
        raise SnapshotRejected("NO_SNAPSHOT_ROWS")
    text = row.get("payload_text")
    if not isinstance(text, str):
        raise SnapshotRejected("PAYLOAD_MISSING")
    expected = (row.get("payload_sha256") or "").strip().lower()
    if hashlib.sha256(text.encode("utf-8")).hexdigest() != expected:
        raise SnapshotRejected("SNAPSHOT_SHA256_MISMATCH")
    try:
        payload = json.loads(text)
    except ValueError:
        raise SnapshotRejected("PAYLOAD_NOT_JSON") from None
    if (not isinstance(payload, dict) or payload.get("schema") != "market_regime_snapshot"
            or type(payload.get("schema_version")) is not int or payload.get("schema_version") != 1):
        raise SnapshotRejected("SNAPSHOT_SCHEMA_UNSUPPORTED")
    if row.get("data_mode") != "fabric_gold" or payload.get("data_mode") != "fabric_gold":
        raise SnapshotRejected("SYNTHETIC_SNAPSHOT_REFUSED")
    return payload
