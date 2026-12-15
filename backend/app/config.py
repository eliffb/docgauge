from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, Field, PostgresDsn, RedisDsn, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.modules.providers.llm.config import ModelConfig, check_unique

# The secret committed in .env.example and docker-compose.yml starts with this.
DEV_SECRET_PREFIX = "dev-only"  # noqa: S105


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="DOCGAUGE_", env_file=("../.env", ".env"), extra="ignore"
    )

    environment: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["console", "json"] = "console"
    # No defaults: a missing connection setting or secret must fail at startup.
    database_url: PostgresDsn
    redis_url: RedisDsn
    jwt_secret: SecretStr = Field(min_length=32)

    # Shared with the web server, which passes on the address of the real client. Without it,
    # every browser would share one address and one limit for failed logins.
    proxy_secret: SecretStr | None = Field(default=None, min_length=32)

    # A token cannot be withdrawn before it expires, so do not make this long.
    access_token_minutes: int = Field(default=8 * 60, gt=0)

    # Must be the same directory for the API and the worker.
    storage_dir: Path = Path(__file__).resolve().parents[2] / "storage"
    max_upload_bytes: int = Field(default=50 * 1024 * 1024, gt=0)
    # "docling" finds tables and headings, but is much slower and needs the larger image of
    # docker-compose.docling.yml. Must be the same for the API and the worker.
    parser: Literal["pdfium", "docling"] = "pdfium"
    max_pdf_pages: int = Field(default=500, gt=0)

    # The service in /inference. The model must be the one that it runs, as "name@revision".
    inference_url: str = "http://127.0.0.1:8100"
    embedding_model: str = "BAAI/bge-m3@5617a9f61b028005a4858fdac845db406aefb181"
    # Off without a name. Reading 30 texts per question takes 0.6 s on a GPU but 22 s on a CPU.
    reranker_model: str = ""

    # Language models for answers, as a JSON list. See .env.example. Without any, questions
    # cannot be answered, but everything else works.
    llm_models: Annotated[list[ModelConfig], AfterValidator(check_unique)] = []

    # A worker that stops renewing its lease for this long is considered dead.
    # One page may take up to a minute of OCR, so do not go much below two minutes.
    job_lease_seconds: int = Field(default=120, ge=10)
    job_max_attempts: int = Field(default=3, ge=1)

    @model_validator(mode="after")
    def reject_public_secret_in_production(self) -> Self:
        if self.environment == "production":
            for name, secret in (
                ("DOCGAUGE_JWT_SECRET", self.jwt_secret),
                ("DOCGAUGE_PROXY_SECRET", self.proxy_secret),
            ):
                if secret and secret.get_secret_value().startswith(DEV_SECRET_PREFIX):
                    raise ValueError(f"{name} still has the public development value")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from the environment
