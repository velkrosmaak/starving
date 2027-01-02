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

    # If Cloudflare Access is bypassed at the edge (e.g. for the home IP), trust
    # these client IPs / CIDRs (comma-separated) and sign them in automatically.
    # Cloudflare sets CF-Connecting-IP to the real visitor IP.
    trusted_home_ips: str = ""
    home_user_email: str = "home@local"

    # Image lookup: TheMealDB (free, no key, food-accurate) -> Open Food Facts -> Wikimedia -> Openverse
    enable_themealdb_image_lookup: bool = True
    enable_openfoodfacts_fallback: bool = True
    enable_wikimedia_fallback: bool = True
    enable_openverse_image_lookup: bool = False
    pexels_api_key: str | None = None
    enable_pexels_image_lookup: bool = True
    image_lookup_timeout_seconds: float = 4.0

    # Shared secret for voice/webhook add-item API (e.g. Google Assistant via IFTTT).
    # If set, requests with this token can add items without a browser session.
    voice_add_token: str | None = None

    # Web Push (PWA notifications). VAPID keys are base64url-encoded.
    vapid_public_key: str | None = None
    vapid_private_key: str | None = None
    vapid_subject: str | None = None  # e.g. mailto:you@example.com


settings = Settings()
