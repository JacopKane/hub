"""Whether the user's newest message names a step that runs out of time, such as a payment session that signs out
soon, a sign-in code that expires in 2 minutes or a checkout slot that ends in 10 minutes.

Plain word lists decide, never a model. A message counts only when a thing that can expire comes a few words before
a live time phrase, so "the token count expires from the context" and "the sprint ends soon, fix the checkout bug"
never count. A clock time counts after by, until, till or before, or after an ending, as in "ends at 21:50" or "due at
9 pm". A bare "at" does not, which keeps out a past event such as "the deploy at 10 pm broke the booking page" and a
count such as "the checkout page breaks at 3 places". A setting such as "expires in 15 minutes by default" stays out
too. A form the lists miss is left to the model, since the routing check's own line says to take such a step first.
"""
import re

PHRASE_CHARS = 60  # of the time phrase kept in the record and shown in the reminder
NEAR_WORDS = 8  # how many words before the time phrase may hold the thing that expires

# The things that expire while the user waits. A bare "code" is left out, since source code is far more common.
THING = re.compile(
    r"\b(?:bank(?:ing)?|payments?|checkout|card|transfer|sign[- ]?ins?|log[- ]?ins?|logged\s+in|sessions?"
    r"|(?:verification|one[- ]time|confirmation|security|sms|text|login|sign[- ]?in|access|2fa)\s+codes?|otp|2fa|tan"
    r"|slots?|bookings?|reservations?|appointments?|delivery|deliveries|tickets?)\b", re.I)
ENDING = (r"(?:expires?|expiring|ends|ending|closes|closing|times?\s+out|signs?\s+(?:me\s+|us\s+)?out"
          r"|logs?\s+(?:me\s+|us\s+)?out|kicks?\s+(?:me\s+|us\s+)?out|runs\s+out|locks|is\s+valid|stays\s+valid)")
AMOUNT = r"(?:\d+|a|one|two|three|four|five|ten|fifteen|twenty|thirty|a\s+few|few)"
UNIT = r"(?:seconds?|secs?|minutes?|mins?)"
SETTING = r"(?!\s+(?:by\s+default|instead)\b)"  # "expires in 15 minutes by default" sets a time, it does not run out
HOUR = r"(?:[01]?\d|2[0-3])"
CLOCK_TIME = rf"(?:{HOUR}:[0-5]\d(?:\s*[ap]\.?m\b|(?!\d))|{HOUR}\s*(?:[ap]\.?m\b|o'?clock\b))"
CLOCK = rf"\b(?:(?:{ENDING}|due)\s+at|by|until|till|before)\s+{CLOCK_TIME}"
LIVE = re.compile("|".join((
    rf"\b{ENDING}\s+(?:in|within)\s+(?:about\s+|only\s+|just\s+)?{AMOUNT}\s*{UNIT}\b{SETTING}",
    rf"\bvalid\s+for\s+(?:about\s+|only\s+|just\s+)?{AMOUNT}\s*{UNIT}\b{SETTING}",
    rf"\b{ENDING}\s+soon\b",
    r"\bbefore\s+(?:\S+\s+){0,3}?(?:signs?|logs?|times?|kicks?)\s+(?:me\s+|us\s+)?out\b",
    r"\b(?:about|going)\s+to\s+(?:expire|end|close|time\s+out|sign\s+(?:me\s+|us\s+)?out|log\s+(?:me\s+|us\s+)?out"
    r"|run\s+out)\b(?!\s+(?:the|this|that|these|those|it|them|my|our|your|their|a|an|all|every|each|both|some|out|up)\b)",
    rf"\b{AMOUNT}\s*{UNIT}\s+left\b",
    CLOCK,
)), re.I)


def short(phrase):
    phrase = " ".join(phrase.split())
    return phrase if len(phrase) <= PHRASE_CHARS else phrase[:PHRASE_CHARS - 3].rstrip() + "..."


def names_thing(message, live):
    """True when a thing that expires sits in the time phrase or in the few words before it."""
    near = message[:live.start()].split()[-NEAR_WORDS:]
    return bool(THING.search(" ".join(near + [live.group(0)])))


def time_phrase(message):
    """The words that make the message timed, or "" when it names no step that runs out of time."""
    if not isinstance(message, str):
        return ""
    live = next((found for found in LIVE.finditer(message) if names_thing(message, found)), None)
    return short(live.group(0)) if live else ""
