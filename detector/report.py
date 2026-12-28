"""Result headings and wording."""
from .interfaces import CheckResult


def heading(result: CheckResult, threshold: float) -> str:
    if result.c2pa.ai:
        return "Content Credentials say AI was used"
    score = result.pixel.score
    if score is None:
        return "Check incomplete"
    if score >= threshold:
        return "This image may be AI-generated or AI-edited, you should check with SynthID"
    return "No signs of AI found (not guaranteed AI free)"


def credentials_line(result: CheckResult) -> str:
    c = result.c2pa
    if c.status == "off":
        return "not run"
    if c.status == "none":
        return "none found"
    if c.status == "invalid":
        return "present but invalid or unreadable, so ignored"
    return "; ".join(["valid, no AI use declared", *signer_details(result)])


def signer_details(result: CheckResult) -> list[str]:
    c = result.c2pa
    details = []
    if c.generator:
        # The name comes from the file, so strip anything that could format or ping.
        name = "".join(ch for ch in str(c.generator) if ch.isalnum() or ch in " ._-/()")[:60]
        details.append(f"made with `{name}`")
    if not c.trusted:
        details.append("signer is not on the trust list")
    return details


def pixel_line(result: CheckResult) -> str:
    if result.pixel.score is None:
        return "not run"
    # Rounded down so a score below the threshold never displays as reaching it.
    return f"score {int(result.pixel.score * 100 + 1e-9) / 100:.2f} out of 1"


def is_finding(result: CheckResult, threshold: float) -> bool:
    score = result.pixel.score if result.pixel else None
    return result.c2pa.ai or (score is not None and score >= threshold)


def finding_line(result: CheckResult, threshold: float) -> str | None:
    """One line naming the check that found AI, or None if neither did."""
    if not is_finding(result, threshold):
        return None
    if result.c2pa.ai:
        details = "; ".join(signer_details(result))
        return f"**{heading(result, threshold)}**" + (f" ({details})" if details else "")
    return f"**{heading(result, threshold)}** (pixel analysis {pixel_line(result)})"


def format_report(result: CheckResult, threshold: float) -> str:
    finding = finding_line(result, threshold)
    lines = [finding] if finding else [
        f"**{heading(result, threshold)}**",
        f"**Pixel analysis:** {pixel_line(result)}",
        f"**Content Credentials:** {credentials_line(result)}",
    ]
    return "\n".join([*lines, "*This is an automated estimate and can be wrong.*"])
