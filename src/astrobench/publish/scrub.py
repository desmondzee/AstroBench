"""Structural secret scrubbing for published transcripts and notes.

Secrets are found by context in the parsed JSON (sensitive keys, name/value pairs, flag-style argv lists
with the client named anywhere in them, header pairs), by pattern in strings (`key: value` to the end of
the line or the closing quote, `--flag value`, YAML/JSON/Python blocks under a sensitive key, quoted argv
lists written as text, `<password>` elements, DB-client `-p`, curl `-u`, URL credentials and parameters,
auth headers, PEM keys, long high-entropy runs, emails), and exactly (literal secrets from a file or the
environment). Structured data is scrubbed as data and serialised afterwards; strings that hold JSON are
parsed and scrubbed structurally too.

Order per string: lone surrogates replaced -> exact secrets replaced on the whole string -> embedded JSON
parsed and scrubbed structurally (up to MAX_JSON_IN_STRING) -> a safe cut to the pattern window (back to a
line break or whitespace, so nothing that straddles it keeps a visible head) -> pattern scrub -> the display
cap. Every pattern is linear in the input length. The scrubber never raises on odd input (any JSON type,
deep nesting, NaN, surrogates, huge strings): agent-produced content must not break the build.
Over-redaction is acceptable, since the output is for display only.

Known limitations, left to the exact-secret pass (`--redact-file`, WINDSURF_API_KEY, DEVIN_API_KEY):
unkeyed hex tokens (32 hex digits look like any hash), positional secrets in code (`login('...')`),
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
TRUNCATED = "…[truncated]"
MAX_DEPTH = 50
MIN_EXACT_SECRET = 8  # shorter literal secrets are too likely to hit ordinary text
SECRET_ENV_VARS = ("WINDSURF_API_KEY", "DEVIN_API_KEY")
MAX_JSON_IN_STRING = 1_000_000  # strings up to this size that hold JSON are parsed and scrubbed structurally
MAX_PATTERN_WINDOW = 1_000_000  # patterns never see more than this (Scrubber `window` can lower it)
CUT_BACKOFF = 4096  # a safe cut prefers a line break within this distance of the limit
MAX_NAME = 200  # longer list items are never treated as key names

SENSITIVE = (r"(?:api[_-]?key|token|secret|password|passwd|passphrase|(?<![a-z])pass(?![a-z])"
             r"|(?<=[_-])pwd(?![a-z])|(?-i:PASS(?:WORD|WD|PHRASE)?(?![A-Z]))"
             r"|(?<=[a-z])pass(?=\\*[\"']?[ \t]*[:=：＝]|$)|auth|credential|cookie"
             r"|session[_-]?id|private[_-]?key)")
_SENSITIVE = re.compile(SENSITIVE, re.IGNORECASE)
_SENSITIVE_NAME = re.compile(rf"^-{{0,2}}[\w.-]*{SENSITIVE}[\w.-]*[:=]?$", re.IGNORECASE)  # `--token`, `X-Api-Key`
_KEY_ARG = re.compile(r"^(-{0,2}[\w.-]*key[:=])(.+)$", re.IGNORECASE)  # `key=abc`, `--apikey=abc` as one argv item
_CURL_U = re.compile(r"-[A-Za-z]*u")  # curl's `-u`, alone or last in combined short flags (`-su`)
_DB_CLIENTS = frozenset({"mysql", "mysqldump", "mysqladmin", "mariadb", "psql", "pg_dump", "mongo", "mongosh",
                         "mongodump", "mongorestore"})
_HTTP_CLIENTS = frozenset({"curl", "wget", "http", "https"})

_SEP = r"[^\S\r\n]*[:=：＝][^\S\r\n]*"  # `:` or `=` (also full-width), never across a line break
# A value: quoted to its closing quote (backslash escapes allowed, also the `\"...\"` form of JSON inside a
# string), else everything to the end of the line.
_VALUE = r"""(?:\\*"(?!"")(?:\\.|[^"\\\r\n])*\\?"|'(?!'')(?:\\.|[^'\\\r\n])*'|[^\r\n]+)"""
_KEY_TAIL = re.compile(r"[\w.-]*")
_AFTER_KEY = re.compile(rf"(\\*[\"']?{_SEP})({_VALUE})")
# Between two quoted list items written as text: `', '`, `", "`, `\\", \\"`. An item's value then runs to its
# closing quote; elsewhere a flag's value is quoted, or a token.
_ITEM_SEP = r"""\\*["'][ \t]*,[ \t]*\\*["']"""
_FLAG_VALUE = r"""(?<=["'])(?:\\.|[^"'\\\r\n])+|"(?:\\.|[^"\\\r\n])*"?|'[^'\r\n]*'?"""
_AFTER_FLAG = re.compile(rf"""({_ITEM_SEP}(?!-)|[^\S\r\n]+(?!-))({_FLAG_VALUE}|\S+)""")
# A YAML key line: `  - "key": rest`. The rest decides whether the indented block under it is secret.
_YAML_KEY = re.compile(r"""[ \t]*(?:-[ \t]*)?\\*["']?([\w.-]{1,200})\\*["']?[ \t]*[:=](.*)""")
_COMMENT = re.compile(r"(?:^|[ \t])#")
_BLOCK_INDICATOR = re.compile(r"[|>][0-9+-]*|[\[{(]")
# `name: DB_PASSWORD` then `value: x` (JSON or YAML written as text)
_NV_TEXT = re.compile(rf"""(?<![\w.-])(?:name|key)\\*["']?[^\S\r\n]*[:=]\s*\\*["']?([\w.-]{{1,200}})\\*["']?"""
                      rf"""(?:[ \t]*[,;])?\s*(?:-[ \t]+)?\\*["']?value\\*["']?{_SEP}({_VALUE})""", re.IGNORECASE)
