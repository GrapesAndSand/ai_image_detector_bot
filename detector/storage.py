"""SQLite storage adapter. This is the only module that contains SQL."""
import json
import sqlite3
import time
from dataclasses import asdict
from pathlib import Path

from .c2pa_check import C2paResult
from .interfaces import CheckResult, DetectionResult, Settings

CACHE_SECONDS = 30 * 24 * 3600

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (guild_id INTEGER PRIMARY KEY, admin_role_id INTEGER,
    threshold REAL, bot_on INTEGER, c2pa_on INTEGER, detector_on INTEGER);
CREATE TABLE IF NOT EXISTS monitored_channels (channel_id INTEGER PRIMARY KEY,
    guild_id INTEGER REFERENCES settings(guild_id));
CREATE TABLE IF NOT EXISTS results (sha256 TEXT, detector TEXT, c2pa_json TEXT, score REAL,
    pixel_status TEXT, checked_at REAL, PRIMARY KEY (sha256, detector));
CREATE TABLE IF NOT EXISTS usage (metric TEXT, period TEXT, amount INTEGER, PRIMARY KEY (metric, period));
CREATE TABLE IF NOT EXISTS host_state (key TEXT PRIMARY KEY, value TEXT);
"""


class SqliteStorage:
    def __init__(self, path: Path, guild_id: int, clock=time.time):
        self.guild_id, self.clock = guild_id, clock
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)

    async def get_settings(self) -> Settings:
        row = self.db.execute("SELECT admin_role_id, threshold, bot_on, c2pa_on, detector_on "
                              "FROM settings WHERE guild_id=?", (self.guild_id,)).fetchone()
        if row is None:
            return Settings()
        channels = self.db.execute("SELECT channel_id FROM monitored_channels WHERE guild_id=?", (self.guild_id,))
        return Settings(row[0], row[1], bool(row[2]), bool(row[3]), bool(row[4]), {c for c, in channels})

    async def save_settings(self, s: Settings) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO settings VALUES (?,?,?,?,?,?)",
                            (self.guild_id, s.admin_role_id, s.threshold, s.bot_on, s.c2pa_on, s.detector_on))
            self.db.execute("DELETE FROM monitored_channels WHERE guild_id=?", (self.guild_id,))
            self.db.executemany("INSERT INTO monitored_channels VALUES (?,?)",
                                [(c, self.guild_id) for c in s.channels])

    async def get_cached(self, sha256: str, detector: str) -> CheckResult | None:
        row = self.db.execute("SELECT c2pa_json, score, pixel_status, checked_at FROM results "
                              "WHERE sha256=? AND detector=? AND checked_at>?",
                              (sha256, detector, self.clock() - CACHE_SECONDS)).fetchone()
        if row is None:
            return None
        credentials, score, status, checked_at = row
        # "skipped" means C2PA confirmed AI, so no score was needed.
        pixel = None if status == "skipped" else DetectionResult(status, score, None if status == "ok" else "off")
        return CheckResult(sha256, C2paResult(**json.loads(credentials)), pixel, detector, checked_at)

    async def put_cached(self, result: CheckResult) -> None:
        pixel = result.pixel
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO results VALUES (?,?,?,?,?,?)",
                            (result.sha256, result.detector, json.dumps(asdict(result.c2pa)),
                             pixel.score if pixel else None, pixel.status if pixel else "skipped",
                             result.checked_at))

    async def purge_expired(self) -> None:
        with self.db:
            self.db.execute("DELETE FROM results WHERE checked_at<=?", (self.clock() - CACHE_SECONDS,))

    async def add_usage(self, metric: str, period: str, amount: int) -> int:
        with self.db:
            self.db.execute("INSERT INTO usage VALUES (?,?,?) ON CONFLICT (metric, period) "
                            "DO UPDATE SET amount=amount+excluded.amount", (metric, period, amount))
        return await self.get_usage(metric, period)

    async def get_usage(self, metric: str, period: str) -> int:
        row = self.db.execute("SELECT amount FROM usage WHERE metric=? AND period=?", (metric, period)).fetchone()
        return row[0] if row else 0

    async def get_state(self, key: str) -> str | None:
        row = self.db.execute("SELECT value FROM host_state WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    async def set_state(self, key: str, value: str) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO host_state VALUES (?,?)", (key, value))

    async def close(self) -> None:
        self.db.close()
