"""Settings: config.yaml says what to cover and for whom; secrets come from the environment."""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field, PrivateAttr

ROOT = Path(__file__).resolve().parent.parent


class Location(BaseModel):
    name: str
    region: str = ""
    lat: float
    lon: float
    nws_office: str
    radar_site: str
    radar_region: str = "NORTHEAST"
    obs_station: str
    tide_station: str | None = None
    marine_point: list[float] | None = None
    goes_sector: str = "ne"
    # How the page names things: "Logan", "Boston/Norton", "Boston Harbor".
    station_name: str = "the airport"
    office_name: str = ""
    tide_name: str = "the harbor"
    # Close-up front maps: the part around this place of OPC's Atlantic analysis and 24/48/72-hour
    # forecasts (one frame for all four), as fractions of the image: [left, top, right, bottom].
    forecast_crop: list[float] | None = None
    analysis_crop: list[float] | None = None  # no longer used; old overlays may still set it
    normals: dict[int, list[float]] = Field(default_factory=dict)


class City(BaseModel):
    name: str
    lat: float
    lon: float


class Learning(BaseModel):
    level: str = "Curious adult with undergraduate math."
    minutes: int = 15
    fields: list[str] = Field(default_factory=list)
    avoid_repeat_days: int = 180


class Tech(BaseModel):
    owned: list[str] = Field(default_factory=list)
    considering: list[str] = Field(default_factory=list)
    notes: str = ""


class Reader(BaseModel):
    name: str = ""
    location: Location
    world_cities: list[City] = Field(default_factory=list)
    interests: dict[str, list[str]] = Field(default_factory=dict)
    learning: Learning = Field(default_factory=Learning)
    tech: Tech = Field(default_factory=Tech)


class Feed(BaseModel):
    name: str
    url: str
    section: str
    weight: float = 1.0
    kind: Literal["rss", "page"] = "rss"
    link_pattern: str | None = None
    exclude: list[str] = Field(default_factory=list)
    enabled: bool = True


class DeskSettings(BaseModel):
    enabled: bool = True
    research: bool = True
    max_searches: int = 5
    max_fetches: int = 5
    candidates: int = 30
    effort: str | None = None
    model: str | None = None
    max_tokens: int = 32000


class LLMSettings(BaseModel):
    provider: Literal["anthropic", "fixtures", "none", "custom"] = "anthropic"
    preset: str = "standard"
    model: str = "claude-sonnet-5-5"
    effort: str = "high"
    fallbacks: bool = True
    web_search_tool: str = "web_search_20260318"
    web_fetch_tool: str = "web_fetch_20260318"
    max_continuations: int = 3
    budget_usd: float = 1.0
    fixtures_dir: str = "fixtures"


class SearchSettings(BaseModel):
    provider: Literal["none", "tavily", "brave"] = "none"
    queries: dict[str, list[str]] = Field(default_factory=dict)


class NotifySettings(BaseModel):
    provider: Literal["none", "ntfy"] = "ntfy"
    server: str = "https://ntfy.sh"
    topic_env: str = "NTFY_TOPIC"
    token_env: str = "NTFY_TOKEN"
    feedback_topic_env: str = "NTFY_FEEDBACK_TOPIC"


class EditionSettings(BaseModel):
    title: str = "The Daily Fold"
    motto: str = "All the news that fits the fold"
    timezone: str = "America/New_York"
    publish_hour: int = 6
    next_day_after_hour: int = 18
    first_issue: date = date(2026, 10, 22)
    base_url: str = ""
    contact: str = ""
    keep_editions: int = 365


class PathSettings(BaseModel):
    data: str = "data"
    site: str = "site"
    dist: str = "dist"


class Settings(BaseModel):
    edition: EditionSettings = Field(default_factory=EditionSettings)
    reader: Reader
    desks: dict[str, DeskSettings] = Field(default_factory=dict)
    feeds: list[Feed] = Field(default_factory=list)
    llm: LLMSettings = Field(default_factory=LLMSettings)
    search: SearchSettings = Field(default_factory=SearchSettings)
    notify: NotifySettings = Field(default_factory=NotifySettings)
    paths: PathSettings = Field(default_factory=PathSettings)
    # One-off requests from the editor, by desk (e.g. weather_local: "add a history of ..."),
    # usually set by an overlay for a single issue.
    requests: dict[str, str] = Field(default_factory=dict)

    _root: Path = PrivateAttr(default=ROOT)

    @property
    def root(self) -> Path:
        return self._root

    def desk(self, key: str) -> DeskSettings:
        return self.desks.get(key) or DeskSettings()

    def _dir(self, rel: str) -> Path:
        p = Path(rel)
        return p if p.is_absolute() else self._root / p

    @property
    def data_dir(self) -> Path:
        return self._dir(self.paths.data)

    @property
    def site_dir(self) -> Path:
        return self._dir(self.paths.site)

    @property
    def dist_dir(self) -> Path:
        return self._dir(self.paths.dist)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "dailyfold.db"

    @property
    def editions_dir(self) -> Path:
        return self.data_dir / "editions"

    def raw_dir(self, day: date) -> Path:
        return self.data_dir / "raw" / day.isoformat()

    @property
    def fixtures_dir(self) -> Path:
        return self._dir(self.llm.fixtures_dir)

    def secret(self, name: str) -> str | None:
        value = os.environ.get(name, "").strip()
        return value or None

    def user_agent(self) -> str:
        contact = self.secret("NWS_CONTACT") or self.edition.contact or "set NWS_CONTACT"
        return f"DailyFold/0.1 ({contact})"


def load_settings(path: str | Path | None = None, preset: str | None = None,
                  overlay: str | None = None) -> Settings:
    """Read config.yaml over its cost preset (see costs.py); `preset` overrides the file's choice.
    `overlay` names a file in overlays/ whose settings go over config.yaml for one run, such as a
    different town or a special request; `reader.location` in an overlay replaces the whole place."""
    from .costs import apply_preset

    load_dotenv(ROOT / ".env", override=False)
    cfg_path = Path(path or os.environ.get("DAILYFOLD_CONFIG") or ROOT / "config.yaml")
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    overlay = overlay or os.environ.get("DAILYFOLD_OVERLAY")
    if overlay:
        over_path = cfg_path.resolve().parent / "overlays" / f"{Path(overlay).stem}.yaml"
        if not over_path.is_file():
            raise SystemExit(f"No overlay {over_path.name} in overlays/")
        raw = _overlay(raw, yaml.safe_load(over_path.read_text(encoding="utf-8")) or {})
    settings = Settings.model_validate(apply_preset(raw, preset or os.environ.get("DAILYFOLD_PRESET")))
    settings._root = cfg_path.resolve().parent
    return settings


def _overlay(base: dict, over: dict, path: tuple[str, ...] = ()) -> dict:
    out = dict(base)
    for key, value in over.items():
        here = (*path, key)
        if isinstance(value, dict) and isinstance(out.get(key), dict) and here != ("reader", "location"):
            out[key] = _overlay(out[key], value, here)
        else:
            out[key] = value
    return out
