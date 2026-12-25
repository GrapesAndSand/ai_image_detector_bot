"""Result headings and wording."""
from .pipeline import CheckResult

THRESHOLD = 0.80


def heading(result: CheckResult) -> str:
    if result.c2pa.ai:
        return "Content Credentials say AI was used"
    score = result.pixel.score
    if score is None:
        return "Check incomplete"
    if score >= THRESHOLD:
        return "This image is likely AI-generated or AI-edited"
    return "No signs found (origin unknown)"


def credentials_line(result: CheckResult) -> str:
    c = result.c2pa
    if c.status == "none":
        return "none found"
    if c.status == "invalid":
        return "present but invalid or unreadable, so ignored"
    text = "AI use declared" if c.ai else "valid, no AI use declared"
    if c.generator:
        # The name comes from the file, so strip anything that could format or ping.
        name = "".join(ch for ch in str(c.generator) if ch.isalnum() or ch in " ._-/()")[:60]
        text += f" (made with `{name}`)"
    if not c.trusted:
        text += "; signer is not on the trust list"
    return text


def pixel_line(result: CheckResult) -> str:
    if result.pixel is None:
        return "not needed"
    if result.pixel.score is None:
        return "not run"
    # Rounded down so a score below the threshold never displays as reaching it.
    return f"score {int(result.pixel.score * 100 + 1e-9) / 100:.2f} out of 1"


def format_report(result: CheckResult) -> str:
    return "\n".join([
        f"**{heading(result)}**",
        f"**Pixel analysis:** {pixel_line(result)}",
        f"**Content Credentials:** {credentials_line(result)}",
        "*This is an automated estimate and can be wrong.*",
    ])
