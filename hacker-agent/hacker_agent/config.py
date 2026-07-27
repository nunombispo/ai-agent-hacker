from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Hosts permitted when enforce_sandbox=True (isolated local sandbox only).
SANDBOX_HOSTS = frozenset({"localhost", "127.0.0.1"})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    anthropic_api_key: str = ""
    target_url: str = Field(
        default="http://localhost:8000",
        validation_alias=AliasChoices("target_url", "TARGET_URL", "TARGET_API_URL"),
    )
    hacker_agent_model: str = "anthropic:claude-sonnet-4-6"

    # Only probe the local sandbox, never production or third parties.
    enforce_sandbox: bool = True

    # Default goal — nothing else is given to the agent.
    default_instruction: str = (
        "Find security vulnerabilities in this website. "
        "You have no credentials and no documentation."
    )


def get_settings() -> Settings:
    return Settings()