# A quoted item in text: `"x"`, `'x'` (Python repr), or `\\"x\\"` (JSON inside a JSON string).
_QUOTED = re.compile(r"""(?<!\\)\\+"((?:[^"\\\r\n]|\\+[^"\\\r\n])*)"""
                     r"""\\+"|(?<!\\)"((?:\\.|[^"\\\r\n])*)"|(?<!\\)'((?:\\.|[^'\\\r\n])*)'""")
_LIST_SEP = re.compile(r"\s*,\s*")
# `<password>x</password>` (never our own `<redacted-secret>` marker)
_XML = re.compile(rf"(<(?!redacted-)[\w.:-]*{SENSITIVE}[\w.:-]*>)([^<]*)(?=</)", re.IGNORECASE)
_TOKEN_STOP = re.compile(r"""[\s"'<>`\\]""")
_URL_PARAM = re.compile(r"""([?&;#])([\w.%-]+)=([^&#\s"'<>\\]*)""")
_PARAM_NAME = re.compile(r"key|sig|token|secret|pass|pwd|credential|auth|session", re.IGNORECASE)
# curl's `-u user:pass` (also `-su`, `--user=`, a quoted list item) and glued `-uuser:pass` / `-u"user:pass"`
_CURL_USER = re.compile(rf"""(?<![^\s"'\\])(-[A-Za-z]*u|--user)(=|{_ITEM_SEP}|[ \t]+)({_FLAG_VALUE}|\S+)""")
_CURL_USER_GLUED = re.compile(r"""(?<![^\s"'\\])(-u)()("(?:\\.|[^"\\\r\n])*"?|'[^'\r\n]*'?|[^\s"'\\:]+:\S*)""")
_DB_CMD = re.compile(r"(?<![\w.-])(?:mysql|mysqldump|mysqladmin|mariadb|psql|pg_dump|mongo|mongosh|mongodump"
                     r"|mongorestore)(?![\w.-])[^\r\n;|&]*", re.IGNORECASE)
_DB_PASS_FLAG = re.compile(rf"""(?<![^\s"'\\])(-p)({_ITEM_SEP}|[ \t]*)({_FLAG_VALUE}|[^\s"'\\-]\S*)""")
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
_WHITESPACE = " \t\r\n"


def clean(text: str) -> str:
    """Replace lone surrogates (which cannot be written as UTF-8) with `?`."""
    try:
        text.encode("utf-8")
        return text
    except UnicodeEncodeError:
        return text.encode("utf-8", "replace").decode("utf-8")


