from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, PostgresDsn, RedisDsn, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# The secret committed in .env.example and docker-compose.yml starts with this.
DEV_SECRET_PREFIX = "dev-only"  # noqa: S105


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="DOCGAUGE_", env_file=("../.env", ".env"), extra="ignore"
    )

    environment: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # No defaults: a missing connection setting or secret must fail at startup.
    database_url: PostgresDsn
    redis_url: RedisDsn
    jwt_secret: SecretStr = Field(min_length=32)

    @model_validator(mode="after")
    def reject_public_secret_in_production(self) -> Self:
        if self.environment == "production" and self.jwt_secret.get_secret_value().startswith(
            DEV_SECRET_PREFIX
        ):
            raise ValueError("DOCGAUGE_JWT_SECRET still has the public development value")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from the environment
