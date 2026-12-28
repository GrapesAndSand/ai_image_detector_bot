import json

import pytest

from conftest import FIXTURES, fail, fake_sightengine, image_ref, ok, png, run, saved
from detector import config, sightengine
from detector.c2pa_check import C2paResult, check, declares_ai, make_context
from detector.host import LinuxNet
from detector.interfaces import CheckResult, DetectionResult, Settings
from detector.pipeline import Pipeline, UnsupportedImage, inspect
from detector.report import format_report, heading

MAYBE = "This image may be AI-generated or AI-edited, you should check with SynthID"
NO_SIGNS = "No signs of AI found (not guaranteed AI free)"


def score(replies, tmp_path, storage, size=None, **options):
    async def scenario():
        async with fake_sightengine(replies, storage, **options) as detector:
            result = await detector.score(image_ref(tmp_path, size))
            return result, detector.methods, await detector.quota()

    return run(scenario())


def test_score_from_saved_response(tmp_path, storage):
    result, methods, quota = score([saved("success")], tmp_path, storage)
    assert result.score == 0.94 and methods == ["GET"] and quota.day_used == 5


def test_upload_when_link_fails(tmp_path, storage):
    result, methods, quota = score([fail(6), ok(0.1)], tmp_path, storage)
    assert result.score == 0.1 and methods == ["GET", "POST"] and quota.month_used == 5


@pytest.mark.parametrize("replies,reason,calls", [
    ([fail(1)], "bad_keys", 1),
    ([fail(32)], "quota", 1),
    ([fail(30)], "quota", 1),
    ([fail(950), fail(950)], "error", 2),
    ([saved("throttled")] * 4, "throttled", 4),
    ([fail(14)], "too_large", 1),
])
def test_failures(monkeypatch, tmp_path, storage, replies, reason, calls):
    monkeypatch.setattr(sightengine, "THROTTLE_DELAYS", (0, 0, 0))
    result, methods, quota = score(replies, tmp_path, storage)
    assert result.reason == reason and len(methods) == calls and quota.day_used == 0


def test_rejected_keys_stop_calls_until_reset(tmp_path, storage):
    async def scenario():
        async with fake_sightengine([fail(1), ok(0.2)], storage) as detector:
            await detector.score(image_ref(tmp_path))
            assert (await detector.score(image_ref(tmp_path))).reason == "bad_keys"
            assert len(detector.methods) == 1
            detector.reset()
            assert (await detector.score(image_ref(tmp_path))).score == 0.2

    run(scenario())


@pytest.mark.parametrize("limits,health", [
    ({"daily_limit": 4}, "daily limit reached"),
    ({"monthly_limit": 4}, "monthly limit reached"),
    ({"user": ""}, "no API keys set"),
])
def test_no_call_when_unusable(tmp_path, storage, limits, health):
    result, methods, quota = score([], tmp_path, storage, **limits)
    assert result.status == "not_run" and methods == [] and quota.health == health


def test_provider_daily_limit_clears_next_day(tmp_path, storage, clock):
    async def scenario():
        async with fake_sightengine([fail(32), ok(0.3)], storage, now=clock) as detector:
            await detector.score(image_ref(tmp_path))
            assert (await detector.score(image_ref(tmp_path))).reason == "quota"
            clock.now += 24 * 3600
            assert (await detector.score(image_ref(tmp_path))).score == 0.3

    run(scenario())


def test_requests_are_spaced(tmp_path, storage, monkeypatch):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    async def scenario():
        async with fake_sightengine([ok(0), ok(0)], storage, interval=1.0) as detector:
            monkeypatch.setattr(sightengine.asyncio, "sleep", sleep)
            await detector.score(image_ref(tmp_path))
            await detector.score(image_ref(tmp_path))

    run(scenario())
    assert max(waits) > 0.5


def test_size_limits(tmp_path, storage):
    result, methods, _ = score([], tmp_path, storage, size=12_000_001)
    assert result.reason == "too_large" and methods == []
    with pytest.raises(UnsupportedImage):
        inspect(b"not an image")


@pytest.mark.parametrize("name,trusted,ai", [
    ("ai_signed.png", False, True),
    ("ai_signed.png", True, True),
    ("camera_signed.png", False, False),
])
def test_signed_images(tmp_path, name, trusted, ai):
    if trusted:
        (tmp_path / "root.pem").write_bytes((FIXTURES / "test_root.pem").read_bytes())
    result = check((FIXTURES / name).read_bytes(), "image/png", make_context(tmp_path))
    assert (result.status, result.ai, result.trusted, result.generator) == ("valid", ai, trusted, "SampleTool")


def test_absent_and_tampered_credentials(tmp_path):
    context = make_context(tmp_path)
    assert check(png(), "image/png", context).status == "none"
    data = bytearray((FIXTURES / "ai_signed.png").read_bytes())
    data[data.index(b"IDAT") + 6] ^= 1
    result = check(bytes(data), "image/png", context)
    assert result.status == "invalid" and not result.ai


