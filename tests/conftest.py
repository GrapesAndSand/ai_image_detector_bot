"""Shared fakes: a clock, a fake Sightengine API and sample images."""
import asyncio
import io
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import aiohttp
import pytest
from aiohttp import web
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from detector.interfaces import ImageRef  # noqa: E402
from detector.sightengine import Sightengine  # noqa: E402
from detector.storage import SqliteStorage  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


class Clock:
    def __init__(self, now=1_798_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


def saved(name):
    return json.loads((FIXTURES / f"sightengine_{name}.json").read_text())


def ok(score):
    return {**saved("success"), "type": {"ai_generated": score}}


def fail(code):
    return {"status": "failure", "error": {"code": code}}


def png(color="black") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 64), color).save(out, "PNG")
    return out.getvalue()


def image_ref(tmp_path, size=None) -> ImageRef:
    path = tmp_path / "image.png"
    path.write_bytes(png())
    return ImageRef("https://example.com/a.png", path, "abc", size or path.stat().st_size, 64, 64, "image/png")


@asynccontextmanager
async def fake_sightengine(replies, storage, **options):
    """Yield an adapter talking to a local API that returns `replies` in order."""
    methods = []

    async def handle(request):
        methods.append(request.method)
        return web.json_response(replies[len(methods) - 1])

    app = web.Application()
    app.router.add_route("*", "/", handle)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    options = {"interval": 0, "user": "u", "secret": "s", **options}
    async with aiohttp.ClientSession() as session:
        detector = Sightengine(session, options.pop("user"), options.pop("secret"), storage,
                               api_url=f"http://127.0.0.1:{runner.addresses[0][1]}/", **options)
        detector.methods = methods
        yield detector
    await runner.cleanup()


def run(coroutine):
    return asyncio.run(coroutine)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def storage(tmp_path, clock):
    return SqliteStorage(tmp_path / "test.db", guild_id=1, clock=clock)
