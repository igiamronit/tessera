"""Whack-a-mole is installed with Tessera (tessera/apps.py): a hidden desktop entry and its icon.

Kept so ``python3 -m whackamole --install`` still works."""

from __future__ import annotations


def install() -> None:
    from tessera import apps
    for p in apps.install():
        print("  ", p)


def uninstall() -> None:
    from tessera import apps
    apps.uninstall()
