from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db.models import User
from app.modules.providers.llm.config import ModelConfig
from tests.integration.conftest import auth_header

pytestmark = pytest.mark.integration

MakeUser = Callable[[], User]

FAKE = ModelConfig(id="fake", label="Fake model", provider="fake", model="fake-1")
CLAUDE = ModelConfig(
    id="claude",
    label="Claude",
    provider="anthropic",
    model="claude-opus-5-5",
    api_key_env="DOCGAUGE_TEST_NO_SUCH_KEY",
)


@pytest.fixture(autouse=True)
def models(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "llm_models", [FAKE, CLAUDE])


def test_the_configured_models_are_listed(client: TestClient, make_user: MakeUser) -> None:
    response = client.get("/api/v1/models", headers=auth_header(make_user()))

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {
                "id": "fake",
                "label": "Fake model",
                "provider": "fake",
                "model": "fake-1",
                "hosted": False,
                "vision": False,
            },
            {
                "id": "claude",
                "label": "Claude",
                "provider": "anthropic",
                "model": "claude-opus-5-5",
                "hosted": True,
                "vision": False,
            },
        ]
    }
    assert "api_key_env" not in response.text


def test_a_model_can_be_checked(client: TestClient, make_user: MakeUser) -> None:
    headers = auth_header(make_user())

    fake = client.post("/api/v1/models/fake/health", headers=headers)
    assert fake.status_code == 200
    assert fake.json()["available"] is True

    # No key in the environment: not available, and no request leaves the server.
    claude = client.post("/api/v1/models/claude/health", headers=headers)
    assert claude.json()["available"] is False

    unknown = client.post("/api/v1/models/gpt/health", headers=headers)
    assert (unknown.status_code, unknown.json()["code"]) == (404, "model_not_found")


def test_models_need_a_signed_in_user(client: TestClient) -> None:
    assert client.get("/api/v1/models").status_code == 401
    assert client.post("/api/v1/models/fake/health").status_code == 401
