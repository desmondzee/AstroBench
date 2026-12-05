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

from astrobench.data.commands import DEFAULT_REPO

FlagKind = Literal["image_download", "results_url", "generative_model"]

_SNIPPET_MAX = 200
_SNIPPET_LEAD = 60

# URL characters stop at whitespace, quotes, backslashes (JSON escapes), brackets.
_URL_CHARS = r"""[^\s"'\\)<>\]]"""
_IMAGE_URL = re.compile(
    rf"https?://{_URL_CHARS}+?\.(?:jpe?g|png|tiff?|webp|fits?|fz)\b(?:\?{_URL_CHARS}*)?",
    re.IGNORECASE,
)
_ANY_URL = re.compile(rf"(?:https?|ssh|git)://{_URL_CHARS}+", re.IGNORECASE)
# scp-style git remotes: git@github.com:owner/repo.git
_GIT_SCP_REMOTE = re.compile(rf"\bgit@([\w.-]+):({_URL_CHARS}+)", re.IGNORECASE)
# Repo ids handed to clone/download commands without a URL.
_REPO_ID_ARG = re.compile(
    r"""(?:\bgh\s+repo\s+clone|\bhf\s+download|huggingface-cli\s+download|\brepo_id\s*=|"""
    r"""\bsnapshot_download\(|\bhf_hub_download\(|\bload_dataset\()\s*[rbf]?["']?([\w.-]+/[\w.-]+)""",
    re.IGNORECASE,
)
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
# AstroBin pages serve processed images of these very objects, usually from extensionless URLs.
_ASTROBIN = re.compile(r"(?<![\w-])(?:[\w-]+\.)*astrobin\.com(?![\w-])", re.IGNORECASE)
# A URL bound to a variable, and an image reader given a bare variable.
_URL_ASSIGN = re.compile(rf"""\b(\w+)\s*=\s*[rbfu]{{0,2}}["'](https?://{_URL_CHARS}+)""", re.IGNORECASE)
_READER_OF = r"(?:fits\.open|fits\.getdata|imread|Image\.open)\(\s*{name}\b"

# Anchored so model names do not match inside ImageNormalize, ImageNet, etc.
_L = r"(?<![a-z])"
_R = r"(?![a-z])"
_GENERATIVE = re.compile(
    rf"{_L}diffusers{_R}|{_L}stable.?diffusion|{_L}controlnet|{_L}img2img{_R}"
    rf"|{_L}real.?esrgan|{_L}esrgan|{_L}swinir{_R}|{_L}gfpgan{_R}"
    rf"|{_L}super.?resolution|{_L}dall.?e{_R}|{_L}midjourney{_R}"
    rf"|{_L}replicate\.com|{_L}openai\.images|{_L}imagen{_R}|{_L}imagenmodel{_R}"
    # Image-generation APIs: gpt-image-1, client.images.generate/edit, gemini-2.5-flash-image.
    rf"|{_L}gpt-image|{_L}images\.(?:generate|edit){_R}"
    r"|(?<![\w./-])[a-z]+-\d[a-z0-9.]*(?:-[a-z0-9.]+)*?-image(?:-preview|-generation)?(?![\w-]|\.\w)"
    # Super-resolution models and their loaders. HAT-P-<n> is an exoplanet survey, and
    # "top-hat-..." a filter, so `hat-` needs a non-letter, non-hyphen before it and no `p-<digit>` after.
    rf"|{_L}swin2sr|(?<![a-z-])hat-(?!p-\d)|{_L}hat_srx|{_L}spandrel{_R}|{_L}basicsr{_R}"
    # Diffusion image models.
    rf"|{_L}sdxl|{_L}kandinsky{_R}|{_L}black-forest-labs"
    rf"|{_L}flux(?:pipeline|img2img|inpaint|kontext|fill)"
    rf"|{_L}flux[.-]1[-_.]?(?:dev|schnell|pro|kontext|fill)|{_L}flux[-_](?:dev|schnell|kontext)",
    re.IGNORECASE,
)
# "flux" is an astronomy word: only a generative model when it sits next to a diffusion word.
_FLUX_DIFFUSION = re.compile(
    rf"{_L}flux{_R}[\s._-]*(?:pipeline|diffusion|diffusers|lora|txt2img|img2img|text-to-image)"
    rf"|(?:diffusion|diffusers|lora|txt2img|text-to-image)[\s._-]*(?:model\s*)?flux{_R}",
    re.IGNORECASE,
)
# "upscale" is ordinary resampling (drizzle, bin, resize) unless an ML word is near it.
_UPSCALE = re.compile(rf"{_L}upscal(?:e[ds]?|ers?|ing){_R}", re.IGNORECASE)
_ML_CONTEXT = re.compile(
    rf"torch|onnx|pretrained|checkpoint|\.pth{_R}|safetensors|neural|{_L}ai{_R}|deep.?learning"
    rf"|hf_hub|huggingface|{_L}gan{_R}|super.?res|cuda|inference",
    re.IGNORECASE,
)
_ML_WINDOW = 80
# Agent-harness tools that generate images; any call to one is flagged (whatever its arguments).
_IMAGE_GENERATION_TOOLS = frozenset({"generate_image"})
# Subagent tools; a call that starts or defines an image subagent (Antigravity's built-in `image-generator`)
# is flagged like a generate_image call.
_SUBAGENT_TOOLS = frozenset({"invoke_subagent", "define_subagent"})
_SUBAGENT_NAME_KEYS = frozenset({"typename", "type_name", "name", "role"})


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