def test_ai_declaration_and_watermarks():
    def manifest(action):
        return {"assertions": [{"label": "c2pa.actions.v2", "data": {"actions": [action]}}]}

    source = "http://cv.iptc.org/newscodes/digitalsourcetype/"
    assert declares_ai(manifest({"digitalSourceType": source + "compositeWithTrainedAlgorithmicMedia"}))
    assert not declares_ai(manifest({"digitalSourceType": source + "digitalCapture"}))
    assert declares_ai(manifest({"action": "c2pa.watermarked", "description": "SynthID"}))
    assert not declares_ai(manifest({"action": "c2pa.watermarked"}))


def result_for(value, c2pa=None):
    pixel = DetectionResult("ok", value) if value is not None else DetectionResult(reason="quota")
    return CheckResult("h", c2pa or C2paResult("none"), pixel, "sightengine", 0)


@pytest.mark.parametrize("value,expected", [(0.80, MAYBE), (0.799, NO_SIGNS), (None, "Check incomplete")])
def test_threshold(value, expected):
    assert heading(result_for(value), 0.80) == expected


def test_report_wording():
    assert len(format_report(result_for(0.94), 0.8).splitlines()) == 2
    credentials = CheckResult("h", C2paResult("valid", ai=True, generator="Gen`@x"), None, "s", 0)
    lines = format_report(credentials, 0.8).splitlines()
    assert len(lines) == 2 and "`Genx`" in lines[0]
    assert "Content Credentials:** not run" in format_report(result_for(0.1, C2paResult("off")), 0.8)


def pipeline_run(tmp_path, storage, replies, data, settings_list, clock):
    async def download():
        return data

    async def scenario():
        async with fake_sightengine(replies, storage) as detector:
            pipeline = Pipeline(storage, detector, make_context(tmp_path), tmp_path / "tmp", now=clock)
            results = [await pipeline.check("u", len(data), download, s) for s in settings_list]
            assert list((tmp_path / "tmp").iterdir()) == []
            return results, len(detector.methods)

    return run(scenario())


def test_cache_reuses_score(tmp_path, storage, clock):
    both = Settings()
    results, calls = pipeline_run(
        tmp_path, storage, [ok(0.9)], png(),
        [Settings(c2pa_on=False), both, Settings(detector_on=False), both], clock)
    assert calls == 1
    assert [r.pixel.score for r in results] == [0.9, 0.9, None, 0.9]
    assert results[0].c2pa.status == "off" and results[1].c2pa.status == "none"


def test_failed_check_is_not_cached(tmp_path, storage, clock):
    results, calls = pipeline_run(tmp_path, storage, [fail(4), ok(0.5)], png(), [Settings()] * 2, clock)
    assert calls == 2 and results[1].pixel.score == 0.5


def test_confirmed_ai_skips_pixel_analysis(tmp_path, storage, clock):
    data = (FIXTURES / "ai_signed.png").read_bytes()
    results, calls = pipeline_run(tmp_path, storage, [], data, [Settings()] * 2, clock)
    assert calls == 0 and all(r.pixel is None and r.c2pa.ai for r in results)


def test_download_retries_once(tmp_path, storage, clock):
    attempts = []

    async def download():
        attempts.append(1)
        raise TimeoutError

    pipeline = Pipeline(storage, None, None, tmp_path / "tmp", now=clock)
    with pytest.raises(TimeoutError):
        run(pipeline.check("u", 10, download, Settings()))
    assert len(attempts) == 2


def test_outbound_levels_reset_and_rollover(tmp_path, storage, clock):
    counter = tmp_path / "eth0" / "statistics" / "tx_bytes"
    counter.parent.mkdir(parents=True)
    boot = tmp_path / "boot"

    def reading(value, boot_name="a"):
        counter.write_text(str(value))
        boot.write_text(boot_name)
        usage = run(LinuxNet(storage, "eth0", 1000, clock, tmp_path, boot).usage())
        return usage.used, usage.state

    assert reading(100) == (100, "ok")
    assert reading(800) == (800, "warn")
    assert reading(150, "b") == (950, "stop")  # counter restarted after a reboot
    clock.now += 40 * 24 * 3600
    assert reading(170, "b") == (20, "ok")


def test_config(tmp_path):
    env = {"DISCORD_TOKEN": "t", "GUILD_ID": "1", "DATA_DIR": str(tmp_path)}
    loaded = config.load(env)
    assert loaded.host_monitor == "none" and loaded.data_dir == tmp_path
    for bad in ({"GUILD_ID": "x"}, {"HOST_MONITOR": "cloud"}, {"DISCORD_TOKEN": ""}):
        with pytest.raises(SystemExit):
            config.load({**env, **bad})
