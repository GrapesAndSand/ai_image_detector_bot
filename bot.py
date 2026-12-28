"""Discord events, message menu, slash commands and replies."""
import logging
from typing import Literal, Union

import aiohttp
import discord
from discord import app_commands
from discord.ext import tasks
from dotenv import load_dotenv

from detector import admin, clock, config as config_module
from detector.c2pa_check import make_context
from detector.pipeline import Pipeline, UnsupportedImage
from detector.report import format_report, is_finding

SUPPORTED = (".png", ".jpg", ".jpeg", ".webp")
UNSUPPORTED_TEXT = "Supported formats: PNG, JPEG and WebP attachments."
NO_RESULT = "No result available"
HOST_WARNING = "⚠️ This bot has used 80% of its monthly data allowance. Checks stop at 95%."

log = logging.getLogger("bot")


def supported(attachments):
    return [a for a in attachments if a.filename.lower().endswith(SUPPORTED)]


def chunks(blocks: list[str], limit: int = 2000):
    """Join report blocks into as few messages as Discord's length limit allows."""
    message = ""
    for block in blocks:
        if message and len(message) + len(block) + 2 > limit:
            yield message
            message = ""
        message = f"{message}\n\n{block}" if message else block
    if message:
        yield message


class Bot(discord.Client):
    def __init__(self, config):
        intents = discord.Intents.default()
        intents.message_content = True  # needed to see attachments in automatic checks
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none())
        self.config = config
        self.guild_object = discord.Object(id=config.guild_id)
        self.tree = app_commands.CommandTree(self)
        self.problems: dict[int, str] = {}  # channel ID to a permission problem, shown in /status

    async def setup_hook(self):
        self.session = aiohttp.ClientSession()
        self.storage = config_module.make_storage(self.config)
        self.host = config_module.make_host(self.config, self.storage)
        self.detector = config_module.make_detector(self.config, self.session, self.storage, self.host)
        self.pipeline = Pipeline(self.storage, self.detector, make_context(self.config.trust_dir),
                                 self.config.data_dir / "tmp")
        if not self.detector.has_keys:
            log.warning("No Sightengine keys set; only Content Credentials will be checked")
        register_commands(self)
        # Commands registered to one server appear immediately.
        await self.tree.sync(guild=self.guild_object)
        self.every_minute.start()

    @tasks.loop(minutes=1)
    async def every_minute(self):
        try:
            await self.host.usage()
            await self.storage.purge_expired()
        except Exception:
            log.exception("Background upkeep failed")

    async def close(self):
        self.every_minute.cancel()
        if hasattr(self, "session"):
            await self.session.close()
        if hasattr(self, "storage"):
            await self.storage.close()
        await super().close()

    async def on_ready(self):
        log.info("Logged in as %s", self.user)

    async def check(self, attachment, settings):
        """Return the check result, or None if the image could not be processed."""
        try:
            return await self.pipeline.check(attachment.url, attachment.size, attachment.read, settings)
        except UnsupportedImage as e:
            log.info("Unsupported image: %s", e)
        except Exception:
            log.exception("Could not check an image")
        return None

    async def warn_if_needed(self, channel):
        """Post the monthly data warning once, in the channel of the current check."""
        try:
            usage = await self.host.usage()
            month = clock.month(discord.utils.utcnow().timestamp())
            if usage.state != "warn" or await self.storage.get_state("month_warned") == month:
                return
            await channel.send(HOST_WARNING)
            await self.storage.set_state("month_warned", month)
        except Exception:
            log.exception("Could not post the data usage warning")

    async def on_message(self, message: discord.Message):
        if not message.guild or message.guild.id != self.config.guild_id or message.author == self.user:
            return
        images = supported(message.attachments)
        if not images:
            return
        settings = await self.storage.get_settings()
        channel = message.channel
        in_thread = isinstance(channel, discord.Thread)
        monitored_id = channel.parent_id if in_thread else channel.id
        if not settings.bot_on or monitored_id not in settings.channels:
            return
        if (await self.host.usage()).state == "stop":
            return

        # Checked before downloading, so no credit is spent on a reply that can't be sent.
        permissions = channel.permissions_for(message.guild.me)
        can_send = permissions.send_messages_in_threads if in_thread else permissions.send_messages
        if not (permissions.view_channel and permissions.read_message_history and can_send):
            self.problems[channel.id] = f"Missing permission to reply in <#{channel.id}>"
            log.warning("Missing permission to reply in channel %s", channel.id)
            return
        self.problems.pop(channel.id, None)

        blocks = []
        for number, image in enumerate(images, 1):
            result = await self.check(image, settings)
            if result and is_finding(result, settings.threshold):
                label = f"__Image {number} of {len(images)}__\n" if len(images) > 1 else ""
                blocks.append(label + format_report(result, settings.threshold))
        try:
            # If the original was deleted, this posts without a reply link.
            reference = message.to_reference(fail_if_not_exists=False)
            for text in chunks(blocks):
                await channel.send(text, reference=reference, mention_author=False)
        except discord.Forbidden:
            self.problems[channel.id] = f"Missing permission to reply in <#{channel.id}>"
            log.warning("Missing permission to reply in channel %s", channel.id)
        except discord.HTTPException as e:
            log.warning("Could not send the result: %s", e)
        await self.warn_if_needed(channel)


