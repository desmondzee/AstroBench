"""Structural secret scrubbing for published transcripts and notes.

Secrets are found by context in the parsed JSON (sensitive keys, name/value pairs, `--flag value` lists),
by pattern in strings (auth headers, `key=value`, long high-entropy runs, plus the runner's email and
token scrubbers), and exactly (literal secrets from a file or the environment). It never serialises and
re-parses JSON to scrub it, so values of any type are safe. Over-redaction is acceptable: the output is
for display only.
"""
import json
import os
import re
from pathlib import Path

from astrobench.runner.collect import REDACTED_SECRET, scrub_text

REDACTED = REDACTED_SECRET
MIN_EXACT_SECRET = 8  # shorter literal secrets are too likely to hit ordinary text
SECRET_ENV_VARS = ("WINDSURF_API_KEY", "DEVIN_API_KEY")

SENSITIVE = r"(?:api[_-]?key|token|secret|password|passwd|auth|credential|cookie|session[_-]?id|private[_-]?key)"
_SENSITIVE = re.compile(SENSITIVE, re.IGNORECASE)
# A list element after which the next element is a secret: `--api-key`, `-password`, `TOKEN=`, `secret:`.
_FLAG = re.compile(rf"^(?:-{{1,2}}[\w.-]*{SENSITIVE}[\w.-]*|[\w.-]*{SENSITIVE}[\w.-]*[:=])$", re.IGNORECASE)
# `<sensitive>[:=] value` inside a string, value up to whitespace, quote or end (an auth scheme word is skipped).
_KEYED = re.compile(rf"({SENSITIVE}[\w.-]*[\"']?\s*[:=]\s*[\"']?(?:(?:bearer|basic|token|digest)\s+)?)[^\s\"'\\]+",
                    re.IGNORECASE)
_BEARER = re.compile(r"\b(bearer\s+)[A-Za-z0-9_\-./+=~:]+", re.IGNORECASE)
_BASIC = re.compile(r"\b(Basic\s+)(?=[A-Za-z0-9+/=]*[0-9+/=])[A-Za-z0-9+/=]{8,}")
_RUN = re.compile(r"[A-Za-z0-9_\-./+=]{32,}")
_HASH = re.compile(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}")
_FILE_EXTENSION = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,4}$")
# Shapes that are never secrets: a pip pin, an env var or compiler flag pointing at an absolute path.
_BENIGN = re.compile(r"[A-Za-z0-9_.-]+==\d[\w.+-]*|[A-Za-z_][A-Za-z0-9_]*=/.*|-[A-Za-z]/.*")


def _is_secret_run(run: str) -> bool:
    """A long run with at least 3 character classes, unless it is a git/sha hash or looks like a path."""
    if _HASH.fullmatch(run):
        return False
    if run.startswith(("/", "./", "../", "~/")) or _FILE_EXTENSION.search(run) or _BENIGN.fullmatch(run):
        return False  # absolute/relative paths, URL paths (`//host/...`), file names, pins
    classes = (any(c.islower() for c in run) + any(c.isupper() for c in run) + any(c.isdigit() for c in run)
               + any(not c.isalnum() for c in run))
    return classes >= 3


def load_exact_secrets(redact_file: Path | None = None) -> list[str]:
    """Literal secrets: one per line of `redact_file`, plus WINDSURF_API_KEY / DEVIN_API_KEY if set."""
    found = []
    if redact_file is not None:
        found += [line.strip() for line in Path(redact_file).read_text().splitlines()]
    found += [os.environ.get(name, "").strip() for name in SECRET_ENV_VARS]
    return sorted({s for s in found if len(s) >= MIN_EXACT_SECRET}, key=lambda s: (-len(s), s))


class Scrubber:
    """Scrub (and optionally cap) every string, key and context-marked value of a JSON value."""

    def __init__(self, exact: list[str] | None = None, cap: int | None = None):
        self.exact = sorted(set(exact or ()), key=len, reverse=True)
        self.cap = cap

    def string(self, text: str) -> str:
        for secret in self.exact:
            text = text.replace(secret, REDACTED)
        text = scrub_text(text)  # emails, organisation, Devin key, keyed and sk-/ws- tokens
        text = _BEARER.sub(lambda m: m.group(1) + REDACTED, text)
        text = _BASIC.sub(lambda m: m.group(1) + REDACTED, text)
        text = _KEYED.sub(lambda m: m.group(1) + REDACTED, text)
        text = _RUN.sub(lambda m: REDACTED if _is_secret_run(m.group(0)) else m.group(0), text)
        if self.cap is not None and len(text) > self.cap:
            text = text[:self.cap - 1] + "…"
        return text

    def value(self, value):
        if isinstance(value, str):
            return self.string(value)
        if isinstance(value, list):
            return self._list(value)
        if isinstance(value, dict):
            return self._dict(value)
        return value  # numbers, booleans, None: only redacted by their context

    def _dict(self, d: dict) -> dict:
        # {"name": "WINDSURF_API_KEY", "value": "..."}: the sibling value is the secret.
        pair = any(str(k).lower() in ("name", "key") and isinstance(v, str) and _SENSITIVE.search(v)
                   for k, v in d.items())
        out = {}
        for key, val in d.items():
            name = str(key)
            secret = _SENSITIVE.search(name) or (pair and name.lower() == "value")
            out[self.string(name)] = REDACTED if secret else self.value(val)
        return out

    def _list(self, items: list) -> list:
        out, redact_next = [], False
        for item in items:
            out.append(REDACTED if redact_next else self.value(item))
            redact_next = isinstance(item, str) and bool(_FLAG.match(item)) and not redact_next
        return out

    def serialised(self, text: str) -> str:
        """Final pass over serialised JSON: replace every exact secret (raw or JSON-escaped) literally."""
        for secret in self.exact:
            for form in {secret, json.dumps(secret, ensure_ascii=False)[1:-1], json.dumps(secret)[1:-1]}:
                text = text.replace(form, REDACTED)
        json.loads(text)  # a secret spanning JSON syntax would break it; fail loudly rather than publish
        return text
