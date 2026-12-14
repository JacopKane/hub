"""The line that names a Python older than the one hub needs.

A hook that fails only logs its error, so on an old Python hub would do nothing
and nobody would know why. hub says this line when a chat's start fails, when a
step fails, and in the doctor. A chat start that works says nothing about it.
"""
import sys

NEEDED = (3, 11)  # the README's Install section names the same version


def line():
    """The line for the user, or "" on a Python that is new enough."""
    if sys.version_info >= NEEDED:
        return ""
    needed, found = (".".join(map(str, version)) for version in (NEEDED, sys.version_info[:3]))
    return (f"hub needs Python {needed} or newer, and python3 here is {found} ({sys.executable}), so hub or some "
            "of its parts may not work. Install a newer Python, put it first on PATH, then start a new chat.")
