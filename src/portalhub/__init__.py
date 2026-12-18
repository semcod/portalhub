"""Portalhub: local portal and willmux VM observation/control hub."""

from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

try:
    __version__ = version("portalhub")
except PackageNotFoundError:
    __version__ = (Path(__file__).resolve().parents[2] / "VERSION").read_text(encoding="utf-8").strip()
