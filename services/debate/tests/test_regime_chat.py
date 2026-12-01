import hashlib
import json
from pathlib import Path

from fastapi.testclient import TestClient

from test_api import FakeQueue, FakeReader, FakeTokens, H, api, c
from test_debate import FakeLLM, make, run, types
from evidence import build_bundle


VERSION = "20261118T062814Z"
FIXTURE = Path(__file__).resolve().parents[2] / "market-regime/tests/fixtures/regime_snapshot.sample.json"


def start(client):
    return client.post("/debates", json={
        "prepare_only": True, "target_roles": ["market"],
        "selected_sources": [{"kind": "regime", "id": VERSION}],
    }, headers=H)


def snapshot_row():
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload.update(data_mode="fabric_gold", snapshot_version=VERSION)
    text = json.dumps(payload, ensure_ascii=False)
    return {"snapshot_version": VERSION, "as_of": payload["as_of"], "data_mode": "fabric_gold",
            "payload_text": text, "payload_sha256": hashlib.sha256(text.encode()).hexdigest()}


def test_market_regime_question_uses_the_frozen_verified_snapshot(tmp_path):
    queue = FakeQueue()
    # A standalone market-regime question does not require an existing stress run.
    app = api.create_app(api.Deps(queue, FakeReader(), FakeTokens(), default_run_id="missing",
                                  allow_dev_user_header=True))
    with TestClient(app) as client:
        response = start(client)
        assert response.status_code == 202, response.text
        invalid = client.post("/debates", json={"selected_sources": [
            {"kind": "regime", "id": VERSION}, {"kind": "market", "id": "intraday"},
        ]}, headers=H)
        assert invalid.status_code == 422
    request = c.DebateRequest.model_validate(queue.sent[0][2])
    orch, store, sender = make(FakeLLM(), run_dir=tmp_path)
    store.regime_snapshots[VERSION] = snapshot_row()
    run(orch.handle(request))

    assert types(sender) == ["debate.accepted", "debate.evidence_ready", "debate.completed"]
    evidence = sender.sent[1][1]["payload"]
    assert evidence["state_date"] == "2026-11-17"
    assert evidence["selected_sources"][0]["id"] == VERSION
    assert all(source["kind"] == "selected_regime" for source in evidence["sources"])
    assert any(item["label"] == "KOSPI" and item["value"] == 2962.77 for item in evidence["d_public"])
    assert "이후 수익률은 제공되지 않습니다" in evidence["sources"][1]["excerpt"]

    store.regime_snapshots.clear()
    question = c.DebateRequest(
        type="user_question", request_id="regime-question", debate_id=request.debate_id, user_id=request.user_id,
        run_id=request.run_id, created_at=request.created_at,
        question=c.UserQuestion(question_id="q-regime", text="현재 국면과 근거를 설명해 주세요.", target_roles=["market"]),
    )
    run(orch.handle(question))
    _, prompt = orch.llm.calls[0]
    assert prompt["phase"] == "USER_ANSWER"
    assert prompt["result_version"] == "market-regime-review"
    assert prompt["live_snapshot_id"] is None
    assert any(source["doc_id"] == VERSION for source in prompt["S_sources"])
    assert any(source["metric_id"] == "regime_confidence" and source["unit"] == "ratio" for source in prompt["D_sources"])
    assert any(message["type"] == "message.created" for _, message in sender.sent)


def test_market_regime_rejects_the_snapshot_when_integrity_check_fails(tmp_path):
    orch, store, sender = make(run_dir=tmp_path)
    store.regime_snapshots[VERSION] = dict(snapshot_row(), payload_sha256="0" * 64)
    request = c.DebateRequest(type="debate_start", request_id="bad-regime", debate_id="d-bad", user_id="u1",
                              run_id="missing", created_at="2026-11-18T06:30:00Z",
                              selected_sources=[c.SourceSelection(kind="regime", id=VERSION)])
    run(orch.handle(request))
    assert run(store.get_debate("d-bad"))["status"] == "failed"
    assert sender.sent[1][1]["payload"]["selected_sources"][0]["status"] == "unavailable"
    assert not orch.llm.calls


def test_direction_v2_labels_probabilities_as_volatility_states():
    fixture = FIXTURE.parents[4] / "apps/web/quote-monitor/site/whatif-v6/assets/market-regime/sample/regime_snapshot.sample.json"
    snapshot = json.loads(fixture.read_text(encoding="utf-8"))
    bundle = build_bundle("d-v2", {"run_id": "market-regime-review"}, None, regime=snapshot)
    rows = {row["metric_id"]: row for row in bundle["D_sources"]}
    assert "regime_confidence" not in rows
    assert not any(metric.startswith("regime_probability_") for metric in rows)
    assert rows["regime_vol_probability_mid"]["value"] == snapshot["current"]["vol_probabilities"]["mid"]
    assert "중변동" in rows["regime_vol_probability_mid"]["label"]
    assert "방향 규칙" in bundle["S_sources"][0]["excerpt"]