async def run_check(interaction: discord.Interaction, attachments):
    """Run a manual check and always answer privately."""
    bot = interaction.client
    try:
        await interaction.response.defer(ephemeral=True, thinking=True)
        settings = await bot.storage.get_settings()
        images = supported(attachments)
        if not settings.bot_on:
            await interaction.followup.send("The bot is off", ephemeral=True)
        elif not images:
            await interaction.followup.send(UNSUPPORTED_TEXT, ephemeral=True)
        elif (await bot.host.usage()).state == "stop":
            await interaction.followup.send(NO_RESULT, ephemeral=True)
        else:
            blocks = []
            for number, image in enumerate(images, 1):
                result = await bot.check(image, settings)
                text = format_report(result, settings.threshold) if result else NO_RESULT
                blocks.append(f"__Image {number} of {len(images)}__\n{text}" if len(images) > 1 else text)
            for text in chunks(blocks):
                await interaction.followup.send(text, ephemeral=True)
            await bot.warn_if_needed(interaction.channel)
    except discord.NotFound:
        log.warning("The interaction expired before the result was sent")


def who(interaction: discord.Interaction) -> dict:
    return {"is_owner": interaction.user.id == interaction.guild.owner_id,
            "role_ids": {role.id for role in interaction.user.roles}}


async def reply(interaction: discord.Interaction, text: str):
    await interaction.response.send_message(text, ephemeral=True)


async def admin_settings(interaction: discord.Interaction):
    """Return the settings if the user is an administrator; otherwise refuse and return None."""
    settings = await interaction.client.storage.get_settings()
    if admin.is_admin(settings, **who(interaction)):
        return settings
    await reply(interaction, "Only the server owner or the bot's admin role can do that.")
    return None


