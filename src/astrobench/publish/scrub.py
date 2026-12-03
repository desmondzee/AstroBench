"""Structural secret scrubbing for published transcripts and notes.

Secrets are found by context in the parsed JSON (sensitive keys, name/value pairs, flag-style lists,
header pairs), by pattern in strings (`key: value` to end of line or closing quote, auth headers, URL
credentials, PEM keys, long high-entropy runs, emails), and exactly (literal secrets from a file or the
environment). Structured data is scrubbed as data and serialised afterwards; strings that hold JSON are
parsed and scrubbed structurally too. The scrubber never raises on odd input (any JSON type, deep
nesting, NaN, huge strings): agent-produced content must not break the build. Over-redaction is
acceptable, since the output is for display only.

Known limitations, left to the exact-secret pass (`--redact-file`, WINDSURF_API_KEY, DEVIN_API_KEY):
unkeyed hex tokens (32 hex digits look like any hash), positional secrets in code (`login('...')`), and
encoded or wrapped secrets (URL-encoded, base64 of `user:pass`), and a short secret used as a dict key.
"""
import json
import math
import os
import re
from pathlib import Path

from astrobench.runner.collect import REDACTED as REDACTED_EMAIL
from astrobench.runner.collect import REDACTED_SECRET, scrub_secrets

REDACTED = REDACTED_SECRET
TOO_DEEP = "<truncated: too deep>"
MAX_DEPTH = 50
MIN_EXACT_SECRET = 8  # shorter literal secrets are too likely to hit ordinary text
SECRET_ENV_VARS = ("WINDSURF_API_KEY", "DEVIN_API_KEY")
MAX_JSON_IN_STRING = 100_000
MAX_NAME = 200  # longer list items / lines are never treated as key names (keeps those regexes linear)  # strings up to this size that hold JSON are parsed and scrubbed structurally

SENSITIVE = (r"(?:api[_-]?key|token|secret|password|passwd|(?<![a-z])pass(?![a-z])|auth|credential|cookie"
             r"|session[_-]?id|private[_-]?key)")
_SENSITIVE = re.compile(SENSITIVE, re.IGNORECASE)
_SENSITIVE_NAME = re.compile(rf"^-{{0,2}}[\w.-]*{SENSITIVE}[\w.-]*[:=]?$", re.IGNORECASE)  # `--token`, `X-Api-Key`
_KEY_ARG = re.compile(r"^(-{0,2}[\w.-]*key[:=])(.+)$", re.IGNORECASE)  # `key=abc`, `--apikey=abc` as one argv item
_DB_CLIENTS = frozenset({"mysql", "mysqldump", "mysqladmin", "mariadb", "psql", "pg_dump", "mongo", "mongosh",
                         "mongodump", "mongorestore"})
_HTTP_CLIENTS = frozenset({"curl", "wget", "http", "https"})

_SEP = r"[ \t]*[:=：＝][ \t]*"  # `:` or `=` (also full-width), never across a line break
# A value: escaped-quoted or quoted to its closing quote, else everything to the end of the line.
_VALUE = r"""(?:\\"[^\n]*?\\"|"[^"\n]*"|'[^'\n]*'|[^\n]+)"""
_KEYED = re.compile(rf"({SENSITIVE}[\w.-]{{0,40}}(?:\\?[\"'])?{_SEP}){_VALUE}", re.IGNORECASE)
# A YAML-style parent (`credentials:` alone on its line): the indented block under it is secret.
_YAML_PARENT = re.compile(rf"^[ \t]*-?[ \t]*[\w.-]*{SENSITIVE}[\w.-]*[ \t]*:[ \t]*$", re.IGNORECASE)
_URL_USERINFO = re.compile(r"\b([a-z][a-z0-9+.-]*://[^/\s:@]+:)[^/\s@]+@", re.IGNORECASE)
_URL_PARAM = re.compile(r"([?&;][\w.-]*(?:key|sig|signature|token|secret|password|pass|credential|auth)[\w.-]*=)"
                        r"[^&#\s\"']+", re.IGNORECASE)
_CURL_USER = re.compile(r"(?<!\S)(-u|--user)([ \t]+)\S+:\S+")
_PEM = re.compile(r"-----BEGIN[^\n-]*PRIVATE KEY-----.*?(?:-----END[^\n-]*PRIVATE KEY-----|\Z)", re.DOTALL)
_BEARER = re.compile(r"\b(bearer\s+)[A-Za-z0-9_\-./+=~:]+", re.IGNORECASE)
_BASIC = re.compile(r"\b(Basic\s+)(?=[A-Za-z0-9+/=]*[0-9+/=])[A-Za-z0-9+/=]{8,}")
# collect.EMAIL_RE, anchored at the start of a run so it stays linear on long unbroken strings.
_EMAIL = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+(?:@|%40)[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*"
                    r"\.[A-Za-z]{2,}", re.IGNORECASE)
_ORG_VALUE = re.compile(r"(Organization:[ \t]*)[^\"\\\r\n]+")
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


def _program(item) -> str:
    return item.rsplit("/", 1)[-1].lower() if isinstance(item, str) else ""


