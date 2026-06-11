from __future__ import annotations

from decimal import Decimal

from skills.SupremeFormless.core.llm import caller
from skills.SupremeFormless.modules.pnl import realized_pnl


def test_call_llm_falls_back_to_xuanwu_when_mimo_circuit_is_open(monkeypatch):
    calls: list[str] = []

    def fake_try_single_model(
        prompt,
        system_prompt,
        max_tokens,
        temperature,
        resolved_model,
        response_format,
    ):
        calls.append(resolved_model)
        if resolved_model == caller._DEFAULT_MODEL:
            return {
                "ok": False,
                "content": "",
                "error": "unicom-cloud circuit open",
                "model": resolved_model,
                "rate_limited": True,
                "circuit_open": True,
            }
        return {
            "ok": True,
            "content": "xuanwu fallback",
            "model": resolved_model,
            "retries": 0,
        }

    monkeypatch.setattr(caller, "_get_model", lambda: caller._DEFAULT_MODEL)
    monkeypatch.setattr(caller, "_try_single_model", fake_try_single_model)

    result = caller.call_llm("ping")

    assert result["ok"] is True
    assert result["content"] == "xuanwu fallback"
    assert calls == [caller._DEFAULT_MODEL, caller._XUANWU_FALLBACK_MODEL]


def test_call_llm_falls_back_to_minimax_when_mimo_and_xuanwu_are_unavailable(monkeypatch):
    calls: list[str] = []

    def fake_try_single_model(
        prompt,
        system_prompt,
        max_tokens,
        temperature,
        resolved_model,
        response_format,
    ):
        calls.append(resolved_model)
        if resolved_model in {caller._DEFAULT_MODEL, caller._XUANWU_FALLBACK_MODEL}:
            return {
                "ok": False,
                "content": "",
                "error": "URLError: connection refused",
                "model": resolved_model,
            }
        return {
            "ok": True,
            "content": "minimax fallback",
            "model": resolved_model,
            "retries": 0,
        }

    monkeypatch.setattr(caller, "_get_model", lambda: caller._DEFAULT_MODEL)
    monkeypatch.setattr(caller, "_try_single_model", fake_try_single_model)

    result = caller.call_llm("ping")

    assert result["ok"] is True
    assert result["content"] == "minimax fallback"
    assert calls == [
        caller._DEFAULT_MODEL,
        caller._XUANWU_FALLBACK_MODEL,
        caller._BACKUP_MODEL,
    ]


def test_try_single_model_marks_circuit_open_as_rate_limited(monkeypatch):
    monkeypatch.setattr(caller, "_is_provider_circuit_open", lambda _provider: (True, 30.0))

    result = caller._try_single_model(
        "ping",
        system_prompt="",
        max_tokens=16,
        temperature=0,
        resolved_model=caller._DEFAULT_MODEL,
        response_format=None,
    )

    assert result["ok"] is False
    assert result["circuit_open"] is True
    assert result["rate_limited"] is True


def test_anthropic_messages_extracts_text_and_skips_thinking():
    assert caller._extract_anthropic_text(
        {
            "content": [
                {"type": "thinking", "thinking": "hidden"},
                {"type": "text", "text": "visible"},
            ]
        }
    ) == "visible"


def test_anthropic_messages_url_appends_v1_messages():
    assert caller._anthropic_messages_url("https://api.minimaxi.com/anthropic") == (
        "https://api.minimaxi.com/anthropic/v1/messages"
    )
    assert caller._anthropic_messages_url("https://api.minimaxi.com/anthropic/v1") == (
        "https://api.minimaxi.com/anthropic/v1/messages"
    )


def test_partial_buyback_status_keeps_residual_pending_finalizeable():
    assert realized_pnl._buyback_holding_status(has_residual_pending=True) == "active"
    assert realized_pnl._buyback_holding_status(has_residual_pending=False) == "active"

    assert realized_pnl._should_reactivate_after_pending_finalize("pending_close", 500) is True
    assert realized_pnl._should_reactivate_after_pending_finalize("pending_close", 0) is False
    assert realized_pnl._should_reactivate_after_pending_finalize("active", 500) is True


def test_t0_full_buyback_cost_inherits_sold_position_basis():
    cost = realized_pnl._calculate_t0_buyback_cost(
        buy_gross_amount=Decimal("16.52") * Decimal("101300"),
        buy_shares=101300,
        matched_original_cost=Decimal("16.79") * Decimal("92900"),
        matched_sell_amount=Decimal("16.52") * Decimal("92900"),
    )

    assert cost == Decimal("16.7676")
    assert cost > Decimal("16.52")


def test_t0_buyback_cost_keeps_existing_holding_basis_and_deferred_loss():
    cost = realized_pnl._calculate_t0_buyback_cost(
        buy_gross_amount=Decimal("16.52") * Decimal("101300"),
        buy_shares=108400,
        matched_original_cost=Decimal("16.79") * Decimal("92900"),
        matched_sell_amount=Decimal("16.52") * Decimal("92900"),
        existing_total_cost=Decimal("16.79") * Decimal("7100"),
    )

    assert cost == Decimal("16.7691")
