"""Whether the user's newest message names a step that runs out of time, such as a payment session that signs out
soon, a sign-in code that expires in 2 minutes or a checkout slot that ends in 10 minutes.

Plain word lists decide, never a model. A message counts only when it names a thing that can expire and a live time
phrase, so "expires" on its own, as in "the token count expires from the context", never counts. A clock time counts,
as in "by 21:50" or "at 9 run the payment", but a count does not, as in "the checkout page breaks at 3 places". A form
the lists miss is left to the model, since the routing check's own line says to take such a step first.
"""
import re

PHRASE_CHARS = 60  # of the time phrase kept in the record and shown in the reminder

# The things that expire while the user waits. A bare "code" is left out, since source code is far more common.
THING = re.compile(
    r"\b(?:bank(?:ing)?|payments?|checkout|card|transfer|sign[- ]?ins?|log[- ]?ins?|logged\s+in|sessions?"
    r"|(?:verification|one[- ]time|confirmation|security|sms|text|login|sign[- ]?in|access|2fa)\s+codes?|otp|2fa|tan"
    r"|slots?|bookings?|reservations?|appointments?|delivery|deliveries|tickets?)\b", re.I)
ENDING = (r"(?:expires?|expiring|ends|ending|closes|closing|times?\s+out|signs?\s+(?:me\s+|us\s+)?out"
          r"|logs?\s+(?:me\s+|us\s+)?out|kicks?\s+(?:me\s+|us\s+)?out|runs\s+out|locks|is\s+valid|stays\s+valid)")
AMOUNT = r"(?:\d+|a|one|two|three|four|five|ten|fifteen|twenty|thirty|a\s+few|few)"
UNIT = r"(?:seconds?|secs?|minutes?|mins?)"
HOUR = r"(?:[01]?\d|2[0-3])"
# A bare hour counts unless a decimal, a percent or a counted word follows, as in "at 3 places" or "by 5 minutes".
BARE_HOUR = rf"{HOUR}(?![.:,]\d)(?!\s*%)(?!\s+(?:\w+s|point|place|step|item|page|line|percent|time)\b)\b"
CLOCK = rf"\b(?:at|by|until)\s+(?:{HOUR}:[0-5]\d|{HOUR}\s*(?:am|pm|o'?clock)|{BARE_HOUR})\b"
LIVE = re.compile("|".join((
    rf"\b{ENDING}\s+(?:in|within)\s+(?:about\s+|only\s+|just\s+)?{AMOUNT}\s*{UNIT}\b",
    rf"\b{ENDING}\s+soon\b",
    r"\bbefore\s+(?:\S+\s+){0,3}?(?:signs?|logs?|times?|kicks?)\s+(?:me\s+|us\s+)?out\b",
    r"\b(?:about|going)\s+to\s+(?:expire|end|close|time\s+out|sign\s+(?:me\s+|us\s+)?out|log\s+(?:me\s+|us\s+)?out"
    r"|run\s+out)\b",
    rf"\b{AMOUNT}\s*{UNIT}\s+left\b",
    CLOCK,
)), re.I)


def short(phrase):
    phrase = " ".join(phrase.split())
    return phrase if len(phrase) <= PHRASE_CHARS else phrase[:PHRASE_CHARS - 3].rstrip() + "..."


def time_phrase(message):
    """The words that make the message timed, or "" when it names no step that runs out of time."""
    if not isinstance(message, str) or not THING.search(message):
        return ""
    live = LIVE.search(message)
    return short(live.group(0)) if live else ""
