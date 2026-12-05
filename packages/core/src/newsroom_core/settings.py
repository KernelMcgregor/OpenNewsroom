"""Settings saved in the home folder (ADR 0037): the API keys and model choice a person sets on
the desk's Settings page or with `newsroom settings`, kept in `<home>/settings.env`.

The file is private (mode 0600, written atomically, never world-readable even for a moment) and
holds KEY=VALUE lines for a fixed list of known settings only. `apply_settings` reads it into
os.environ, where the engine already looks for every one of them, but a variable set in the
real environment always wins over the file: the file only fills in what the environment leaves
unset (or blank). `open_home` calls it, so every command, sweep and the desk API use the saved
settings.

Secrets never leave this module whole for display: `hint` shows at most their last four
characters.
"""

import os
import re
import shutil
import tempfile
import urllib.parse
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

SETTINGS_FILE = "settings.env"
MAX_VALUE = 2048  # longer than any key or URL we expect; keeps the file and the page sane
MIN_WEBHOOK_SECRET = 16  # what the webhook publisher needs (ADR 0020)
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
# A model name reaches `claude --model <name>` and LiteLLM: letters, digits and . _ : / @ -, and
# never starting with "-", so a saved name can't become a command-line option.
_MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@-]*")
_MODEL_KEYS = ("NEWSROOM_SMALL_MODEL", "NEWSROOM_STRONG_MODEL", "NEWSROOM_EMBEDDING_MODEL")
_HEADER = (
    "# The newsroom's saved settings (ADR 0037), written by the desk's Settings page and\n"
    "# `newsroom settings`. Private: keep it to yourself, never commit or share it. A variable\n"
    "# set in the environment wins over this file.\n"
)

Kind = Literal["text", "secret", "choice", "url"]
GroupId = Literal["model", "sources", "publishing", "memory"]
Source = Literal["saved", "environment"]


class SettingsError(ValueError):
    """A setting that can't be saved: an unknown key or a value that doesn't check out."""


@dataclass(frozen=True)
class Option:
    value: str
    label: str


@dataclass(frozen=True)
class Setting:
    key: str
    label: str
    help: str
    kind: Kind = "text"
    options: tuple[Option, ...] = ()

    @property
    def secret(self) -> bool:
        return self.kind == "secret"


@dataclass(frozen=True)
class Group:
    id: GroupId
    label: str
    fields: tuple[Setting, ...]


BACKENDS = (
    Option("claude_code", "Claude Code (your login)"),
    Option("litellm", "An API key"),
)

GROUPS: tuple[Group, ...] = (
    Group("model", "Model", (
        Setting("NEWSROOM_MODEL_BACKEND", "Model access",
                "Claude Code runs on your own login, no key needed; an API key bills your "
                "provider account.", "choice", BACKENDS),
        Setting("NEWSROOM_SMALL_MODEL", "Small model",
                "Scout and desk editor. With Claude Code: haiku unless you name another; with "
                "an API key, e.g. anthropic/claude-haiku-4-5."),
        Setting("NEWSROOM_STRONG_MODEL", "Strong model",
                "Writer and verifier. With Claude Code: sonnet unless you name another; with an "
                "API key, e.g. anthropic/claude-sonnet-5."),
        Setting("ANTHROPIC_API_KEY", "Anthropic API key",
                "Only with an API key. Any one provider is enough.", "secret"),
        Setting("OPENAI_API_KEY", "OpenAI API key",
                "Only with an API key. Any one provider is enough.", "secret"),
    )),
    Group("sources", "Sources", (
        Setting("X_BEARER_TOKEN", "X bearer token",
                "Reads the beat's watchlist on X. Pay per use, inside each beat's daily budget.",
                "secret"),
        Setting("TAVILY_API_KEY", "Tavily API key",
                "Web search on full sweeps, inside each beat's daily search budget.", "secret"),
    )),
    Group("publishing", "Publishing", (
        Setting("NEWSROOM_SITE_URL", "Site address",
                "The published site's base URL, so links to stories are absolute.", "url"),
        Setting("X_API_KEY", "X API key",
                "Posting threads: the account's OAuth 1.0a keys, with read and write "
                "permission.", "secret"),
        Setting("X_API_SECRET", "X API secret", "Posting threads, with the API key.", "secret"),
        Setting("X_ACCESS_TOKEN", "X access token",
                "Posting threads: the account's access token.", "secret"),
        Setting("X_ACCESS_SECRET", "X access secret",
                "Posting threads, with the access token.", "secret"),
        # Secret too: webhook URLs often carry a token (ADR 0020). Shown as scheme://host/… only.
        Setting("WEBHOOK_URL", "Webhook address",
                "Approved stories are POSTed here as signed JSON. https only.", "secret"),
        Setting("WEBHOOK_SECRET", "Webhook secret",
                f"Signs each delivery. At least {MIN_WEBHOOK_SECRET} characters.", "secret"),
    )),
    Group("memory", "Memory", (
        Setting("NEWSROOM_EMBEDDING_MODEL", "Embedding model",
                "Optional: meaning search in memory, through LiteLLM, e.g. "
                "ollama/nomic-embed-text (local) or openai/text-embedding-3-small (needs its key "
                "in the environment). Empty: off, and keyword search works as ever."),
        Setting("NEWSROOM_UNCITED_X_MONTHS", "Trim uncited X posts after",
                "Optional, in months (1 to 120): an X post nothing used loses its text after "
                "this long, keeping its link and date. Empty: everything is kept."),
    )),
)  # fmt: skip