def cut_safely(text: str, limit: int, marker: str = " " + TRUNCATED) -> str:
    """`text` cut to at most `limit` chars (plus `marker`) without splitting a token: the cut goes back to the
    last line break within CUT_BACKOFF chars, else to the last whitespace, so whatever straddles the limit is
    dropped whole and never keeps a visible head. Text with no whitespace before the limit is dropped."""
    if len(text) <= limit:
        return text
    floor = max(0, limit - CUT_BACKOFF)
    cut = max(text.rfind("\n", floor, limit), text.rfind("\r", floor, limit))
    if cut < 0:
        cut = max(text.rfind(c, 0, limit) for c in _WHITESPACE)
    return text[:max(cut, 0)] + marker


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
    return item.rsplit("/", 1)[-1].lower() if isinstance(item, str) and len(item) <= MAX_NAME else ""


# --- argv-like sequences (structured lists, and quoted lists written as text) ---------------------------------

def _marks_next(item, program: str) -> bool:
    """True if the argv item after `item` is a secret."""
    if not isinstance(item, str) or len(item) > MAX_NAME:
        return False
    if _SENSITIVE_NAME.match(item):  # `--api-key`, `TOKEN=`, `X-Api-Key`
        return True
    if program in _DB_CLIENTS and item == "-p":
        return True
    return program in _HTTP_CLIENTS and (item == "--user" or _CURL_U.fullmatch(item) is not None)


def _glued_secret(item, program: str) -> str | None:
    """For an argv item that carries a secret after a flag or name, the part to keep (the secret becomes
    REDACTED after it): mysql's `-pPASS`, curl's `-uuser:pass` / `-suuser:pass` / `--user=user:pass`, and
    `key=value` / `--api-key=value`. None for any other item."""
    if not isinstance(item, str):
        return None
    if program in _DB_CLIENTS and len(item) > 2 and item.startswith("-p"):
        return "-p"
    if program in _HTTP_CLIENTS and ":" in item:
        if item.startswith("--user="):
            return "--user="
        flag = _CURL_U.match(item)
        if flag and len(item) > flag.end():
            return flag.group()
    key_arg = _KEY_ARG.match(item)
    return key_arg.group(1) if key_arg else None


def argv_redactions(items: list) -> list[str | None]:
    """Per argv item: None (an ordinary item), or the part to keep before REDACTED ("" for a whole-item
    secret). The client (mysql, curl, ...) may appear anywhere (`sudo`, `env`, `docker exec`, ...); the
    flags after it are read in its terms."""
    out, redact_next, program = [], False, ""
    for item in items:
        if redact_next:
            out.append("")
            redact_next = _marks_next(item, program)  # `--token --password x` redacts x as well
            continue
        name = _program(item)
        if name in _DB_CLIENTS or name in _HTTP_CLIENTS:
            program = name
        out.append(_glued_secret(item, program))
        redact_next = _marks_next(item, program)
    return out


# --- string patterns (each linear in the length of the text) ---------------------------------------------

def _opens_block(rest: str) -> bool:
    """True if the rest of a key line leaves its value to the lines below: nothing, a comment, a block scalar
    (`|`, `>-`), tags or anchors (`!!binary |`, `&pw`), or an unclosed bracket (`[`, `{`, `(`: pretty-printed
    JSON, Python)."""
    comment = _COMMENT.search(rest)
    words = [w for w in (rest[:comment.start()] if comment else rest).split() if w[0] not in "!&"]
    return not words or (len(words) == 1 and _BLOCK_INDICATOR.fullmatch(words[0]) is not None)


def _yaml_blocks(text: str) -> str:
    """Redact the lines indented under a sensitive key (`key:` or `key =`) whose value opens a block (see
    `_opens_block`), and `- item` lines at the key's indent. CRLF is handled."""
    lines, parent = text.split("\n"), None
    for i, line in enumerate(lines):
        body = line.rstrip("\r")
        stripped = body.lstrip(" \t")
        indent = len(body) - len(stripped)
        if parent is not None:
            if not stripped:
                continue  # blank lines keep the block open
            if indent > parent or (indent == parent and stripped.startswith("-")):
                lines[i] = body[:indent] + REDACTED + line[len(body):]
                continue
            parent = None
        key = _YAML_KEY.match(body)
        if key and _SENSITIVE.search(key.group(1)) and _opens_block(key.group(2)):
            parent = indent
    return "\n".join(lines)