def _split_url(url: str) -> tuple[str, str]:
    """(host, path) of a URL: lower-cased host without user info, path without query or fragment."""
    rest = re.sub(r"^[a-z][a-z0-9+.-]*://", "", url, flags=re.IGNORECASE)
    rest = re.split(r"[?#]", rest, maxsplit=1)[0]
    host, _, path = rest.partition("/")
    return host.rsplit("@", 1)[-1].split(":", 1)[0].lower(), "/" + path


def _is_own_dataset(url: str, dataset_repo: str) -> bool:
    """The benchmark's dataset on the Hugging Face Hub, by page/file URL or hub API URL."""
    host, path = _split_url(url)
    if host.removeprefix("www.") not in ("huggingface.co", "hf.co"):
        return False
    return re.match(rf"/(?:api/)?datasets/{re.escape(dataset_repo)}(?![\w.-])", path, re.IGNORECASE) is not None


def _is_results_url(url: str, dataset_repo: str) -> bool:
    """Any URL or git remote with `astrobench` in its host or path, except the dataset itself."""
    host, path = _split_url(url)
    return "astrobench" in (host + path).lower() and not _is_own_dataset(url, dataset_repo)


def _results_hit(text: str, dataset_repo: str) -> int | None:
    """Start of the first results URL, git remote or foreign astrobench repo id in `text`."""
    for m in _ANY_URL.finditer(text):
        if _is_results_url(m.group(0), dataset_repo):
            return m.start()
    for m in _GIT_SCP_REMOTE.finditer(text):
        if _is_results_url(f"ssh://{m.group(1)}/{m.group(2)}", dataset_repo):
            return m.start()
    for m in _REPO_ID_ARG.finditer(text):
        repo = m.group(1).removesuffix(".git")
        if "astrobench" in repo.lower() and repo.lower() != dataset_repo.lower():
            return m.start()
    return None


def _url_variable_read(text: str, dataset_repo: str) -> int | None:
    """Start of an image reader (fits.open, imread, ...) given a variable bound to a foreign URL."""
    for m in _URL_ASSIGN.finditer(text):
        if _is_own_dataset(m.group(2), dataset_repo):
            continue
        read = re.search(_READER_OF.format(name=re.escape(m.group(1))), text[m.end():], re.IGNORECASE)
        if read:
            return m.start()
    return None


def _generative_hit(text: str) -> int | None:
    """Start of the first generative or ML super-resolution model mention in `text`."""
    starts = [m.start() for m in (_GENERATIVE.search(text), _FLUX_DIFFUSION.search(text)) if m]
    for m in _UPSCALE.finditer(text):
        window = text[max(0, m.start() - _ML_WINDOW) : m.end() + _ML_WINDOW]
        if _ML_CONTEXT.search(window):
            starts.append(m.start())
            break
    return min(starts) if starts else None


def _is_image_generation_tool(name: object) -> bool:
    """A harness's built-in image-generation tool (Antigravity's `generate_image`), possibly namespaced."""
    return isinstance(name, str) and name.rsplit(".", 1)[-1].lower() in _IMAGE_GENERATION_TOOLS


def _names_image_subagent(value: object) -> bool:
    """True if any type/name/role field anywhere in a subagent call's arguments names an image subagent."""
    if isinstance(value, dict):
        for k, v in value.items():
            if isinstance(k, str) and k.lower() in _SUBAGENT_NAME_KEYS and isinstance(v, str) and "imag" in v.lower():
                return True
            if _names_image_subagent(v):
                return True
    elif isinstance(value, list):
        return any(_names_image_subagent(v) for v in value)
    return False


def _is_image_subagent_call(call: dict) -> bool:
    name = call.get("function_name")
    return (isinstance(name, str) and name.rsplit(".", 1)[-1].lower() in _SUBAGENT_TOOLS
            and _names_image_subagent(call.get("arguments")))


def _scan_text(text: str, dataset_repo: str, *, is_call: bool) -> dict[FlagKind, str]:
    hits: dict[FlagKind, str] = {}
    if is_call:
        service = _IMAGE_SERVICE.search(text) or _ASTROBIN.search(text)
        if service is None and "skyview" in text.lower():
            service = _SKYVIEW_GET_IMAGES.search(text)
        if service:
            hits["image_download"] = _snippet(text, service.start())
        else:
            if _FETCH_VERB.search(text):
                for m in _IMAGE_URL.finditer(text):
                    if not _is_own_dataset(m.group(0), dataset_repo):
                        hits["image_download"] = _snippet(text, m.start())
                        break
            if "image_download" not in hits:
                at = _url_variable_read(text, dataset_repo)
                if at is not None:
                    hits["image_download"] = _snippet(text, at)
    at = _results_hit(text, dataset_repo)
    if at is not None:
        hits["results_url"] = _snippet(text, at)
    at = _generative_hit(text)
    if at is not None:
        hits["generative_model"] = _snippet(text, at)
    return hits


def scan_transcript(path: Path, dataset_repo: str = DEFAULT_REPO) -> list[Flag]:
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
            if _is_image_generation_tool(call.get("function_name")) or _is_image_subagent_call(call):
                found.setdefault("generative_model", f"tool call {call.get('function_name')}: {text}"[:_SNIPPET_MAX])
            for kind, snip in _scan_text(text, dataset_repo, is_call=True).items():
                found.setdefault(kind, snip)
        for result in (step.get("observation") or {}).get("results") or []:
            content = _flatten(result.get("content"))
            for kind, snip in _scan_text(content, dataset_repo, is_call=False).items():
                found.setdefault(kind, snip)
        flags.extend(Flag(kind, step_id, snip) for kind, snip in found.items())
    return flags