KNOWN: dict[str, Setting] = {f.key: f for g in GROUPS for f in g.fields}

# A database connection's secret (ADR 0068): its password, or its whole connection URL, saved in
# the same private file under a key made from the connection's name. Never shown on the Settings
# page and never put in os.environ, where a model's subprocess could read it.
CONNECTION_NAME = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_DATABASE_SECRET = re.compile(r"^NEWSROOM_DB_[A-Z][A-Z0-9_]{0,39}_(PASSWORD|URL)$")
SecretKind = Literal["password", "url"]

# What apply_settings or save_settings put into os.environ, per key: a key whose value there is
# anything else came from the real environment, which wins.
_from_file: dict[str, str] = {}


@dataclass(frozen=True)
class Current:
    """One setting as it stands: its effective value and where it comes from."""

    key: str
    value: str | None
    source: Source | None


def settings_path(root: Path) -> Path:
    return root / SETTINGS_FILE


def read_settings(root: Path) -> dict[str, str]:
    """The saved settings: known keys only, comments, blank and malformed lines skipped."""
    path = settings_path(root)
    try:
        text = path.read_text("utf-8")
    except FileNotFoundError:
        return {}
    saved: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#") or "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        if (key in KNOWN or _DATABASE_SECRET.match(key)) and value:
            saved[key] = value
    return saved


def check(key: str, value: str) -> str:
    """The value as it would be saved (trimmed; "" clears), or SettingsError saying why not."""
    setting = KNOWN.get(key)
    if setting is None:
        raise SettingsError(f"{key} is not a setting the newsroom saves")
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()  # pasted with quotes around it
    if not value:
        return ""
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise SettingsError(f"{setting.label} must be one line of plain text")
    if len(value) > MAX_VALUE:
        raise SettingsError(f"{setting.label} is too long (at most {MAX_VALUE} characters)")
    if setting.kind == "choice" and value not in {o.value for o in setting.options}:
        names = " or ".join(o.value for o in setting.options)
        raise SettingsError(f"{setting.label} must be {names}")
    if key == "WEBHOOK_URL":
        parts = urllib.parse.urlsplit(value)
        local = parts.scheme == "http" and parts.hostname in _LOCAL_HOSTS
        if not (parts.scheme == "https" and parts.hostname) and not local:
            raise SettingsError(
                f"{setting.label} must be an https:// URL (http only for localhost)"
            )
    elif setting.kind == "url":
        parts = urllib.parse.urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise SettingsError(f"{setting.label} must be an http:// or https:// URL")
    if key in _MODEL_KEYS and not _MODEL_NAME.fullmatch(value):
        raise SettingsError(
            f"{setting.label} must be a model name: letters, digits and . _ : / @ - only"
        )
    if key == "NEWSROOM_UNCITED_X_MONTHS" and not (value.isdecimal() and 1 <= int(value) <= 120):
        raise SettingsError(f"{setting.label} must be a whole number of months, 1 to 120")
    if key == "WEBHOOK_SECRET" and len(value) < MIN_WEBHOOK_SECRET:
        raise SettingsError(f"{setting.label} must be at least {MIN_WEBHOOK_SECRET} characters")
    return value


def _environment_owns(key: str) -> bool:
    """Set (non-blank) in the environment by something other than our file."""
    value = os.environ.get(key)
    return bool(value) and _from_file.get(key) != value


def source(root: Path, key: str) -> Source | None:
    if _environment_owns(key):
        return "environment"
    return "saved" if key in read_settings(root) else None


def current(root: Path) -> list[Current]:
    """Every known setting, in order, with its effective value and where it comes from."""
    saved = read_settings(root)
    rows = []
    for key in KNOWN:
        if _environment_owns(key):
            rows.append(Current(key, os.environ[key], "environment"))
        elif key in saved:
            rows.append(Current(key, saved[key], "saved"))
        else:
            rows.append(Current(key, None, None))
    return rows


def hint(value: str, key: str | None = None) -> str | None:
    """What a page may show of a secret: its last four characters, if it's long enough that
    those give little away; else nothing. A webhook URL shows only where it goes."""
    if key == "WEBHOOK_URL":
        parts = urllib.parse.urlsplit(value)
        return f"{parts.scheme}://{parts.hostname}/…" if parts.hostname else None
    return f"•••• {value[-4:]}" if len(value) >= 8 else None


def redact(text: str) -> str:
    """`text` with every secret setting's value in use replaced by its hint, for an error
    message that might repeat one (a provider's error can quote the key it was given)."""
    for setting in KNOWN.values():
        value = os.environ.get(setting.key, "")
        if setting.secret and len(value) >= 8:  # shorter ones would mangle ordinary words
            text = text.replace(value, hint(value, setting.key) or "••••")
    return text


