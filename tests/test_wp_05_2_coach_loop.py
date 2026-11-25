"""The first provider response selects work; the second can only voice evidence."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app import orchestrator
from test_wp_05_1_coach_context import chat, provider, tool_response
from test_exercise_context_keyboard_cleanup import coach_db


def text_response(text):
    return SimpleNamespace(output_text=text, status="completed", output=[])


@pytest.mark.parametrize("second_outcome", ["text", "timeout", "tool", "incomplete"])
async def test_confirmed_receipt_and_tools_disabled(chat, monkeypatch, second_outcome):
    engine_calls = []

    def status(_user_id, _args):
        engine_calls.append("status")
        return {
            "plan_active": True, "state": "ACTIVE", "current_day": 2,
            "days_total": 7, "steps_completed": 1, "steps_total": 7,
            "plan_id": 987, "diagnostic": "internal text",
        }

    async def reply(**request):
        if "tools" in request:
            assert request["parallel_tool_calls"] is False
            return tool_response("get_plan_status", "{}")
        assert request["tool_choice"] == "none"
        assert request["store"] is False
        receipt = json.loads(request["input"][-1]["content"])["backend_receipt"]
        assert receipt == {
            "tool": "get_plan_status", "status": "confirmed", "facts": {
                "completed_action": "get_plan_status", "plan_active": True, "state": "ACTIVE",
                "current_day": 2, "days_total": 7, "steps_completed": 1, "steps_total": 7,
            },
        }
        if second_outcome == "timeout":
            raise TimeoutError()
        if second_outcome == "tool":
            return tool_response("pause_plan", "{}")
        if second_outcome == "incomplete":
            result = text_response("I paused it")
            result.status = "incomplete"
            return result
        return text_response("You're on day 2 of 7, with one exercise completed.")

    monkeypatch.setattr(orchestrator, "_build_tool_registry", lambda: {"get_plan_status": status})
    model = provider(monkeypatch, reply)
    output = await orchestrator.handle_incoming_message(1, "How far through my plan am I?")
    assert model.await_count == 2
    assert engine_calls == ["status"]
    if second_outcome == "text":
        assert output["reply_text"] == "You're on day 2 of 7, with one exercise completed."
    else:
        assert "День 2 з 7" in output["reply_text"]


async def test_multiple_calls_in_one_model_response_execute_nothing(chat, monkeypatch):
    result = tool_response("pause_plan", "{}")
    result.output.extend(tool_response("change_day_time", '{"hhmm":"16:00"}').output)
    model = provider(monkeypatch, lambda **_: result)
    registry = Mock(side_effect=AssertionError("multiple tool calls reached dispatch"))
    monkeypatch.setattr(orchestrator, "_build_tool_registry", registry)
    response = await orchestrator.handle_incoming_message(1, "Постав на паузу і зміни час")
    assert response["reply_text"] == orchestrator._INVALID_ASSISTANT_ACTION_REPLY
    model.assert_awaited_once()
    registry.assert_not_called()


@pytest.mark.parametrize(("backend", "expected"), [
    ({"status": "needs_evening_time"}, "О котрій зручно"),
    ({"status": "error", "code": "switch_reconciliation_failed", "persisted": True}, "ще не узгоджено"),
    ({"status": "error", "code": "postproof_failed"}, "Не вдалося остаточно перевірити"),
    (TimeoutError(), "Не вдалося підтвердити результат дії"),
])
async def test_nonconfirmed_mutation_keeps_factual_copy(chat, monkeypatch, backend, expected):
    _, live = chat

    async def pending(_user, value):
        live.pending = value

    monkeypatch.setattr(orchestrator.session_memory, "set_pending_action", pending, raising=False)
    handler = Mock(side_effect=backend if isinstance(backend, Exception) else None, return_value=backend)
    monkeypatch.setattr(orchestrator, "_build_tool_registry", lambda: {"switch_plan_format": handler})
    model = provider(monkeypatch, lambda **_: tool_response("switch_plan_format", '{"plan_type":"MEDIUM"}'))
    result = await orchestrator.handle_incoming_message(1, "Так, перемкни на 14 днів")
    assert expected in result["reply_text"]
    model.assert_awaited_once()
    handler.assert_called_once()
