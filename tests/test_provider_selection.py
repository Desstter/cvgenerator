"""Provider-specific request formats and explicit model selection, without external calls."""
from types import SimpleNamespace

from app.services import ai_adapter


def test_openai_uses_responses_api_json_without_storing(monkeypatch):
    calls = []
    provider = object.__new__(ai_adapter.OpenAIProvider)
    provider.model = "gpt-6.2-sol"
    provider.config = SimpleNamespace(openai_max_tokens=2000, openai_service_tier="fast")
    provider.client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kw: calls.append(kw) or SimpleNamespace(output_text='{"ok": true}')))
    assert provider.chat_json("Return JSON", "test") == {"ok": True}
    assert calls[0]["model"] == "gpt-6.2-sol"
    assert calls[0]["store"] is False
    assert calls[0]["service_tier"] == "fast"
    assert calls[0]["text"] == {"format": {"type": "json_object"}}
    assert "max_tokens" not in calls[0]


def test_default_openai_model_is_sol():
    from app.config import Settings
    assert Settings.model_fields["openai_model"].default == "gpt-6.2-sol"
    assert Settings.model_fields["openai_service_tier"].default == ""


def test_openai_omits_service_tier_when_empty():
    calls = []
    provider = object.__new__(ai_adapter.OpenAIProvider)
    provider.model = "gpt-6.2-sol"
    provider.config = SimpleNamespace(openai_max_tokens=2000, openai_service_tier="")
    provider.client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kw: calls.append(kw) or SimpleNamespace(output_text='{"ok": true}')))
    assert provider.chat_json("Return JSON", "test") == {"ok": True}
    assert calls[0]["model"] == "gpt-6.2-sol"
    assert "service_tier" not in calls[0]


def test_deepseek_uses_chat_json_and_exact_model():
    calls = []
    provider = object.__new__(ai_adapter.DeepSeekProvider)
    provider.model = "deepseek-v4-pro"
    provider.config = SimpleNamespace(deepseek_max_tokens=2000)
    response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))])
    provider.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: calls.append(kw) or response)))
    assert provider.chat_json("Return JSON", "test") == {"ok": True}
    assert calls[0]["model"] == "deepseek-v4-pro"
    assert calls[0]["response_format"] == {"type": "json_object"}


def test_cli_accepts_sol_and_rejects_other_providers():
    import pytest
    from app.cli import parser
    base = ["--workspace", "work", "generate", "--job", "job.txt", "--provider"]
    args = parser().parse_args([*base, "openai", "--model", "gpt-6.2-sol"])
    assert (args.provider, args.model) == ("openai", "gpt-6.2-sol")
    for name in ("gemini", "deepseek", "claude"):
        with pytest.raises(SystemExit):
            parser().parse_args([*base, name])


def test_campaign_pin_and_no_cross_provider_fallback(tmp_path, monkeypatch):
    import openai
    import pytest
    from app.cli import write_json
    from app.services.provider_policy import ProviderPolicyError, openai_model
    monkeypatch.setattr(ai_adapter.settings, "cv_workspace", tmp_path)
    monkeypatch.setattr(ai_adapter.settings, "openai_model", "gpt-4o")
    campaign = {"provider": "openai", "model": "gpt-6.2-sol",
                "permissions": {"authorized_ai_provider": "openai"}}
    write_json(tmp_path / "campaign.json", campaign)
    calls = []
    monkeypatch.setattr(openai, "OpenAI", lambda **kw: calls.append(kw["base_url"]) or object())
    assert ai_adapter.get_provider().model == "gpt-6.2-sol"
    assert calls == ["https://api.openai.com/v1"]
    with pytest.raises(ProviderPolicyError):
        openai_model("openai", "gpt-6-luna")
    for request in ("gemini", "deepseek", "claude", "other"):
        with pytest.raises(ProviderPolicyError):
            ai_adapter.get_provider(request)
    for stale in ({"provider": "gemini"}, {"permissions": {"authorized_ai_provider": "gemini"}},
                  {"permissions": {}}, {"model": "gemini-2.5-flash"}):
        write_json(tmp_path / "campaign.json", {**campaign, **stale})
        with pytest.raises(ProviderPolicyError):
            ai_adapter.get_provider()
    assert len(calls) == 1


def test_web_rejects_non_openai_before_provider(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    def unexpected(*args):
        raise AssertionError("No network should be attempted")
    monkeypatch.setattr(main, "get_provider", unexpected)
    response = TestClient(main.app).post("/api/adapt", data={"job_description": "SQL", "provider_name": "gemini"})
    assert response.status_code == 400
    assert "OpenAI" in response.json()["detail"]


def test_mcp_rejects_even_self_consistent_old_campaign(tmp_path, monkeypatch):
    import pytest
    from app import mcp_server
    from app.cli import write_json
    monkeypatch.setenv("CV_WORKSPACE", str(tmp_path))
    write_json(tmp_path / "campaign.json", {"provider": "gemini", "permissions": {"authorized_ai_provider": "gemini"}})
    with pytest.raises(ValueError, match="not authorized"):
        mcp_server.generate("SQL developer")


def test_codex_campaign_rejects_a_different_launcher(tmp_path):
    import pytest
    from app.runner import command
    from app.cli import write_json
    write_json(tmp_path / "campaign.json", {"workspace": str(tmp_path), "agent": "codex"})
    with pytest.raises(ValueError, match="different agent"):
        command("claude", tmp_path, "prepare")
