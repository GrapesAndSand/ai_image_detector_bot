"""Read and validate Content Credentials."""
import io
import json
import logging
from dataclasses import dataclass
from pathlib import Path

import c2pa

log = logging.getLogger(__name__)

AI_SOURCE_TYPES = ("trainedAlgorithmicMedia", "compositeWithTrainedAlgorithmicMedia")


@dataclass
class C2paResult:
    status: str  # none, invalid, valid, off
    ai: bool = False
    trusted: bool = False
    generator: str | None = None


def make_context(trust_dir: Path) -> c2pa.Context:
    pem = "\n".join(p.read_text() for p in sorted(trust_dir.glob("*.pem")))
    if not pem:
        log.warning("No trust list in %s; all signers will show as untrusted", trust_dir)
    # Remote manifests stay off so an uploaded file can't make the bot visit a URL.
    settings = {"verify": {"verify_trust": True, "remote_manifest_fetch": False}}
    if pem:
        settings["trust"] = {"trust_anchors": pem}
    return c2pa.Context.from_dict(settings)


def declares_ai(manifest: dict) -> bool:
    for assertion in manifest.get("assertions", []):
        if not assertion.get("label", "").startswith("c2pa.actions"):
            continue
        for action in assertion.get("data", {}).get("actions", []):
            if str(action.get("digitalSourceType", "")).rsplit("/", 1)[-1] in AI_SOURCE_TYPES:
                return True
            # A watermark action only counts as AI if it names SynthID.
            if "watermarked" in action.get("action", "") and "synthid" in json.dumps(action).lower():
                return True
    return False


def check(data: bytes, mime: str, context: c2pa.Context) -> C2paResult:
    try:
        reader = c2pa.Reader.try_create(mime, io.BytesIO(data), context=context)
        if reader is None:
            return C2paResult("none")
        with reader:
            store = json.loads(reader.json())
        state = store.get("validation_state")
        if state not in ("Valid", "Trusted"):
            log.info("C2PA data is invalid (state=%s); ignoring its claims", state)
            return C2paResult("invalid")
        manifests = store.get("manifests", {})
        active = manifests.get(store.get("active_manifest"), {})
        info = active.get("claim_generator_info") or [{}]
        return C2paResult(
            status="valid",
            # Older manifests are checked too, so a later crop doesn't hide AI use.
            ai=any(declares_ai(m) for m in manifests.values()),
            trusted=state == "Trusted",
            generator=info[0].get("name") or active.get("claim_generator"),
        )
    except Exception as e:  # malformed files must not crash the bot
        log.info("C2PA data is unreadable: %s", e)
        return C2paResult("invalid")
