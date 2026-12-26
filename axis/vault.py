"""Locate the private data folder and refuse to use it when it is exposed."""

import os
import stat
from pathlib import Path

ENV_VAR = "AXIS_DATA_DIR"


class VaultError(RuntimeError):
    """The private folder is missing or not safe to use."""


def open_vault() -> Path:
    """Return the vault path, or raise if unset, missing, inside a git repo or shared."""
    raw = os.environ.get(ENV_VAR)
    if not raw:
        raise VaultError(f"{ENV_VAR} is not set")
    path = Path(raw).expanduser().resolve()
    if not path.is_dir():
        raise VaultError(f"{ENV_VAR} is not a folder")
    for folder in (path, *path.parents):
        if (folder / ".git").exists():
            raise VaultError("the vault is inside a git repo")
    info = path.stat()
    if info.st_uid != os.getuid():
        raise VaultError("the vault belongs to another user")
    if stat.S_IMODE(info.st_mode) & 0o077:
        raise VaultError("the vault is open to other users; run chmod 700 on it")
    return path
