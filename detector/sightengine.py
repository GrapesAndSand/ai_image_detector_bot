"""Sightengine `genai` adapter: request queue, quota, retries and error codes."""
import asyncio
import logging
import time

import aiohttp

from . import clock
from .host import STOP_AT, NoLimit
from .interfaces import DetectionResult, HostMonitor, ImageRef, QuotaStatus, Storage

log = logging.getLogger(__name__)

API_URL = "https://api.sightengine.com/1.0/check.json"
MAX_BYTES = 12_000_000
MAX_PIXELS = 64_000_000
THROTTLE_DELAYS = (4, 8, 16)
OPERATIONS = 5  # cost of one genai image
USED, BLOCKED = "sightengine_ops", "sightengine_blocked"


class Sightengine:
    name = "sightengine"

    def __init__(self, session: aiohttp.ClientSession, user: str, secret: str, storage: Storage,
                 host: HostMonitor | None = None, daily_limit: int = 500, monthly_limit: int = 2000,
                 api_url: str = API_URL, interval: float = 1.0, now=time.time):
        self.session, self.api_url, self.interval, self.now = session, api_url, interval, now
        self.storage, self.host = storage, host or NoLimit()
        self.daily_limit, self.monthly_limit = daily_limit, monthly_limit
        self.auth = {"models": "genai", "api_user": user, "api_secret": secret}
        self.has_keys = bool(user and secret)
        self.rejected = False
        self.lock = asyncio.Lock()
        self.last = 0.0

    def reset(self) -> None:
        """Try rejected keys again after the service is re-enabled."""
        self.rejected = False

    async def quota(self) -> QuotaStatus:
        day, month = clock.day(self.now()), clock.month(self.now())
        used_day = await self.storage.get_usage(USED, day)
        used_month = await self.storage.get_usage(USED, month)
        health = "ok"
        if not self.has_keys:
            health = "no API keys set"
        elif self.rejected:
            health = "API keys rejected"
        elif used_month + OPERATIONS > self.monthly_limit or await self.storage.get_usage(BLOCKED, month):
            health = "monthly limit reached"
        elif used_day + OPERATIONS > self.daily_limit or await self.storage.get_usage(BLOCKED, day):
            health = "daily limit reached"
        return QuotaStatus(used_day, self.daily_limit, used_month, self.monthly_limit, health)

    async def _count(self, day: str, month: str, amount: int) -> None:
        await self.storage.add_usage(USED, day, amount)
        await self.storage.add_usage(USED, month, amount)

    async def _request(self, url: str | None, data: bytes | None) -> tuple[dict | None, str | None]:
        """Send one queued request. Returns the response body, or the reason it was not sent."""
        async with self.lock:
            health = (await self.quota()).health
            if health != "ok":
                return None, "bad_keys" if "keys" in health else "quota"
            await asyncio.sleep(max(0.0, self.last + self.interval - time.monotonic()))
            self.last = time.monotonic()
            day, month = clock.day(self.now()), clock.month(self.now())
            # Operations are reserved before sending so parallel checks can't overshoot.
            await self._count(day, month, OPERATIONS)

        timeout = aiohttp.ClientTimeout(total=20)
        if url:
            request = self.session.get(self.api_url, params={**self.auth, "url": url}, timeout=timeout)
        else:
            form = aiohttp.FormData(self.auth)
            form.add_field("media", data, filename="image")
            request = self.session.post(self.api_url, data=form, timeout=timeout)
        async with request as response:
            body = await response.json(content_type=None)
        if body.get("status") == "failure":
            await self._count(day, month, -OPERATIONS)  # failed requests aren't billed
        return body, None

    async def _upload_allowed(self, size: int) -> bool:
        usage = await self.host.usage()
        return usage.limit is None or usage.used + size < usage.limit * STOP_AT

    async def score(self, image: ImageRef) -> DetectionResult:
        def not_run(reason: str) -> DetectionResult:
            return DetectionResult(reason=reason)

        if image.size > MAX_BYTES or image.width * image.height > MAX_PIXELS:
            return not_run("too_large")

        data, throttled, errors = None, 0, 0
        while True:
            try:
                body, reason = await self._request(None if data else image.url, data)
                if reason:
                    return not_run(reason)
                if body.get("status") == "success":
                    return DetectionResult("ok", float(body["type"]["ai_generated"]))
                code = body.get("error", {}).get("code")
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError, TypeError, AttributeError) as e:
                # Only the type is logged, as the message can contain the API secret.
                log.warning("Sightengine request failed: %s", type(e).__name__)
                code = None

            if code in (1, 2):
                self.rejected = True
                return not_run("bad_keys")
            if code in (30, 32):
                # The provider's limit overrides the local count, since the allowance is shared.
                period = clock.month(self.now()) if code == 30 else clock.day(self.now())
                await self.storage.add_usage(BLOCKED, period, 1)
                return not_run("quota")
            if code == 33:
                if throttled == len(THROTTLE_DELAYS):
                    return not_run("throttled")
                await asyncio.sleep(THROTTLE_DELAYS[throttled])
                throttled += 1
            elif code in (14, 413):
                return not_run("too_large")
            # force uploading the file (uses more data) if the url failed
            elif data is None and code in (6, 12, 1201):
                if not await self._upload_allowed(image.size):
                    log.warning("Not uploading the file: outbound data limit is too close")
                    return not_run("error")
                data = image.path.read_bytes()
            else:
                errors += 1
                if errors > 1 or code not in (None, 950):
                    log.warning("Sightengine error code %s", code)
                    return not_run("error")
