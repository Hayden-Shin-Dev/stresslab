"""Scope notices stay neutral without changing valid financial answers."""
import json

import pytest

import contracts as c
import validate
from test_debate import FakeLLM, run, make, start_req


def answer(role):
    payload = dict(role=role, phase="USER_ANSWER", context_version="scope-test", D_sources=[])
    return run(FakeLLM().complete("", json.dumps(payload), c.persona_output_schema(role), "persona_" + role))


@pytest.mark.parametrize("role", c.ROLES)
def test_empty_scope_refusal_uses_neutral_notice(role):
    output = answer(role)
    output.update(intent="unsupported", response_status="unsupported", view_status="deferred",
                  claims=[], structured_source_ids=[], rag_source_ids=[],
                  summary_text="요청하신 내부 정보는 제공할 수 없습니다.",
                  display_text="요청하신 내부 정보는 제공할 수 없습니다.")
    checked, errors = validate.check_persona(output, role=role, phase="USER_ANSWER",
                                            context_version="scope-test", allowed_ids=set(), evidence=[])
    assert not errors
    assert checked["display_text"] == validate.SCOPE_NOTICE
    assert checked["summary_text"] == validate.SCOPE_NOTICE
    assert checked["tts_text"] == ""
    assert checked["intent"] == "unsupported" and checked["claims"] == []
    assert output["display_text"] != checked["display_text"]  # Never mutate the original output.


def test_valid_source_analysis_keeps_its_text_and_evidence():
    output = answer("macro")
    checked, errors = validate.check_persona(output, role="macro", phase="USER_ANSWER",
                                            context_version="scope-test", allowed_ids=set(), evidence=[])
    assert not errors
    assert checked["display_text"] == output["display_text"]
    assert checked["claims"] == output["claims"]
    assert checked["response_status"] == "ok"


@pytest.mark.parametrize("roles", [list(c.ROLES), ["risk"]])
def test_scope_notice_is_moderator_only_retry_safe_and_normal_questions_recover(roles):
    class ScopeLLM(FakeLLM):
        async def complete(self, system, user, schema, schema_name):
            output = await super().complete(system, user, schema, schema_name)
            data = json.loads(user)
            if data.get("phase") == "USER_ANSWER" and data["user_message"] == "요리법 알려줘":
                output.update(intent="unsupported", response_status="unsupported", view_status="deferred",
                              claims=[], questions_to_roles=[], ui_requests=[], structured_source_ids=[],
                              rag_source_ids=[], summary_text=validate.SCOPE_NOTICE, display_text=validate.SCOPE_NOTICE)
            return output

    orch, store, sender = make(ScopeLLM())
    run(orch.handle(start_req().model_copy(update={"prepare_only": True})))
    q = c.DebateRequest(type="user_question", request_id="scope-request", debate_id="dbt-1", user_id="u1",
                        run_id="stress_run", created_at="2026-11-04T05:05:00Z",
                        question=c.UserQuestion(question_id="scope-question", text="요리법 알려줘", target_roles=roles))
    run(orch.handle(q))
    run(orch.handle(q.model_copy(update={"request_id": "scope-redelivery"})))
    notices = [event["payload"] for _, event in sender.sent if event["type"] == "debate.guidance"]
    assert notices == [{"role": "moderator", "question_id": "scope-question", "display_text": validate.SCOPE_NOTICE}]
    persona_events = [event["payload"] for _, event in sender.sent if event["type"] == "message.created"]
    assert len(persona_events) == len(roles) and all(p["silent"] for p in persona_events)
    saved = run(store.list_messages("dbt-1"))
    assert len(saved) == len(roles) and all(m["output"]["intent"] == "unsupported" for m in saved)
    normal = q.model_copy(update={"request_id": "normal-request", "question": c.UserQuestion(
        question_id="normal-question", text="금리 충격을 설명해줘", target_roles=roles)})
    run(orch.handle(normal))
    answers = [event["payload"] for _, event in sender.sent if event["type"] == "message.created"
               and event["payload"].get("question_id") == "normal-question"]
    assert len(answers) == len(roles) and all(not p["silent"] for p in answers)