def apply_settings(root: Path) -> None:
    """Load the home's saved settings into os.environ for keys the environment leaves unset,
    and drop any an earlier home's file put there that this one doesn't have."""
    saved = {k: v for k, v in read_settings(root).items() if k in KNOWN}  # never a DB secret
    for key in list(_from_file):
        if key not in saved and os.environ.get(key) == _from_file[key]:
            del os.environ[key]
            del _from_file[key]
    for key, value in saved.items():
        if not _environment_owns(key):
            os.environ[key] = value
            _from_file[key] = value


def save_settings(root: Path, changes: Mapping[str, str]) -> dict[str, str]:
    """Check every change first (nothing is written if one fails), then write the file
    atomically with mode 0600 and update os.environ for keys the environment doesn't own.
    An empty value clears its key. Returns the saved settings. A database connection's secret
    isn't a setting here: only the connections code changes one (`newsroom connect`, the
    desk's /api/connections), after its own checks."""
    return _save(root, {key: check(key, value) for key, value in changes.items()})


def _save(root: Path, checked: Mapping[str, str]) -> dict[str, str]:
    owned = {key for key in checked if _environment_owns(key)}
    saved = read_settings(root)
    for key, value in checked.items():
        if value:
            saved[key] = value
        else:
            saved.pop(key, None)
    _write(settings_path(root), saved)
    for key, value in checked.items():
        if key in owned or key not in KNOWN:  # a database secret stays out of os.environ
            continue
        if value:
            os.environ[key] = value
            _from_file[key] = value
        else:
            os.environ.pop(key, None)
            _from_file.pop(key, None)
    return saved


def _write(path: Path, saved: Mapping[str, str]) -> None:
    """A temp file beside the target, created 0600 (mkstemp), then renamed over it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    keys = [key for key in KNOWN if key in saved]
    keys += sorted(key for key in saved if _DATABASE_SECRET.match(key))
    lines = [f"{key}={saved[key]}\n" for key in keys]
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".settings.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(_HEADER + "".join(lines))
            out.flush()
            os.fsync(out.fileno())
        os.chmod(temp, 0o600)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def database_secret_key(name: str, kind: SecretKind) -> str:
    if not CONNECTION_NAME.match(name):
        raise SettingsError(f"{name!r} isn't a connection name: a-z, 0-9 and _, starting "
                            "with a letter, at most 40")  # fmt: skip
    return f"NEWSROOM_DB_{name.upper()}_{kind.upper()}"


def database_secret(root: Path, name: str, kind: SecretKind) -> str | None:
    """A connection's saved password or URL; set in the real environment, that wins."""
    key = database_secret_key(name, kind)
    return os.environ.get(key) or read_settings(root).get(key)


def save_database_secrets(root: Path, name: str, secrets: Mapping[SecretKind, str]) -> None:
    """Save a connection's password and URL ("" clears one) in the private settings.env, in one
    write. Only `newsroom_core.connections` calls this, after checking the connection."""
    _save(root, {database_secret_key(name, kind): _secret_value(value)
                 for kind, value in secrets.items()})  # fmt: skip


def saved_database_secret(root: Path, name: str, kind: SecretKind) -> str | None:
    """Only what settings.env holds, never the environment's: what a re-save may keep."""
    return read_settings(root).get(database_secret_key(name, kind))


def database_secret_from_environment(name: str, kind: SecretKind) -> bool:
    """Whether the real environment sets this secret, and so wins over the saved one."""
    return bool(os.environ.get(database_secret_key(name, kind)))


def redact_database(root: Path, text: str) -> str:
    """`text` with every database secret taken out, saved or from the environment, for an error
    that might repeat one."""
    secrets = [v for k, v in read_settings(root).items() if _DATABASE_SECRET.match(k)]
    secrets += [v for k, v in os.environ.items() if _DATABASE_SECRET.match(k)]
    for value in list(secrets):  # a URL's password, as written and decoded, alone too
        try:
            password = urllib.parse.urlsplit(value).password
        except ValueError:
            password = None
        if password:
            secrets += [password, urllib.parse.unquote(password)]
    for value in sorted(secrets, key=len, reverse=True):
        if len(value) >= 4:
            text = text.replace(value, "••••")
    return text


def _secret_value(value: str) -> str:
    """A password or URL as given, never trimmed: one that starts or ends with a space would be
    changed by the file's format, so it's refused with the reason rather than altered."""
    if value != value.strip():
        raise SettingsError("the password starts or ends with a space, which settings.env can't "
                            "keep; set it as an environment variable instead")  # fmt: skip
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise SettingsError("the password or URL must be one line of plain text")
    if len(value) > MAX_VALUE:
        raise SettingsError(f"the password or URL is too long (at most {MAX_VALUE} characters)")
    return value


@dataclass(frozen=True)
class ClaudeCode:
    installed: bool
    path: str | None


def claude_code() -> ClaudeCode:
    """Is the Claude Code CLI on PATH (the claude_code backend runs `claude -p`)?"""
    path = shutil.which("claude")
    return ClaudeCode(path is not None, path)
