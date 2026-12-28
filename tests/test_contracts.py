"""Contract tests every Storage, PixelDetector and HostMonitor adapter must pass.

To test a new adapter, add its factory to the matching list.
"""
import pytest

from conftest import fake_sightengine, image_ref, ok, run
from detector.c2pa_check import C2paResult
from detector.host import LinuxNet, NoLimit
from detector.interfaces import CheckResult, DetectionResult, Settings
from detector.storage import SqliteStorage


def sqlite(tmp_path, clock):
    return SqliteStorage(tmp_path / "contract.db", guild_id=1, clock=clock)


@pytest.mark.parametrize("make", [sqlite])
def test_storage(make, tmp_path, clock):
    async def scenario():
        storage = make(tmp_path, clock)
        assert await storage.get_settings() == Settings()
        settings = Settings(5, 0.5, False, False, False, {10, 11})
        await storage.save_settings(settings)

        result = CheckResult("hash", C2paResult("none"), DetectionResult("ok", 0.4), "a", clock.now)
        await storage.put_cached(result)
        assert await storage.get_cached("hash", "a") == result
        assert await storage.get_cached("hash", "other") is None

        assert await storage.add_usage("m", "p", 5) == 5
        assert await storage.add_usage("m", "p", 5) == 10
        assert await storage.get_usage("m", "q") == 0
        await storage.set_state("k", "v")
        await storage.close()

        reopened = make(tmp_path, clock)
        assert await reopened.get_settings() == settings
        assert await reopened.get_usage("m", "p") == 10
        assert await reopened.get_state("k") == "v"
        clock.now += 30 * 24 * 3600
        assert await reopened.get_cached("hash", "a") is None
        await reopened.purge_expired()

    run(scenario())


@pytest.mark.parametrize("make", [fake_sightengine])
def test_pixel_detector(make, tmp_path, storage):
    async def scenario():
        async with make([ok(0.94)], storage) as detector:
            assert detector.name
            before = await detector.quota()
            result = await detector.score(image_ref(tmp_path))
            assert (result.status, result.score) == ("ok", 0.94)
            after = await detector.quota()
            assert before.health == "ok" and after.day_used > before.day_used
            detector.reset()

    run(scenario())


def no_limit(tmp_path, storage):
    return NoLimit()


def linux_net(tmp_path, storage):
    (tmp_path / "eth0" / "statistics").mkdir(parents=True)
    (tmp_path / "eth0" / "statistics" / "tx_bytes").write_text("10\n")
    (tmp_path / "boot").write_text("one\n")
    return LinuxNet(storage, "eth0", 1000, net_root=tmp_path, boot_id=tmp_path / "boot")


@pytest.mark.parametrize("make", [no_limit, linux_net])
def test_host_monitor(make, tmp_path, storage):
    usage = run(make(tmp_path, storage).usage())
    assert usage.used >= 0 and usage.state == "ok"