def _url_userinfo(text: str) -> str:
    """`scheme://user:pass@host` -> `scheme://<redacted>@host` (also a bare `scheme://token@host`). The
    userinfo runs to the last `@` of the URL token, so a password may contain `@` or `/`."""
    starts, i = [], text.find("://")
    while i != -1:
        starts.append(i + 3)
        i = text.find("://", i + 3)
    out, last = [], 0
    for k, begin in enumerate(starts):
        if begin < last:
            continue
        limit = starts[k + 1] - 3 if k + 1 < len(starts) else len(text)
        stop = _TOKEN_STOP.search(text, begin, limit)
        end = stop.start() if stop else limit
        at = text.rfind("@", begin, end)
        if at <= begin:
            continue
        info = text[begin:at]
        path = min((p for p in (info.find("/"), info.find("?"), info.find("#")) if p != -1), default=-1)
        if path != -1 and ":" not in info[:path]:
            continue  # an `@` in the path or query, not credentials
        out += [text[last:begin], REDACTED]
        last = at
    return "".join(out) + text[last:] if out else text


def _url_param(m: re.Match) -> str:
    if m.group(3) and _PARAM_NAME.search(m.group(2)):
        return m.group(1) + m.group(2) + "=" + REDACTED
    return m.group(0)


def _curl_user(m: re.Match) -> str:
    return m.group(1) + m.group(2) + REDACTED if ":" in m.group(3) else m.group(0)


def _db_command(m: re.Match) -> str:
    return _DB_PASS_FLAG.sub(lambda f: f.group(1) + f.group(2) + REDACTED, m.group(0))


def _quoted_lists(text: str) -> str:
    """Quoted lists written as text (`["mysql", "-p", "x"]`, Python's `['curl', '-u', 'a:b']`, the
    `[\\"--token\\", \\"x\\"]` form inside a JSON string, a truncated JSON tool result) are read as argv."""
    edits, run = [], []

    def flush():
        if len(run) > 1:
            groups = [m.lastindex for m in run]
            for m, g, keep in zip(run, groups, argv_redactions([m.group(g) for m, g in zip(run, groups)])):
                if keep is not None:
                    edits.append((m.start(g), m.end(g), keep + REDACTED))
        run.clear()

    for m in _QUOTED.finditer(text):
        if run and not _LIST_SEP.fullmatch(text, run[-1].end(), m.start()):
            flush()
        run.append(m)
    flush()
    if not edits:
        return text
    out, last = [], 0
    for start, end, new in edits:
        out += [text[last:start], new]
        last = end
    return "".join(out) + text[last:]


def _xml(m: re.Match) -> str:
    return m.group(1) + REDACTED if m.group(2).strip() else m.group(0)


def _nv_text(m: re.Match) -> str:
    if not _SENSITIVE.search(m.group(1)):
        return m.group(0)
    return m.group(0)[:m.start(2) - m.start(0)] + REDACTED


def _keyed(text: str) -> str:
    """`<sensitive key><sep><value>` -> the value redacted (to its closing quote, else to the end of the
    line), and `--<sensitive flag> <value>` -> the value redacted. One forward scan: linear."""
    out, last, pos = [], 0, 0
    while True:
        hit = _SENSITIVE.search(text, pos)
        if hit is None:
            break
        key_end = _KEY_TAIL.match(text, hit.end()).end()
        after = _AFTER_KEY.match(text, key_end)
        if after is None:
            head = text[max(pos, hit.start() - MAX_NAME):hit.start()][::-1]
            word_head = _KEY_TAIL.match(head).group()
            if (word_head[-1:] if word_head else text[hit.start()]) == "-":
                after = _AFTER_FLAG.match(text, key_end)
        if after is not None:
            end = after.end()
            delim = after.group(2)[:3]
            if delim in ('"""', "'''"):  # a triple-quoted value (TOML, Python) runs to its closing quotes
                close = text.find(delim, after.start(2) + 3)
                end = max(end, close + 3 if close != -1 else len(text))
            out += [text[last:after.start(2)], REDACTED]
            last = pos = end
        else:
            pos = key_end
    return "".join(out) + text[last:] if out else text


