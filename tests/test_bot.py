import asyncio
import io

import aiohttp
import c2pa
import pytest
from aiohttp import web
from PIL import Image

from detector import sightengine
from detector.c2pa_check import C2paResult, check, declares_ai, make_context
from detector.pipeline import CheckResult, UnsupportedImage, check_image, inspect
from detector.report import format_report, heading
from detector.sightengine import DetectionResult, Sightengine


def png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 64)).save(out, "PNG")
    return out.getvalue()


def run_api(replies, *, keys=("u", "s")):
    """Score one image against a fake API that returns `replies` in order."""
    async def main():
        methods = []

        async def handle(request):
            methods.append(request.method)
            return web.json_response(replies[len(methods) - 1])

        app = web.Application()
        app.router.add_route("*", "/", handle)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        url = f"http://127.0.0.1:{runner.addresses[0][1]}/"
        async with aiohttp.ClientSession() as session:
            detector = Sightengine(session, *keys, api_url=url, interval=0)
            result = await detector.score("https://example.com/a.png", png(), 4096)
        await runner.cleanup()
        return result, methods

    return asyncio.run(main())


def ok(score):
    return {"status": "success", "type": {"ai_generated": score}}


def fail(code):
    return {"status": "failure", "error": {"code": code}}


def test_score():
    result, methods = run_api([ok(0.94)])
    assert result.score == 0.94 and methods == ["GET"]


def test_upload_when_link_fails():
    result, methods = run_api([fail(6), ok(0.1)])
    assert result.score == 0.1 and methods == ["GET", "POST"]


@pytest.mark.parametrize("replies,reason,calls", [
    ([fail(1)], "bad_keys", 1),
    ([fail(32)], "quota", 1),
    ([fail(950), fail(950)], "error", 2),
    ([fail(33)] * 4, "throttled", 4),
])
def test_failures(monkeypatch, replies, reason, calls):
    monkeypatch.setattr(sightengine, "THROTTLE_DELAYS", (0, 0, 0))
    result, methods = run_api(replies)
    assert result.reason == reason and len(methods) == calls


def test_missing_keys_makes_no_call():
    result, methods = run_api([], keys=("", ""))
    assert result.reason == "bad_keys" and methods == []


def test_rejects_non_images():
    with pytest.raises(UnsupportedImage):
        inspect(b"not an image")


def test_no_credentials(tmp_path):
    assert check(png(), "image/png", make_context(tmp_path)).status == "none"


def test_ai_declaration_and_watermarks():
    def manifest(action):
        return {"assertions": [{"label": "c2pa.actions.v2", "data": {"actions": [action]}}]}

    source = "http://cv.iptc.org/newscodes/digitalsourcetype/"
    assert declares_ai(manifest({"digitalSourceType": source + "trainedAlgorithmicMedia"}))
    assert not declares_ai(manifest({"digitalSourceType": source + "digitalCapture"}))
    assert declares_ai(manifest({"action": "c2pa.watermarked", "description": "SynthID"}))
    assert not declares_ai(manifest({"action": "c2pa.watermarked"}))


@pytest.mark.parametrize("score,expected", [
    (0.80, "This image may be AI-generated or AI-edited, you should check with SynthID"),
    (0.799, "No signs of AI found (not guaranteed AI free)"),
    (None, "Check incomplete"),
])
def test_threshold(score, expected):
    assert heading(CheckResult(C2paResult("none"), DetectionResult(score=score))) == expected


def test_confirmed_ai_skips_pixel_analysis(tmp_path, monkeypatch):
    monkeypatch.setattr("detector.c2pa_check.check", lambda *a: C2paResult("valid", ai=True))
    result = asyncio.run(check_image("u", png(), make_context(tmp_path), detector=None))
    assert result.pixel is None


def test_finding_is_one_line():
    pixel = format_report(CheckResult(C2paResult("none"), DetectionResult(score=0.94))).splitlines()
    assert len(pixel) == 2 and "score 0.94" in pixel[0] and "Content Credentials" not in pixel[0]
    credentials = format_report(CheckResult(C2paResult("valid", ai=True, generator="Gen"), None)).splitlines()
    assert len(credentials) == 2 and "Gen" in credentials[0] and "Pixel" not in credentials[0]
