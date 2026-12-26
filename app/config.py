"""Application settings loaded from environment variables or .env file."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Freelance Contractor Fetcher API"
    app_version: str = "1.0.0"

    database_path: str = "data/freelance_roles.db"

    batch_size: int = 50
    request_timeout_seconds: float = 20.0

    # 3 times a day every day by default (UTC)
    schedule_times: str = "08:00,14:00,20:00"
    schedule_timezone: str = "UTC"
    scheduler_enabled: bool = True
    fetch_on_startup: bool = False

    user_agent: str = "FreelanceContractorFetcherAPI/1.0 (+public-feed-aggregator)"

    enabled_sources: str = (
        "remoteok,remotive,arbeitnow,jobicy,weworkremotely,"
        "hackernews,themuse,linkedin_public,fiverr_public,upwork_public"
    )

    def parsed_schedule_times(self) -> list[tuple[int, int]]:
        """Parse comma-separated HH:MM strings into (hour, minute) tuples."""
        times: list[tuple[int, int]] = []
        for raw in self.schedule_times.split(","):
            raw = raw.strip()
            if not raw:
                continue
            parts = raw.split(":")
            if len(parts) != 2:
                continue
            hour, minute = int(parts[0]), int(parts[1])
            if 0 <= hour <= 23 and 0 <= minute <= 59:
                times.append((hour, minute))
        return times

    def parsed_enabled_sources(self) -> set[str]:
        return {s.strip().lower() for s in self.enabled_sources.split(",") if s.strip()}


settings = Settings()
