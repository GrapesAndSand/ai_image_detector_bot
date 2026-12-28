"""Validate an image, run the checks and return the results."""
import asyncio
import io
import logging
from dataclasses import dataclass

import c2pa
from PIL import Image

from . import c2pa_check
from .sightengine import DetectionResult, Sightengine

log = logging.getLogger(__name__)

MIME_TYPES = {"PNG": "image/png", "JPEG": "image/jpeg", "MPO": "image/jpeg", "WEBP": "image/webp"}


class UnsupportedImage(Exception):
    pass


@dataclass
class CheckResult:
    c2pa: c2pa_check.C2paResult
    pixel: DetectionResult | None  # None when C2PA already confirmed AI


def inspect(data: bytes) -> tuple[str, int]:
    """Return the MIME type and pixel count, based on the file's contents."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            return MIME_TYPES[image.format], image.width * image.height
    except (OSError, KeyError, Image.DecompressionBombError) as e:
        raise UnsupportedImage(str(e)) from e


async def check_image(url: str, data: bytes, context: c2pa.Context, detector: Sightengine) -> CheckResult:
    mime, pixels = inspect(data)
    credentials = await asyncio.to_thread(c2pa_check.check, data, mime, context)
    if credentials.ai:
        return CheckResult(credentials, None)
    pixel = await detector.score(url, data, pixels)
    if pixel.reason:
        log.warning("Pixel analysis not run: %s", pixel.reason)
    return CheckResult(credentials, pixel)
