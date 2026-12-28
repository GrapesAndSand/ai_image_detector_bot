"""Sightengine `genai` adapter: request queue, retries and error codes."""
import asyncio
import logging
import time
from dataclasses import dataclass

import aiohttp

log = logging.getLogger(__name__)

API_URL = "https://api.sightengine.com/1.0/check.json"
MAX_BYTES = 12_000_000
MAX_PIXELS = 64_000_000
THROTTLE_DELAYS = (4, 8, 16)


@dataclass
class DetectionResult:
    score: float | None = None
    reason: str | None = None  # why it was not run


class Sightengine:
    def __init__(self, session: aiohttp.ClientSession, user: str, secret: str,
                 api_url: str = API_URL, interval: float = 1.0):
        self.session, self.api_url, self.interval = session, api_url, interval
        self.auth = {"models": "genai", "api_user": user, "api_secret": secret}
        self.lock = asyncio.Lock()
        self.last = 0.0
        self.bad_keys = not (user and secret)

    async def _request(self, url: str | None, data: bytes | None) -> dict:
        async with self.lock:
            await asyncio.sleep(max(0.0, self.last + self.interval - time.monotonic()))
            self.last = time.monotonic()
        timeout = aiohttp.ClientTimeout(total=20)
        if url:
            request = self.session.get(self.api_url, params={**self.auth, "url": url}, timeout=timeout)
        else:
            form = aiohttp.FormData(self.auth)
            form.add_field("media", data, filename="image")
            request = self.session.post(self.api_url, data=form, timeout=timeout)
        async with request as response:
            return await response.json(content_type=None)

    async def score(self, url: str, data: bytes, pixels: int) -> DetectionResult:
        if self.bad_keys:
            return DetectionResult(reason="bad_keys")
        if len(data) > MAX_BYTES or pixels > MAX_PIXELS:
            return DetectionResult(reason="too_large")

        use_url, throttled, errors = True, 0, 0
        while True:
            try:
                body = await self._request(url if use_url else None, data)
                if body.get("status") == "success":
                    return DetectionResult(score=float(body["type"]["ai_generated"]))
                code = body.get("error", {}).get("code")
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError, TypeError, AttributeError) as e:
                # Only the type is logged, as the message can contain the API secret.
                log.warning("Sightengine request failed: %s", type(e).__name__)
                code = None

            if code in (1, 2):
                self.bad_keys = True
                return DetectionResult(reason="bad_keys")
            if code in (30, 32):
                return DetectionResult(reason="quota")
            if code == 33:
                if throttled == len(THROTTLE_DELAYS):
                    return DetectionResult(reason="throttled")
                await asyncio.sleep(THROTTLE_DELAYS[throttled])
                throttled += 1
            elif code in (14, 413):
                return DetectionResult(reason="too_large")
            # force uploading the file (uses more data) if the url failed
            elif use_url and code in (6, 12, 1201):
                use_url = False
            else:
                errors += 1
                if errors > 1 or code not in (None, 950):
                    log.warning("Sightengine error code %s", code)
                    return DetectionResult(reason="error")
