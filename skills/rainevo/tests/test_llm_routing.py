from __future__ import annotations

from skills.rainevo.core import llm_config


ROUTE_ENV_VARS = (
    "RAINEVO_BASIC_COMPILE_MODEL_CHAIN",
    "WIKI_BASIC_COMPILE_MODEL_CHAIN",
    "RAINEVO_FINAL_COMPILE_MODEL_CHAIN",
    "WIKI_FINAL_COMPILE_MODEL_CHAIN",
    "RAINEVO_SENTIMENT_MODEL_CHAIN",
    "SENTIMENT_MODEL_CHAIN",
)


def _clear_route_env(monkeypatch) -> None:
    for name in ROUTE_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def test_default_semantic_routes_use_requested_models(monkeypatch) -> None:
    _clear_route_env(monkeypatch)

    assert llm_config.get_llm_route_chain("basic_compile") == ["zai/glm-5-turbo", "zai/glm-5.2", "deepseek/deepseek-v4-flash"]
    assert llm_config.get_llm_route_chain("final_compile") == ["deepseek/deepseek-v4-flash"]
    assert llm_config.get_llm_route_chain("sentiment") == ["deepseek/deepseek-v4-flash"]


def test_default_route_preserves_legacy_fallback_chain(monkeypatch) -> None:
    _clear_route_env(monkeypatch)

    assert llm_config.get_llm_route_chain(None) == list(llm_config._FALLBACK_CHAIN)
    assert llm_config.get_llm_route_chain("unknown-route") == list(llm_config._FALLBACK_CHAIN)


def test_route_env_override_keeps_chain_local_to_route(monkeypatch) -> None:
    _clear_route_env(monkeypatch)
    monkeypatch.setenv("RAINEVO_BASIC_COMPILE_MODEL_CHAIN", "glm5/a,glm5/b")
    monkeypatch.setenv("RAINEVO_FINAL_COMPILE_MODEL_CHAIN", "deepseek/final")

    assert llm_config.get_llm_route_chain("basic_compile") == ["glm5/a", "glm5/b"]
    assert llm_config.get_llm_route_chain("final_compile") == ["deepseek/final"]
    assert llm_config.get_llm_route_chain("sentiment") == ["deepseek/deepseek-v4-flash"]


def test_call_llm_uses_route_chain(monkeypatch) -> None:
    _clear_route_env(monkeypatch)
    seen: list[str] = []

    def fake_try_single_model(prompt, system_prompt, max_tokens, temperature, resolved_model, timeout, response_format=None):
        seen.append(resolved_model)
        return {"ok": True, "content": resolved_model, "model": resolved_model, "retries": 0}

    monkeypatch.setattr(llm_config, "_try_single_model", fake_try_single_model)

    result = llm_config.call_llm("hello", route="basic_compile")

    assert result["ok"] is True
    assert result["content"] == "zai/glm-5-turbo"
    assert result["model"] == "zai/glm-5-turbo"
    assert seen == ["zai/glm-5-turbo"]


def test_explicit_model_overrides_route(monkeypatch) -> None:
    _clear_route_env(monkeypatch)
    seen: list[str] = []

    def fake_try_single_model(prompt, system_prompt, max_tokens, temperature, resolved_model, timeout, response_format=None):
        seen.append(resolved_model)
        return {"ok": True, "content": resolved_model, "model": resolved_model, "retries": 0}

    monkeypatch.setattr(llm_config, "_try_single_model", fake_try_single_model)

    result = llm_config.call_llm("hello", route="basic_compile", model="deepseek/custom")

    assert result["ok"] is True
    assert result["content"] == "deepseek/custom"
    assert result["model"] == "deepseek/custom"
    assert seen == ["deepseek/custom"]


def test_call_llm_fallback_chain_uses_all_models_on_failure(monkeypatch) -> None:
    _clear_route_env(monkeypatch)
    seen: list[str] = []

    def fake_try_single_model(prompt, system_prompt, max_tokens, temperature, resolved_model, timeout, response_format=None):
        seen.append(resolved_model)
        return {"ok": False, "content": "", "model": "", "retries": 7}

    monkeypatch.setattr(llm_config, "_try_single_model", fake_try_single_model)

    result = llm_config.call_llm("hello", route=None)

    assert result["ok"] is False
    assert result["content"] == ""
    assert seen == ["zai/glm-5-turbo", "zai/glm-5.2", "deepseek/deepseek-v4-flash"]
