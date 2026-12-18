from pathlib import Path

from pydantic import Field, FilePath, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_ignore_empty=True, extra="ignore")

    espn_s2: SecretStr | None = None
    espn_swid: SecretStr | None = None
    draftkings_cookie: SecretStr | None = None
    draftkings_username: str | None = None
    draftkings_user_key: SecretStr | None = None  # the key in DK's entered-megacontest URLs
    draftkings_draft_group_ids: list[int] = []
    draftkings_round_draft_groups: dict[int, int] = {}  # playoff draft group ID -> round number
    draftkings_max_concurrent_requests: int = Field(default=4, gt=0)
    draftkings_replay_db: FilePath | None = None
    underdog_token: SecretStr | None = None
    google_sheet_publish_id: SecretStr | None = None
    google_sheet_teams_gid: str | None = None
    google_sheet_adp_gid: str | None = None
    google_service_account_file: FilePath | None = None
    google_sheet_playoff_id: SecretStr | None = None
    google_sheet_season_id: SecretStr | None = None  # the season sheet, for marking who advanced
    draft_db: Path | None = None  # SQLite file for loaded drafts; created if missing
    web_dist: Path | None = None  # built web app (web/dist) to serve at /; see serve-app
    best_ball_db: Path | None = None  # SQLite league data the leaderboards read; the sync writes it
    draftkings_watched_usernames: list[str] = []  # opponents worth flagging on a league's card