class Scrubber:
    """Scrub (and optionally cap) every string, key and context-marked value of a JSON value.

    `cap` limits each output string. Patterns run on at most `window` characters of a string (default
    4 x cap), so a huge string costs no more than a long one.
    """

    def __init__(self, exact: list[str] | None = None, cap: int | None = None, window: int | None = None):
        self.exact = sorted(set(exact or ()), key=len, reverse=True)
        self.cap = cap
        self.window = window if window is not None else (4 * cap if cap else None)

    # --- strings ---

    def string(self, text: str, depth: int = 0) -> str:
        text = str(text)
        if self.window is not None and len(text) > self.window:
            text = text[:self.window]
        for secret in self.exact:
            text = text.replace(secret, REDACTED)
        parsed = self._embedded_json(text, depth)
        if parsed is not None:
            text = parsed
        else:
            text = self._patterns(text)
        if self.cap is not None and len(text) > self.cap:
            text = text[:self.cap - 1] + "…"
        return text

    def _embedded_json(self, text: str, depth: int) -> str | None:
        """A string that is itself a JSON object/array, scrubbed structurally and re-serialised."""
        stripped = text.strip()
        if not stripped or stripped[0] not in "{[" or len(stripped) > MAX_JSON_IN_STRING:
            return None
        try:
            data = json.loads(stripped)
        except (ValueError, RecursionError):
            return None
        if not isinstance(data, (dict, list)):
            return None
        return json.dumps(self.value(data, depth + 1), ensure_ascii=False)

    @staticmethod
    def _yaml_blocks(text: str) -> str:
        """Redact the lines indented under a sensitive YAML-style parent key (and `- item` lines under it)."""
        lines, parent = text.split("\n"), None
        for i, line in enumerate(lines):
            stripped = line.lstrip()
            indent = len(line) - len(stripped)
            if parent is not None:
                if not stripped:
                    continue  # blank lines keep the block open
                if indent > parent or (indent == parent and stripped.startswith("- ")):
                    lines[i] = line[:indent] + REDACTED
                    continue
                parent = None
            if len(line) <= MAX_NAME and _YAML_PARENT.match(line):
                parent = indent
        return "\n".join(lines)

    @classmethod
    def _patterns(cls, text: str) -> str:
        if "\n" in text and ":" in text:
            text = cls._yaml_blocks(text)
        if "PRIVATE KEY-----" in text:
            text = _PEM.sub(REDACTED, text)
        if "Organization:" in text:
            text = _ORG_VALUE.sub(lambda m: m.group(1) + "<redacted>", text)
        if "@" in text or "%40" in text:
            text = _EMAIL.sub(REDACTED_EMAIL, text)
        text = scrub_secrets(text)  # the runner's Devin key, keyed and sk-/ws- token patterns
        if "://" in text:
            text = _URL_USERINFO.sub(lambda m: m.group(1) + REDACTED + "@", text)
        text = _URL_PARAM.sub(lambda m: m.group(1) + REDACTED, text)
        text = _CURL_USER.sub(lambda m: m.group(1) + m.group(2) + REDACTED, text)
        text = _BEARER.sub(lambda m: m.group(1) + REDACTED, text)
        text = _BASIC.sub(lambda m: m.group(1) + REDACTED, text)
        text = _KEYED.sub(lambda m: m.group(1) + REDACTED, text)
        return _RUN.sub(lambda m: REDACTED if _is_secret_run(m.group(0)) else m.group(0), text)

    # --- structures ---

    def value(self, value, depth: int = 0):
        if isinstance(value, str):
            return self.string(value, depth)
        if isinstance(value, bool) or value is None or isinstance(value, int):
            return value
        if isinstance(value, float):
            return value if math.isfinite(value) else None  # NaN/Inf are not JSON
        if depth >= MAX_DEPTH:
            return TOO_DEEP
        if isinstance(value, (list, tuple)):
            return self._list(list(value), depth + 1)
        if isinstance(value, dict):
            return self._dict(value, depth + 1)
        return self.string(str(value), depth)

    def _dict(self, d: dict, depth: int) -> dict:
        # {"name": "WINDSURF_API_KEY", "value": "..."}: the sibling value is the secret.
        pair = any(str(k).lower() in ("name", "key") and isinstance(v, str) and _SENSITIVE.search(v)
                   for k, v in d.items())
        out = {}
        for key, val in d.items():
            name = str(key)
            secret = _SENSITIVE.search(name) or (pair and name.lower() == "value")
            out[self.string(name, depth)] = REDACTED if secret else self.value(val, depth)
        return out

    def _list(self, items: list, depth: int) -> list:
        program = _program(items[0]) if items else ""
        out, redact_next = [], False
        for item in items:
            if redact_next:
                out.append(REDACTED)
                redact_next = self._marks_next(item, program)  # `--token --password x` redacts x as well
                continue
            if isinstance(item, str) and program in _DB_CLIENTS and len(item) > 2 and item.startswith("-p"):
                out.append("-p" + REDACTED)  # mysql's glued -pPASSWORD
                continue
            key_arg = _KEY_ARG.match(item) if isinstance(item, str) else None
            out.append(key_arg.group(1) + REDACTED if key_arg else self.value(item, depth))
            redact_next = self._marks_next(item, program)
        return out

    @staticmethod
    def _marks_next(item, program: str) -> bool:
        """True if the list element after `item` is a secret."""
        if not isinstance(item, str):
            return False
        if len(item) <= MAX_NAME and _SENSITIVE_NAME.match(item):  # `--api-key`, `TOKEN=`, `X-Api-Key`
            return True
        if program in _DB_CLIENTS and item == "-p":
            return True
        return program in _HTTP_CLIENTS and item in ("-u", "--user")

    # --- serialised output ---

    def serialised(self, text: str) -> str:
        """Final pass over serialised JSON: replace every exact secret (raw or JSON-escaped) literally."""
        for secret in self.exact:
            for form in {secret, json.dumps(secret, ensure_ascii=False)[1:-1], json.dumps(secret)[1:-1]}:
                text = text.replace(form, REDACTED)
        json.loads(text)  # a secret spanning JSON syntax would break it; fail loudly rather than publish
        return text
