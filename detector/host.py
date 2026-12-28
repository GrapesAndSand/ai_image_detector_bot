"""Outbound data tracking and limits."""
import asyncio
import logging
import time
from pathlib import Path

from . import clock
from .interfaces import HostUsage, Storage

log = logging.getLogger(__name__)

WARN_AT = 0.80
STOP_AT = 0.95


class NoLimit:
    async def usage(self) -> HostUsage:
        return HostUsage(0, None, "ok")


class LinuxNet:
    def __init__(self, storage: Storage, interface: str, limit: int, now=time.time,
                 net_root: Path = Path("/sys/class/net"),
                 boot_id: Path = Path("/proc/sys/kernel/random/boot_id")):
        self.storage, self.limit, self.now, self.boot_id = storage, limit, now, boot_id
        self.counter = net_root / interface / "statistics" / "tx_bytes"
        self.lock = asyncio.Lock()
        self.stopped = False
        if not self.counter.exists():
            raise ValueError(f"NET_INTERFACE {interface!r} has no byte counter at {self.counter}")

    async def usage(self) -> HostUsage:
        async with self.lock:
            current, boot = int(self.counter.read_text()), self.boot_id.read_text().strip()
            last = await self.storage.get_state("counter")
            # A reboot resets the counter, so all of it is new traffic.
            same_boot = boot == await self.storage.get_state("boot_id")
            increase = current - int(last) if same_boot and last and current >= int(last) else current
            used = await self.storage.add_usage("outbound_bytes", clock.month(self.now()), increase)
            await self.storage.set_state("counter", str(current))
            await self.storage.set_state("boot_id", boot)

        state = "stop" if used >= self.limit * STOP_AT else "warn" if used >= self.limit * WARN_AT else "ok"
        if state == "stop" and not self.stopped:
            log.warning("Outbound data is at %s of %s bytes; checks are stopped until next month", used, self.limit)
        self.stopped = state == "stop"
        return HostUsage(used, self.limit, state)
