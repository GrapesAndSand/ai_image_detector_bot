"""Discord flows with fake Discord objects."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

import bot as bot_module
from conftest import png, run
from detector import admin, config
from detector.interfaces import CheckResult, DetectionResult, HostUsage, Settings
from detector.c2pa_check import C2paResult


def make_bot(tmp_path, storage, score=0.94, state="ok"):
    client = bot_module.Bot(config.load({"DISCORD_TOKEN": "t", "GUILD_ID": "1", "DATA_DIR": str(tmp_path)}))
    client.storage = storage
    client.host = SimpleNamespace(usage=AsyncMock(return_value=HostUsage(0, None, state)))
    result = CheckResult("h", C2paResult("none"), DetectionResult("ok", score), "sightengine", 0)
    client.pipeline = SimpleNamespace(check=AsyncMock(return_value=result))
    client.detector = SimpleNamespace(name="sightengine")
    return client


def attachment(name="a.png"):
    return SimpleNamespace(filename=name, url="u", size=len(png()), read=AsyncMock(return_value=png()))


def message(channel_id=10, can_send=True):
    msg = MagicMock()
    msg.guild.id = 1
    msg.attachments = [attachment(), attachment("notes.txt")]
    msg.channel.id = channel_id
    permissions = discord.Permissions(view_channel=True, read_message_history=True, send_messages=can_send)
    msg.channel.permissions_for.return_value = permissions
    msg.channel.send = AsyncMock()
    return msg


def automatic(tmp_path, storage, msg, settings=None, **options):
    async def scenario():
        await storage.save_settings(settings or Settings(channels={10}))
        client = make_bot(tmp_path, storage, **options)
        await client.on_message(msg)
        return client

    return run(scenario())


def test_automatic_reply_on_finding(tmp_path, storage):
    msg = message()
    automatic(tmp_path, storage, msg)
    assert "may be AI-generated" in msg.channel.send.call_args.args[0]


@pytest.mark.parametrize("settings,options,channel", [
    (None, {"score": 0.1}, 10),
    (None, {"state": "stop"}, 10),
    (Settings(bot_on=False, channels={10}), {}, 10),
    (None, {}, 99),
])
def test_automatic_silence(tmp_path, storage, settings, options, channel):
    msg = message(channel)
    automatic(tmp_path, storage, msg, settings, **options)
    msg.channel.send.assert_not_called()


def test_thread_uses_parent_channel(tmp_path, storage):
    msg = message()
    thread = MagicMock(spec=discord.Thread, id=55, parent_id=10)
    thread.permissions_for.return_value = discord.Permissions(
        view_channel=True, read_message_history=True, send_messages_in_threads=True)
    thread.send = AsyncMock()
    msg.channel = thread
    automatic(tmp_path, storage, msg)
    thread.send.assert_called_once()


def test_missing_permission_is_recorded_without_spending_credit(tmp_path, storage):
    msg = message(can_send=False)
    client = automatic(tmp_path, storage, msg)
    assert 10 in client.problems
    client.pipeline.check.assert_not_called()


def test_usage_warning_posts_once(tmp_path, storage):
    async def scenario():
        client = make_bot(tmp_path, storage, state="warn")
        channel = SimpleNamespace(send=AsyncMock())
        await client.warn_if_needed(channel)
        await client.warn_if_needed(channel)
        channel.send.assert_called_once()

    run(scenario())


@pytest.mark.parametrize("settings,files,state,expected", [
    (Settings(), ["a.png"], "ok", "may be AI-generated"),
    (Settings(bot_on=False), ["a.png"], "ok", "The bot is off"),
    (Settings(), ["a.gif"], "ok", "Supported formats"),
    (Settings(), ["a.png"], "stop", "No result available"),
])
def test_manual_check(tmp_path, storage, settings, files, state, expected):
    interaction = MagicMock()
    interaction.response.defer = AsyncMock()
    interaction.followup.send = AsyncMock()
    interaction.channel.send = AsyncMock()

    async def scenario():
        await storage.save_settings(settings)
        interaction.client = make_bot(tmp_path, storage, state=state)
        await bot_module.run_check(interaction, [attachment(f) for f in files])

    run(scenario())
    assert expected in interaction.followup.send.call_args.args[0]
    assert interaction.followup.send.call_args.kwargs["ephemeral"]


def test_permissions():
    settings = Settings(admin_role_id=5)
    assert admin.is_admin(settings, is_owner=True, role_ids=set())
    assert admin.is_admin(settings, is_owner=False, role_ids={5})
    assert not admin.is_admin(settings, is_owner=False, role_ids={6})
    other = dict(is_owner=False, role_ids=set(), manage_server=True)
    assert admin.can_set_admin_role(Settings(), role_exists=False, **other)
    assert not admin.can_set_admin_role(settings, role_exists=True, **other)


def test_commands_register(tmp_path, storage):
    client = make_bot(tmp_path, storage)
    bot_module.register_commands(client)
    guild = client.guild_object
    names = {c.name for c in client.tree.get_commands(guild=guild)}
    assert {"check", "status", "help", "config", "bot", "service", "Check image"} <= names
    for command in client.tree.get_commands(guild=guild):
        command.to_dict(client.tree)
    assert len(admin.help_text("sightengine")) <= 2000


def test_startup_and_admin_commands(tmp_path):
    client = bot_module.Bot(config.load({"DISCORD_TOKEN": "t", "GUILD_ID": "1", "DATA_DIR": str(tmp_path),
                                         "TRUST_DIR": str(tmp_path)}))
    client.tree.sync = AsyncMock()

    def interaction(user_id):
        fake = MagicMock()
        fake.client = client
        fake.user.id, fake.guild.owner_id, fake.user.roles = user_id, 1, []
        fake.user.guild_permissions.manage_guild = False
        fake.response.send_message = AsyncMock()
        return fake

    async def call(path, user_id=1, *args):
        command = None
        for part in path.split():
            source = command or client.tree
            command = (source.get_command(part, guild=client.guild_object) if command is None
                       else source.get_command(part))
        fake = interaction(user_id)
        await command.callback(fake, *args)
        return fake.response.send_message.call_args.args[0]

    async def scenario():
        await client.setup_hook()
        channel, role = SimpleNamespace(id=10), MagicMock(id=5, mention="@mods")
        role.is_default.return_value = False
        assert "Only" in await call("bot off", 2)
        assert "can't" in await call("config adminrole", 2, role)
        assert "third party" in await call("config channel add", 1, channel)
        await call("config threshold", 1, 0.6)
        await call("config adminrole", 1, role)
        await call("bot off")
        await call("service c2pa", 1, "off")
        await call("service sightengine", 1, "off")
        settings = await client.storage.get_settings()
        assert settings == Settings(5, 0.6, False, False, False, {10})
        status = await call("status", 2)
        assert "<#10>" in status and "no API keys set" in status
        assert "SynthID" in await call("help", 2)
        await call("config channel remove", 1, channel)
        assert (await client.storage.get_settings()).channels == set()
        await client.close()

    run(scenario())
