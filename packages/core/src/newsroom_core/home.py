"""A newsroom's home folder: its database (stories live there, ADR 0033), the markdown exports
of live stories and the published site, in one place so every command uses the same ones
(ADR 0010)."""

import os
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Engine

from newsroom_core.settings import apply_settings
from newsroom_memory.db import create_engine, migrate

DEFAULT_HOME = "newsroom-data"


@dataclass(frozen=True)
class Home:
    root: Path
    engine: Engine

    @property
    def stories(self) -> Path:
        return self.root / "stories"

    @property
    def site(self) -> Path:
        return self.root / "site"


def home_root(root: Path | None = None) -> Path:
    """The home folder's path (argument, else NEWSROOM_HOME, else ./newsroom-data), created."""
    root = (root or Path(os.environ.get("NEWSROOM_HOME", DEFAULT_HOME))).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def open_home(root: Path | None = None) -> Home:
    """The home folder (argument, else NEWSROOM_HOME, else ./newsroom-data), migrated.
    DATABASE_URL, when set, puts the database elsewhere (e.g. Postgres). The home's saved
    settings (settings.env, ADR 0037) are loaded into the environment, where it leaves them
    unset, so every command, sweep and the desk API use them."""
    root = home_root(root)
    apply_settings(root)
    engine = create_engine(os.environ.get("DATABASE_URL") or f"sqlite:///{root / 'newsroom.db'}")
    migrate(engine)
    return Home(root, engine)
