"""Shared data types and the interfaces that adapters implement."""
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from .c2pa_check import C2paResult


@dataclass
class ImageRef:
    url: str
    path: Path
    sha256: str
    size: int
    width: int
    height: int
    mime: str


@dataclass
class DetectionResult:
    status: str = "not_run"  # ok, not_run
    score: float | None = None
    reason: str | None = None  # off, throttled, quota, bad_keys, too_large, error


@dataclass
class CheckResult:
    sha256: str
    c2pa: C2paResult
    pixel: DetectionResult | None  # None when C2PA already confirmed AI
    detector: str
    checked_at: float


@dataclass
class Settings:
    admin_role_id: int | None = None
    threshold: float = 0.80
    bot_on: bool = True
    c2pa_on: bool = True
    detector_on: bool = True
    channels: set[int] = field(default_factory=set)


@dataclass
class QuotaStatus:
    day_used: int
    day_limit: int
    month_used: int
    month_limit: int
    health: str  # "ok" or a short description of the problem


@dataclass
class HostUsage:
    used: int
    limit: int | None
    state: str  # ok, warn, stop


class PixelDetector(Protocol):
    name: str

    async def score(self, image: ImageRef) -> DetectionResult: ...
    async def quota(self) -> QuotaStatus: ...
    def reset(self) -> None: ...


class Storage(Protocol):
    async def get_settings(self) -> Settings: ...
    async def save_settings(self, s: Settings) -> None: ...
    async def get_cached(self, sha256: str, detector: str) -> CheckResult | None: ...
    async def put_cached(self, result: CheckResult) -> None: ...
    async def purge_expired(self) -> None: ...
    async def add_usage(self, metric: str, period: str, amount: int) -> int: ...
    async def get_usage(self, metric: str, period: str) -> int: ...
    async def get_state(self, key: str) -> str | None: ...
    async def set_state(self, key: str, value: str) -> None: ...
    async def close(self) -> None: ...


class HostMonitor(Protocol):
    async def usage(self) -> HostUsage: ...