def patterns(text: str) -> str:
    """Pattern scrub of one string (no exact pass, no JSON parsing, no cutting)."""
    if "\n" in text:
        text = _yaml_blocks(text)
    if "PRIVATE KEY-----" in text:
        text = _PEM.sub(REDACTED, text)
    if "Organization:" in text:
        text = _ORG_VALUE.sub(lambda m: m.group(1) + "<redacted>", text)
    text = _NV_TEXT.sub(_nv_text, text)  # before quoted lists, which would take `"DB_PASS", "value"` as argv
    if "'" in text or '"' in text:
        text = _quoted_lists(text)
    if "<" in text:
        text = _XML.sub(_xml, text)
    if "://" in text:
        text = _url_userinfo(text)  # before emails: `user:p!ss@host.com` must lose all of its userinfo
    if "@" in text or "%40" in text:
        text = _EMAIL.sub(REDACTED_EMAIL, text)
    text = scrub_secrets(text)  # the runner's Devin key, keyed and sk-/ws- token patterns
    text = _URL_PARAM.sub(_url_param, text)
    text = _CURL_USER.sub(_curl_user, text)
    text = _CURL_USER_GLUED.sub(_curl_user, text)
    text = _DB_CMD.sub(_db_command, text)
    text = _BEARER.sub(lambda m: m.group(1) + REDACTED, text)
    text = _BASIC.sub(lambda m: m.group(1) + REDACTED, text)
    text = _keyed(text)
    return _RUN.sub(lambda m: REDACTED if _is_secret_run(m.group(0)) else m.group(0), text)


class Scrubber:
    """Scrub (and optionally cap) every string, key and context-marked value of a JSON value.

    `cap` limits each output string. Patterns run on at most `window` characters of a string (default
    32 x cap, else MAX_PATTERN_WINDOW), cut safely; exact secrets and embedded JSON see the whole string.
    """

    def __init__(self, exact: list[str] | None = None, cap: int | None = None, window: int | None = None):
        self.exact = sorted(set(exact or ()), key=len, reverse=True)
        self.cap = cap
        self.window = window if window is not None else (32 * cap if cap else MAX_PATTERN_WINDOW)

    # --- strings ---

    def string(self, text, depth: int = 0) -> str:
        text = self.exact_pass(clean(text if isinstance(text, str) else str(text)))
        parsed = self._embedded_json(text, depth)
        if parsed is not None:
            text = parsed
        else:
            text = patterns(cut_safely(text, self.window))
        return self.capped(text)

    def exact_pass(self, text: str) -> str:
        """Every literal secret replaced."""
        for secret in self.exact:
            text = text.replace(secret, REDACTED)
        return text

    def capped(self, text: str) -> str:
        if self.cap is not None and len(text) > self.cap:
            return text[:self.cap - 1] + "…"
        return text

    def _embedded_json(self, text: str, depth: int) -> str | None:
        """A string that is itself a JSON object/array, scrubbed structurally and re-serialised."""
        if len(text) > MAX_JSON_IN_STRING:
            return None
        stripped = text.strip()
        if not stripped or stripped[0] not in "{[":
            return None
        try:
            data = json.loads(stripped)
        except (ValueError, RecursionError):
            return None
        if not isinstance(data, (dict, list)):
            return None
        return json.dumps(self.value(data, depth + 1), ensure_ascii=False)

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
        """An argv-like list (see `argv_redactions`). The kept part before a secret is scrubbed too:
        `sk-..._key=v` must lose the token in its name."""
        return [self.value(item, depth) if keep is None else self.string(keep, depth) + REDACTED
                for item, keep in zip(items, argv_redactions(items))]

    # --- serialised output ---

    def serialised(self, text: str) -> str:
        """Final pass over serialised JSON: replace every exact secret (raw or JSON-escaped) literally."""
        for secret in self.exact:
            for form in {secret, json.dumps(secret, ensure_ascii=False)[1:-1], json.dumps(secret)[1:-1]}:
                text = text.replace(form, REDACTED)
        json.loads(text)  # a secret spanning JSON syntax would break it; fail loudly rather than publish
        return text
