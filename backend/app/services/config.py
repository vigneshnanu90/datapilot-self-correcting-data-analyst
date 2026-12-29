"""Settings from the environment. Paid model use stays off unless every condition is met."""
import os
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import URL, make_url

ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class LiveModel:
    key: str
    name: str
    price_input: Decimal
    price_output: Decimal

    def __repr__(self):
        return f"LiveModel({self.name})"


@dataclass(frozen=True)
class Settings:
    database_url: URL
    data_dir: Path
    allowed_hosts: tuple[str, ...]
    allowed_origins: tuple[str, ...]
    live: LiveModel | None = None

    def __repr__(self):
        return "Settings(...)"


def split(value):
    return tuple(v.strip() for v in value.split(",") if v.strip())


def price(value, name):
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise ValueError(f"{name} needs a number") from None
    if not number.is_finite() or number <= 0:
        raise ValueError(f"{name} needs a positive number")
    return number


def live_model():
    mode = os.getenv("MODEL_MODE") or "disabled"
    if mode == "disabled":
        return None
    if mode != "live":
        raise ValueError("MODEL_MODE is disabled or live")
    if os.getenv("ALLOW_PAID_CALLS") != "yes":
        raise ValueError("Live mode needs ALLOW_PAID_CALLS=yes")
    key, name = os.getenv("OPENAI_API_KEY") or "", os.getenv("OPENAI_MODEL") or ""
    if not key or not name:
        raise ValueError("Live mode needs OPENAI_API_KEY and OPENAI_MODEL")
    return LiveModel(key, name, price(os.getenv("PRICE_INPUT_PER_MILLION") or "", "PRICE_INPUT_PER_MILLION"),
                     price(os.getenv("PRICE_OUTPUT_PER_MILLION") or "", "PRICE_OUTPUT_PER_MILLION"))


def database_url():
    """DATABASE_URL, or the local container from infra/compose.yaml."""
    load_dotenv(ROOT / ".env")
    if url := os.getenv("DATABASE_URL"):
        return make_url(url)
    local = os.getenv("POSTGRES_PASSWORD")
    if not local:
        raise ValueError("Set POSTGRES_PASSWORD or DATABASE_URL. See docs/configuration.md")
    return URL.create("postgresql+psycopg", "datapilot", local, "127.0.0.1", int(os.getenv("POSTGRES_PORT") or 55440), "datapilot")


def load():
    url = database_url()
    folder = os.getenv("DATA_DIR")
    return Settings(database_url=url, data_dir=Path(folder) if folder else Path.home() / ".datapilot" / "data",
                    allowed_hosts=split(os.getenv("ALLOWED_HOSTS") or "localhost,127.0.0.1"),
                    allowed_origins=split(os.getenv("ALLOWED_ORIGINS") or ""), live=live_model())
