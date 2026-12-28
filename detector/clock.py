"""UTC period names used for usage counts."""
from datetime import datetime, timezone


def day(now: float) -> str:
    return datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")


def month(now: float) -> str:
    return day(now)[:7]
