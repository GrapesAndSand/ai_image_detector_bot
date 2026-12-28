"""Download and validate an image, then run or reuse the checks."""
import asyncio
import hashlib
import io
import logging
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Awaitable, Callable

import aiohttp
import discord
from PIL import Image

from . import c2pa_check
from .interfaces import CheckResult, DetectionResult, ImageRef, PixelDetector, Settings, Storage

log = logging.getLogger(__name__)

MIME_TYPES = {"PNG": "image/png", "JPEG": "image/jpeg", "MPO": "image/jpeg", "WEBP": "image/webp"}
MAX_DOWNLOAD = 50_000_000


class UnsupportedImage(Exception):
    pass


def inspect(data: bytes) -> tuple[str, int, int]:
    """Return the MIME type, width and height, based on the file's contents."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            return MIME_TYPES[image.format], image.width, image.height
    except (OSError, KeyError, Image.DecompressionBombError) as e:
        raise UnsupportedImage(str(e)) from e


class Pipeline:
    def __init__(self, storage: Storage, detector: PixelDetector, context, tmp_dir: Path, now=time.time):
        self.storage, self.detector, self.context = storage, detector, context
        self.tmp_dir, self.now = tmp_dir, now
        tmp_dir.mkdir(parents=True, exist_ok=True)
        for leftover in tmp_dir.iterdir():
            leftover.unlink()

    async def check(self, url: str, size: int, download: Callable[[], Awaitable[bytes]],
                    settings: Settings) -> CheckResult:
        if size > MAX_DOWNLOAD:
            raise UnsupportedImage("file is too large to download")
        for attempt in (1, 2):
            try:
                data = await download()
                break
            except (discord.HTTPException, aiohttp.ClientError, TimeoutError, OSError):
                if attempt == 2:
                    raise

        mime, width, height = inspect(data)
        with tempfile.NamedTemporaryFile(dir=self.tmp_dir, delete=False) as file:
            path = Path(file.name)
        try:
            path.write_bytes(data)
            image = ImageRef(url, path, hashlib.sha256(data).hexdigest(), len(data), width, height, mime)
            return await self._run(image, data, settings)
        finally:
            path.unlink(missing_ok=True)

    async def _run(self, image: ImageRef, data: bytes, settings: Settings) -> CheckResult:
        cached = await self.storage.get_cached(image.sha256, self.detector.name)
        if cached and (result := self._usable(cached, settings)):
            return result

        credentials = c2pa_check.C2paResult("off")
        if settings.c2pa_on:
            credentials = await asyncio.to_thread(c2pa_check.check, data, image.mime, self.context)
        # A score already paid for is reused, even if other services have changed since.
        paid = cached.pixel if cached and cached.pixel and cached.pixel.status == "ok" else None
        checked_at = cached.checked_at if paid else self.now()
        if credentials.ai:
            pixel = None
        elif settings.detector_on and paid:
            pixel = paid
        elif settings.detector_on:
            pixel = await self.detector.score(image)
            if pixel.reason:
                log.warning("Pixel analysis not run: %s", pixel.reason)
        else:
            pixel = DetectionResult(reason="off")

        result = CheckResult(image.sha256, credentials, pixel, self.detector.name, checked_at)
        # Failed checks aren't cached, so they run again next time.
        if pixel is None or pixel.status == "ok" or pixel.reason == "off":
            keep = paid if pixel and pixel.reason == "off" and paid else pixel
            await self.storage.put_cached(replace(result, pixel=keep))
        return result

    def _usable(self, cached: CheckResult, settings: Settings) -> CheckResult | None:
        """Return the cached result limited to the services now on, or None if it's incomplete."""
        if settings.c2pa_on and cached.c2pa.status == "off":
            return None
        credentials = cached.c2pa if settings.c2pa_on else c2pa_check.C2paResult("off")
        if credentials.ai:
            pixel = None
        elif not settings.detector_on:
            pixel = DetectionResult(reason="off")
        elif cached.pixel and cached.pixel.status == "ok":
            pixel = cached.pixel
        else:
            return None
        return CheckResult(cached.sha256, credentials, pixel, cached.detector, cached.checked_at)