def register_commands(bot: Bot):
    tree, guild = bot.tree, bot.guild_object
    name = bot.detector.name

    @tree.command(name="check", description=f"Check an image for AI (may be sent to {name.title()})", guild=guild)
    @app_commands.describe(image="PNG, JPEG or WebP image")
    async def check(interaction: discord.Interaction, image: discord.Attachment):
        await run_check(interaction, [image])

    @tree.context_menu(name="Check image", guild=guild)
    async def check_message(interaction: discord.Interaction, message: discord.Message):
        await run_check(interaction, message.attachments)

    @tree.command(name="status", description="Show what is on, service health and usage", guild=guild)
    async def status(interaction: discord.Interaction):
        settings = await bot.storage.get_settings()
        await reply(interaction, admin.status_text(settings, name, await bot.detector.quota(),
                                                   await bot.host.usage(), list(bot.problems.values())))

    @tree.command(name="help", description="What the results mean and their limits", guild=guild)
    async def help_command(interaction: discord.Interaction):
        await reply(interaction, admin.help_text(name))

    config = app_commands.Group(name="config", description="Configure the bot (admins)")
    channels = app_commands.Group(name="channel", description="Choose monitored channels", parent=config)
    Channel = Union[discord.TextChannel, discord.ForumChannel, discord.VoiceChannel, discord.StageChannel]

    @config.command(name="adminrole", description="Choose the bot administrator role")
    async def adminrole(interaction: discord.Interaction, role: discord.Role):
        settings = await bot.storage.get_settings()
        exists = bool(settings.admin_role_id and interaction.guild.get_role(settings.admin_role_id))
        allowed = admin.can_set_admin_role(
            settings, **who(interaction), role_exists=exists,
            manage_server=interaction.user.guild_permissions.manage_guild)
        if not allowed:
            await reply(interaction, "You can't change the admin role.")
        elif role.is_default():
            await reply(interaction, "Choose a role other than @everyone.")
        else:
            settings.admin_role_id = role.id
            await bot.storage.save_settings(settings)
            await reply(interaction, f"Admin role set to {role.mention}.")

    @channels.command(name="add", description="Check new images in a channel")
    async def add(interaction: discord.Interaction, channel: Channel):
        if settings := await admin_settings(interaction):
            settings.channels.add(channel.id)
            await bot.storage.save_settings(settings)
            await reply(interaction, f"Now checking <#{channel.id}>. Please tell members: "
                                     + admin.THIRD_PARTY.format(name=name.title()))

    @channels.command(name="remove", description="Stop checking a channel")
    async def remove(interaction: discord.Interaction, channel: Channel):
        if settings := await admin_settings(interaction):
            settings.channels.discard(channel.id)
            bot.problems.pop(channel.id, None)
            await bot.storage.save_settings(settings)
            await reply(interaction, f"No longer checking <#{channel.id}>.")

    @config.command(name="threshold", description="Set the pixel score that triggers a reply")
    async def threshold(interaction: discord.Interaction, value: app_commands.Range[float, 0.0, 1.0]):
        if settings := await admin_settings(interaction):
            settings.threshold = value
            await bot.storage.save_settings(settings)
            await reply(interaction, f"Threshold set to {value:g}.")

    power = app_commands.Group(name="bot", description="Turn checking on or off (admins)")

    def add_power(state: str):
        @power.command(name=state, description=f"Turn checking {state}")
        async def set_power(interaction: discord.Interaction):
            if settings := await admin_settings(interaction):
                settings.bot_on = state == "on"
                await bot.storage.save_settings(settings)
                await reply(interaction, f"Checking is {state}.")

    service = app_commands.Group(name="service", description="Turn a checking service on or off (admins)")

    def add_service(service_name: str, attribute: str):
        @service.command(name=service_name, description=f"Turn {service_name} on or off")
        async def set_service(interaction: discord.Interaction, state: Literal["on", "off"]):
            if settings := await admin_settings(interaction):
                setattr(settings, attribute, state == "on")
                await bot.storage.save_settings(settings)
                if attribute == "detector_on" and state == "on":
                    bot.detector.reset()
                await reply(interaction, f"{service_name} is {state}.")

    for state in ("on", "off"):
        add_power(state)
    add_service("c2pa", "c2pa_on")
    add_service(name, "detector_on")
    for group in (config, power, service):
        tree.add_command(group, guild=guild)

    @tree.error
    async def on_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
        log.error("Command failed", exc_info=error)
        try:
            if interaction.response.is_done():
                await interaction.followup.send(NO_RESULT, ephemeral=True)
            else:
                await reply(interaction, "Something went wrong. It has been logged.")
        except discord.HTTPException:
            log.warning("Could not report the command error")


def main():
    load_dotenv(config_module.ROOT / ".env")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = config_module.load()
    try:
        Bot(config).run(config.token, log_handler=None)
    except discord.PrivilegedIntentsRequired:
        raise SystemExit("Turn on the Message Content intent in the Developer Portal (see README.md)")


if __name__ == "__main__":
    main()
