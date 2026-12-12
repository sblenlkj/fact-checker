"""OpenRouter configuration and adapter checks without network calls."""

from fact_checker.adapters.outbound.llm.openrouter import create_openrouter_chat_model
from fact_checker.core.config import OpenRouterSettings, Settings
from fact_checker.evaluation.evaluators.llm_judge import create_judge_model


def test_openrouter_provider(monkeypatch):
    monkeypatch.setenv("LLM_KIND", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("OPENROUTER_MODEL", "test/model")
    monkeypatch.setenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    monkeypatch.setenv("OPENROUTER_TEMPERATURE", "0.0")
    settings = Settings(
        _env_file=None,
        embeddings_enabled=False,
        tracing_enabled=False,
        internet_search_enabled=False,
    )
    assert isinstance(settings.llm_settings, OpenRouterSettings)
    model = create_openrouter_chat_model(settings.llm_settings)
    assert model.model_name == "test/model"
    assert str(model.openai_api_base) == "https://openrouter.ai/api/v1"
    assert model.temperature == 0.0
    assert create_judge_model("openrouter").model_name == "test/model"
