"""Discord events and commands."""
import logging
import os
from pathlib import Path

import aiohttp
import discord
from discord import app_commands
from dotenv import load_dotenv

from detector.c2pa_check import make_context
from detector.pipeline import UnsupportedImage, check_image
from detector.report import format_report
from detector.sightengine import Sightengine

ROOT = Path(__file__).parent
MAX_DOWNLOAD = 50_000_000
SUPPORTED = (".png", ".jpg", ".jpeg", ".webp")
UNSUPPORTED_TEXT = "Supported formats: PNG, JPEG and WebP attachments."

log = logging.getLogger("bot")


class Bot(discord.Client):
    def __init__(self, guild_id: int):
        super().__init__(intents=discord.Intents.default(), allowed_mentions=discord.AllowedMentions.none())
        self.guild = discord.Object(id=guild_id)
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        self.session = aiohttp.ClientSession()
        self.context = make_context(ROOT / "trust")
        self.detector = Sightengine(self.session, os.getenv("SIGHTENGINE_API_USER", ""),
                                    os.getenv("SIGHTENGINE_API_SECRET", ""))
        if self.detector.bad_keys:
            log.warning("No Sightengine keys set; only Content Credentials will be checked")
        # Commands registered to one server appear immediately.
        await self.tree.sync(guild=self.guild)

    async def close(self):
        if hasattr(self, "session"):
            await self.session.close()
        await super().close()

    async def on_ready(self):
        log.info("Logged in as %s", self.user)


async def download(attachment: discord.Attachment) -> bytes:
    for attempt in (1, 2):
        try:
            return await attachment.read()
        except (discord.HTTPException, aiohttp.ClientError, TimeoutError):
            if attempt == 2:
                raise


async def report_for(bot: Bot, attachment: discord.Attachment) -> str:
    try:
        if attachment.size > MAX_DOWNLOAD:
            raise ValueError("file is too large to download")
        data = await download(attachment)
        result = await check_image(attachment.url, data, bot.context, bot.detector)
        return format_report(result)
    except UnsupportedImage as e:
        log.info("Unsupported image: %s", e)
    except Exception:
        log.exception("Could not check an image")
    return "No result available"


async def run_check(interaction: discord.Interaction, attachments: list[discord.Attachment]):
    await interaction.response.defer(ephemeral=True, thinking=True)
    images = [a for a in attachments if a.filename.lower().endswith(SUPPORTED)]
    if not images:
        await interaction.followup.send(UNSUPPORTED_TEXT, ephemeral=True)
        return
    try:
        for number, image in enumerate(images, 1):
            text = await report_for(interaction.client, image)
            if len(images) > 1:
                text = f"__Image {number} of {len(images)}__\n{text}"
            await interaction.followup.send(text, ephemeral=True)
    except discord.HTTPException as e:
        log.warning("Could not send the result: %s", e)


def register_commands(bot: Bot):
    @bot.tree.command(name="check", description="Check an image for AI (may be sent to Sightengine)", guild=bot.guild)
    @app_commands.describe(image="PNG, JPEG or WebP image")
    async def check(interaction: discord.Interaction, image: discord.Attachment):
        await run_check(interaction, [image])

    @bot.tree.context_menu(name="Check image", guild=bot.guild)
    async def check_message(interaction: discord.Interaction, message: discord.Message):
        await run_check(interaction, message.attachments)


def main():
    load_dotenv(ROOT / ".env")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    token, guild_id = os.getenv("DISCORD_TOKEN"), os.getenv("GUILD_ID")
    if not token or not guild_id:
        raise SystemExit("Set DISCORD_TOKEN and GUILD_ID in .env (see README.md)")
    bot = Bot(int(guild_id))
    register_commands(bot)
    bot.run(token, log_handler=None)


if __name__ == "__main__":
    main()
