"""The line check: a line that may hold a key, a code, a card number or a bank account stays only in the file.

The six-digit rule is the date watch's (sources/digest.py) and the card check is the replies part's Luhn check, so
each rule has one copy. hub's lib had no token shapes, so the known key prefixes live here.
"""
import re

from .. import replies
from ..sources import digest

TOKEN_SHAPE = re.compile(
    r"\bsk-(?:ant-)?[A-Za-z0-9_-]{20,}|\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{20,}"
    r"|\bxox[abprs]-[A-Za-z0-9-]{10,}|\bAKIA[0-9A-Z]{16}\b|\bAIza[0-9A-Za-z_-]{35}|\bglpat-[A-Za-z0-9_-]{20,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----")
IBAN_SHAPE = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b")


def is_iban(found):
    """Whether the text passes the IBAN check: moved by four, letters as numbers, then 1 left over after 97."""
    compact = found.replace(" ", "")
    moved = compact[4:] + compact[:4]
    return int("".join(str(int(character, 36)) for character in moved)) % 97 == 1


def holds_back(line):
    """Whether the line stays only in the file."""
    return bool(TOKEN_SHAPE.search(line) or digest.SIX_DIGITS.search(line) or replies.has_card(line)
                or any(is_iban(found.group()) for found in IBAN_SHAPE.finditer(line)))
