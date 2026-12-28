"""Permissions and the text shown by /status and /help."""
from .interfaces import HostUsage, QuotaStatus, Settings

THIRD_PARTY = "Images checked for pixels are sent to {name}, a third party."


def is_admin(settings: Settings, *, is_owner: bool, role_ids: set[int]) -> bool:
    return is_owner or settings.admin_role_id in role_ids


def can_set_admin_role(settings: Settings, *, is_owner: bool, role_ids: set[int],
                       manage_server: bool, role_exists: bool) -> bool:
    # A deleted role counts as unset, so the server can't get locked out.
    unset = settings.admin_role_id is None or not role_exists
    return is_admin(settings, is_owner=is_owner, role_ids=role_ids) or (unset and manage_server)


def status_text(settings: Settings, name: str, quota: QuotaStatus, host: HostUsage,
                problems: list[str]) -> str:
    def on(value: bool) -> str:
        return "on" if value else "off"

    channels = ", ".join(f"<#{c}>" for c in sorted(settings.channels)) or "none"
    role = f"<@&{settings.admin_role_id}>" if settings.admin_role_id else "not set"
    lines = [
        f"**Bot:** {on(settings.bot_on)}",
        f"**Content Credentials:** {on(settings.c2pa_on)}",
        f"**{name.title()}:** {on(settings.detector_on)}, health: {quota.health}",
        f"**Usage (UTC):** {quota.day_used}/{quota.day_limit} operations today, "
        f"{quota.month_used}/{quota.month_limit} this month",
        f"**Threshold:** {settings.threshold:g}",
        f"**Monitored channels:** {channels}",
        f"**Admin role:** {role}",
    ]
    if host.limit:
        lines.append(f"**Outbound data:** {host.used / 1e6:.0f} of {host.limit / 1e6:.0f} MB this month"
                     + (" (checks stopped)" if host.state == "stop" else ""))
    lines += [f"⚠️ {p}" for p in problems]
    return "\n".join(lines)[:2000]


def help_text(name: str) -> str:
    return f"""**What the bot does**
It checks PNG, JPEG and WebP attachments for signs of AI, and replies in monitored channels only when it finds some.

**Commands**
`/check` or **Apps → Check image**: private result for an image
`/status`: what is on, service health and usage
`/help`: this message
Admins: `/config`, `/bot`, `/service`

**What results mean**
• *Content Credentials say AI was used*: signed data in the file declares AI generation, editing or watermarking.
• *May be AI-generated or AI-edited*: the pixel score reached the server's threshold. It is an estimate.
• *No signs of AI found*: nothing was detected. This does **not** mean the image is AI-free.
• *Check incomplete*: a check could not run and nothing else was found.

**Limits**
Credentials are often stripped by editing or re-uploading. Pixel analysis can be wrong. Neither check reads SynthID from pixels.

**Privacy**
{THIRD_PARTY.format(name=name.title())} Results are kept for 30 days by file fingerprint; images, usernames and messages are not stored."""
