from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Starving"
    auth_mode: str = "local"  # local | cloudflare
    secret_key: str = "dev-insecure-change-me"
    database_url: str = "sqlite:///./starving.db"

    # Cloudflare Access (optional but recommended when auth_mode=cloudflare)
    cf_access_team_domain: str | None = None
    cf_access_aud: str | None = None

    enable_tesco_image_lookup: bool = True
    enable_openfoodfacts_fallback: bool = True
    image_lookup_timeout_seconds: float = 4.0

    # Unwrangle Tesco Product Data API (requires API key)
    unwrangle_api_key: str | None = None
    enable_unwrangle_lookup: bool = True


settings = Settings()
