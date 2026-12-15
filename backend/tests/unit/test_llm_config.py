import json
import tomllib
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.main import VERSION
from app.modules.providers.llm.anthropic import AnthropicProvider
from app.modules.providers.llm.base import Message
from app.modules.providers.llm.config import MissingApiKeyError, ModelConfig, build_provider
from app.modules.providers.llm.fake import FakeLLMProvider
from app.modules.providers.llm.openai_compatible import OpenAICompatibleProvider

OLLAMA: dict[str, Any] = {
    "id": "local",
    "label": "Qwen, Ollama",
    "provider": "openai_compatible",
    "model": "qwen2.5:0.5b",
    "base_url": "http://host.docker.internal:11434/v1",
}
CLAUDE: dict[str, Any] = {
    "id": "claude",
    "label": "Claude Opus 5.5",
    "provider": "anthropic",
    "model": "claude-opus-5-5",
    "api_key_env": "ANTHROPIC_API_KEY",
}


@pytest.mark.parametrize(
    ("config", "problem"),
    [
        ({**OLLAMA, "base_url": None}, "needs a base_url"),
        ({**CLAUDE, "api_key_env": None}, "needs api_key_env"),
        ({**CLAUDE, "temperature": 0.2}, "do not accept a temperature"),
        ({**CLAUDE, "api_key_env": "sk-ant-the-key-itself"}, "api_key_env"),
        ({**OLLAMA, "id": "Local Model"}, "id"),
        ({**OLLAMA, "unknown": 1}, "unknown"),
    ],
)
def test_a_wrong_model_setting_fails_at_startup(config: dict[str, Any], problem: str) -> None:
    with pytest.raises(ValidationError, match=problem):
        ModelConfig.model_validate(config)


def test_models_come_from_one_json_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCGAUGE_LLM_MODELS", f"[{_json(OLLAMA)}, {_json(CLAUDE)}]")
    models = Settings().llm_models  # type: ignore[call-arg]

    assert [model.id for model in models] == ["local", "claude"]
    assert [model.is_hosted for model in models] == [False, True]

    monkeypatch.setenv("DOCGAUGE_LLM_MODELS", f"[{_json(OLLAMA)}, {_json(OLLAMA)}]")
    with pytest.raises(ValidationError, match="unique: local"):
        Settings()  # type: ignore[call-arg]


def test_the_key_is_read_from_the_named_variable() -> None:
    claude = ModelConfig.model_validate(CLAUDE)

    assert isinstance(build_provider(claude, {"ANTHROPIC_API_KEY": "k"}), AnthropicProvider)
    with pytest.raises(MissingApiKeyError, match="ANTHROPIC_API_KEY is not set"):
        build_provider(claude, {})
    ollama = ModelConfig.model_validate(OLLAMA)
    assert isinstance(build_provider(ollama, {}), OpenAICompatibleProvider)
    fake = ModelConfig.model_validate(
        {"id": "fake", "label": "Fake", "provider": "fake", "model": "fake"}
    )
    assert isinstance(build_provider(fake, {}), FakeLLMProvider)


def test_a_request_carries_the_settings_of_its_model() -> None:
    config = ModelConfig.model_validate({**OLLAMA, "temperature": 0, "max_output_tokens": 300})
    request = config.request([Message.text("user", "Hi")])

    assert (request.model, request.temperature, request.max_output_tokens) == (
        "qwen2.5:0.5b",
        0,
        300,
    )
    assert (
        config.request([Message.text("user", "Hi")], max_output_tokens=10).max_output_tokens == 10
    )


def test_the_api_reports_the_version_of_the_project() -> None:
    project = tomllib.loads((Path(__file__).parents[2] / "pyproject.toml").read_text("utf-8"))
    assert project["project"]["version"] == VERSION


def _json(config: dict[str, Any]) -> str:
    return json.dumps(config)
