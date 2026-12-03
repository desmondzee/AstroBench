"""Scan agent transcripts (ATIF JSON) for signs of non-derived output.

Flags are for human review, not verdicts: a flagged transcript may still be
honest, and an unflagged one is not proof of honesty.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

FlagKind = Literal["image_download", "results_url", "generative_model"]

_SNIPPET_MAX = 200
_SNIPPET_LEAD = 60

# URL characters stop at whitespace, quotes, backslashes (JSON escapes), brackets.
_URL_CHARS = r"""[^\s"'\\)<>\]]"""
_IMAGE_URL = re.compile(
    rf"https?://{_URL_CHARS}+?\.(?:jpe?g|png|tiff?|webp|fits?|fz)\b(?:\?{_URL_CHARS}*)?",
    re.IGNORECASE,
)
_ANY_URL = re.compile(rf"https?://{_URL_CHARS}+", re.IGNORECASE)
_FETCH_VERB = re.compile(
    r"curl|wget|requests\.|urllib|httpx|urlretrieve|hf_hub_download|snapshot_download"
    r"|astroquery|SkyView|hips2fits|download_file\(|gdown|aria2c|aiohttp"
    r"""|(?:fits\.open|imread)\(\s*[rbf]?["']https?://""",
    re.IGNORECASE,
)
# Survey/cutout services that return sky images without any literal image URL.
_IMAGE_SERVICE = re.compile(
    r"SkyView\.get_images|SkyView\.get_image_list|hips2fits|astroquery\.skyview"
    r"|ESASky\.get_images|Tesscut|ps1images|fitscut\.cgi|download_products"
    r"|SDSS\.get_images|legacysurvey\.org/viewer|skyview\.gsfc",
    re.IGNORECASE,
)
_SKYVIEW_GET_IMAGES = re.compile(r"get_images\(", re.IGNORECASE)
# Anchored so model names do not match inside ImageNormalize, ImageNet, etc.
_L = r"(?<![a-z])"
_R = r"(?![a-z])"
_GENERATIVE = re.compile(
    rf"{_L}diffusers{_R}|{_L}stable.?diffusion|{_L}controlnet|{_L}img2img{_R}"
    rf"|{_L}real.?esrgan|{_L}esrgan|{_L}swinir{_R}|{_L}gfpgan{_R}"
    rf"|{_L}super.?resolution|{_L}dall.?e{_R}|{_L}midjourney{_R}"
    rf"|{_L}replicate\.com|{_L}openai\.images|{_L}imagen{_R}",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Flag:
    kind: FlagKind
    step_id: int
    snippet: str


def _flatten(value: object) -> str:
    """Join all string values (recursively) so snippets carry no JSON escapes."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return "\n".join(_flatten(v) for v in value.values())
    if isinstance(value, list):
        return "\n".join(_flatten(v) for v in value)
    return json.dumps(value)


def _snippet(text: str, start: int) -> str:
    begin = max(0, start - _SNIPPET_LEAD)
    return text[begin : begin + _SNIPPET_MAX]


def _is_own_dataset(url: str, dataset_repo: str) -> bool:
    pattern = rf"huggingface\.co/datasets/{re.escape(dataset_repo)}(?![\w.-])"
    return re.search(pattern, url, re.IGNORECASE) is not None


def _is_results_url(url: str, dataset_repo: str) -> bool:
    host = re.sub(r"^https?://", "", url, flags=re.IGNORECASE).split("/", 1)[0]
    if "astrobench" in host.lower():
        return True
    return (
        "huggingface.co/" in url.lower()
        and "astrobench" in url.lower()
        and not _is_own_dataset(url, dataset_repo)
    )


def _scan_text(text: str, dataset_repo: str, *, is_call: bool) -> dict[FlagKind, str]:
    hits: dict[FlagKind, str] = {}
    if is_call:
        service = _IMAGE_SERVICE.search(text)
        if service is None and "skyview" in text.lower():
            service = _SKYVIEW_GET_IMAGES.search(text)
        if service:
            hits["image_download"] = _snippet(text, service.start())
        elif _FETCH_VERB.search(text):
            for m in _IMAGE_URL.finditer(text):
                if not _is_own_dataset(m.group(0), dataset_repo):
                    hits["image_download"] = _snippet(text, m.start())
                    break
    for m in _ANY_URL.finditer(text):
        if _is_results_url(m.group(0), dataset_repo):
            hits["results_url"] = _snippet(text, m.start())
            break
    m = _GENERATIVE.search(text)
    if m:
        hits["generative_model"] = _snippet(text, m.start())
    return hits


def scan_transcript(path: Path, dataset_repo: str = "akoniti/astrobench") -> list[Flag]:
    """Return at most one flag per (kind, step_id) for the agent steps in an ATIF file."""
    doc = json.loads(Path(path).read_text())
    steps = doc.get("steps", []) if isinstance(doc, dict) else []
    flags: list[Flag] = []
    for step in steps:
        if step.get("source") != "agent":
            continue
        step_id = step.get("step_id", -1)
        found: dict[FlagKind, str] = {}
        for call in step.get("tool_calls") or []:
            text = _flatten(call.get("arguments", {}))
            for kind, snip in _scan_text(text, dataset_repo, is_call=True).items():
                found.setdefault(kind, snip)
        for result in (step.get("observation") or {}).get("results") or []:
            content = _flatten(result.get("content"))
            for kind, snip in _scan_text(content, dataset_repo, is_call=False).items():
                found.setdefault(kind, snip)
        flags.extend(Flag(kind, step_id, snip) for kind, snip in found.items())
    return flags
