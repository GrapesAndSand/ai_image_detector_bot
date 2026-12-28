"""Load and validate host settings from the environment, and choose adapters."""
import os
from dataclasses import dataclass
from pathlib import Path

from .host import LinuxNet, NoLimit
from .sightengine import Sightengine
from .storage import SqliteStorage

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Config:
    token: str
    guild_id: int
    api_user: str
    api_secret: str
    data_dir: Path
    trust_dir: Path
    storage: str
    detector: str
    host_monitor: str
    outbound_limit: int
    net_interface: str
    daily_limit: int
    monthly_limit: int


def load(env=os.environ) -> Config:
    def get(key: str, default: str = "") -> str:
        return env.get(key, "").strip() or default

    def choice(key: str, default: str, options: tuple[str, ...]) -> str:
        value = get(key, default)
        if value not in options:
            raise SystemExit(f"{key} must be one of: {', '.join(options)}")
        return value

    def number(key: str, default: str = "") -> int:
        value = get(key, default)
        if not value.isdigit() or int(value) <= 0:
            raise SystemExit(f"{key} must be a positive whole number (see README.md)")
        return int(value)

    def folder(key: str, default: str) -> Path:
        path = Path(get(key, default))
        return path if path.is_absolute() else ROOT / path

    if not get("DISCORD_TOKEN"):
        raise SystemExit("Set DISCORD_TOKEN in .env (see README.md)")
    return Config(
        token=get("DISCORD_TOKEN"),
        guild_id=number("GUILD_ID"),
        api_user=get("SIGHTENGINE_API_USER"),
        api_secret=get("SIGHTENGINE_API_SECRET"),
        data_dir=folder("DATA_DIR", "data"),
        trust_dir=folder("TRUST_DIR", "trust"),
        storage=choice("STORAGE", "sqlite", ("sqlite",)),
        detector=choice("DETECTOR", "sightengine", ("sightengine",)),
        host_monitor=choice("HOST_MONITOR", "none", ("none", "linux_net")),
        outbound_limit=number("OUTBOUND_LIMIT_BYTES", "1000000000"),
        net_interface=get("NET_INTERFACE", "eth0"),
        daily_limit=number("SIGHTENGINE_DAILY_LIMIT", "500"),
        monthly_limit=number("SIGHTENGINE_MONTHLY_LIMIT", "2000"),
    )


def make_storage(config: Config) -> SqliteStorage:
    config.data_dir.mkdir(parents=True, exist_ok=True)
    return SqliteStorage(config.data_dir / "bot.db", config.guild_id)


def make_host(config: Config, storage):
    if config.host_monitor == "none":
        return NoLimit()
    try:
        return LinuxNet(storage, config.net_interface, config.outbound_limit)
    except ValueError as e:
        raise SystemExit(str(e)) from e


def make_detector(config: Config, session, storage, host) -> Sightengine:
    return Sightengine(session, config.api_user, config.api_secret, storage, host,
                       config.daily_limit, config.monthly_limit)
