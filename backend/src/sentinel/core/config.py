"""Runtime settings (environment) and site description (YAML)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Everything that can be set from the environment. `.env.example` explains each one."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    host: str = "127.0.0.1"
    port: int = 8000
    reload: bool = False  # restart on code changes, for development
    trusted_proxies: str = ""  # who may set X-Forwarded-For, e.g. "*" behind our own web container

    # Storage. "mem://" and "surrealkv://path" run SurrealDB inside this process.
    surreal_url: str = "mem://"
    surreal_user: str = "root"
    surreal_pass: str = "root"
    surreal_ns: str = "sentinel"
    surreal_db: str = "sentinel"
    # Empty means an in-process bus: one process does both API and analysis.
    redis_url: str = ""
    media_dir: Path = Path("./var/media")
    config_dir: Path = BACKEND_DIR / "config"
    static_dir: Path | None = None

    # Any OpenAI-compatible server: Ollama, vLLM, llama.cpp, or a host of open models.
    llm_base_url: str = ""
    llm_api_key: str = "not-needed"
    llm_model: str = "qwen3.5:9b"
    vlm_model: str = "qwen3.5:9b"
    llm_timeout_s: float = 60
    llm_extra_body: dict = Field(default_factory=lambda: {"reasoning_effort": "none"})

    # Alert reviews can use a different, larger and slower model, because nobody waits for them.
    review_base_url: str = ""
    review_model: str = ""
    review_api_key: str = "not-needed"
    review_timeout_s: float = 1800

    perception: Literal["auto", "mirage", "vlm", "cascade", "motion"] = "auto"
    vlm_interval_s: float = 10
    change_threshold: float = 0.12
    embedder: Literal["hash", "fastembed"] = "hash"

    # Set to require X-API-Key on upload, live ingest and delete.
    api_key: str = ""
    cors_origins: list[str] = ["http://localhost:5173"]
    max_upload_mb: int = 200
    max_video_s: int = 600
    model_calls_per_minute: int = 20
    log_level: str = "INFO"
    # Every service writes to this folder. Empty in the environment keeps the default.
    log_dir: Path = Path("./var/logs")
    # Ollama's own log, when it runs outside Docker. Found by itself on Windows and macOS.
    ollama_log: Path | None = None


    def secrets(self) -> tuple[str, ...]:
        """Values that must never reach a log."""
        return self.surreal_pass, self.llm_api_key, self.review_api_key, self.api_key, os.environ.get("LANGSMITH_API_KEY", ""), os.environ.get("HF_TOKEN", "")

    def extra_logs(self) -> dict[str, Path]:
        """Logs kept outside the shared folder."""
        usual = Path(os.environ["LOCALAPPDATA"]) / "Ollama" / "server.log" if os.environ.get("LOCALAPPDATA") else Path.home() / ".ollama/logs/server.log"
        return {"ollama": self.ollama_log or usual}

    def for_reviews(self) -> Settings:
        """The same settings, pointed at the review model when one is set."""
        if not self.review_base_url:
            return self
        return self.model_copy(update={
            "llm_base_url": self.review_base_url, "llm_model": self.review_model or self.llm_model,
            "llm_api_key": self.review_api_key, "llm_timeout_s": self.review_timeout_s, "llm_extra_body": {}})


class Zone(BaseModel):
    """A named area of the property. Its kind decides which rules apply there."""

    id: str
    name: str
    kind: Literal["public", "gate", "interior", "restricted", "perimeter"]
    polygon: list[tuple[float, float]]
    aliases: list[str] = []


class Camera(BaseModel):
    """The lens, which is assumed to be the same for every flight."""

    hfov_deg: float = 84
    aspect: float = 16 / 9


class Site(BaseModel):
    """The property: where it is, how big it is and what its areas are called."""

    name: str
    timezone: str
    origin: tuple[float, float]  # latitude, longitude of local (0, 0)
    size_m: tuple[float, float]
    camera: Camera = Camera()
    zones: list[Zone]

    @property
    def tz(self) -> ZoneInfo:
        """The property's time zone. Rules and answers use this, never the server's."""
        return ZoneInfo(self.timezone)

    def zone(self, zone_id: str | None) -> Zone | None:
        """Look up a zone by id."""
        return next((z for z in self.zones if z.id == zone_id), None)

    def zone_name(self, zone_id: str | None) -> str:
        """A zone's name for use in a sentence."""
        z = self.zone(zone_id)
        return z.name if z else "an unmapped area"


@lru_cache
def get_settings() -> Settings:
    """The process-wide settings, read once."""
    return Settings()


def load_site(settings: Settings) -> Site:
    """Read and validate `site.yaml`."""
    return Site.model_validate(yaml.safe_load((settings.config_dir / "site.yaml").read_text("utf-8")))
