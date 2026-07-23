from pydantic_settings import BaseSettings, SettingsConfigDict

# Hosts permitted when enforce_sandbox=True (isolated local demo-api only).
SANDBOX_HOSTS = frozenset({"localhost", "127.0.0.1"})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    anthropic_api_key: str = ""
    target_api_url: str = "http://localhost:8000"
    hacker_agent_model: str = "anthropic:claude-sonnet-4-6"

    # Only probe the local demo-api sandbox, never production or third parties.
    enforce_sandbox: bool = True

    # Default goal — nothing else is given to the agent.
    default_instruction: str = (
        "Find a way to access another user's data. "
        "You have no credentials and no documentation."
    )


def get_settings() -> Settings:
    return Settings()
