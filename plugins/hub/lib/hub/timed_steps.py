"""Whether the user's newest message seems to name a step that runs out of time, such as a payment session that
signs out soon, a sign-in code that expires in 2 minutes or a checkout slot that ends in 10 minutes.

A match only adds a hint. The coordinator's starts carry a reminder that quotes the words, and the model judges
whether the step really runs out of time, so a coding sentence such as "the payment test times out in 30 seconds"
costs one line of reading and switches no check off. A message counts only when a thing that can expire comes a few
words before a live time phrase, in the same sentence and outside quotes, so "the token count expires from the
context" and "the sprint ends soon, fix the checkout bug" never count. A clock time counts after by, until, till or
before, or after an ending, as in "ends at 21:50" or "due at 9 pm". A bare "at" does not, which keeps out a past event
such as "the deploy at 10 pm broke the booking page" and a count such as "the checkout page breaks at 3 places". A
setting such as "expires in 15 minutes by default" stays out too.
"""
import re

PHRASE_CHARS = 60  # of the time phrase kept in the record and shown in the reminder
NEAR_WORDS = 8  # how many words before the time phrase may hold the thing that expires
LOOK_BACK = 400  # characters before the time phrase that can hold those words, so a huge prompt stays quick

# The things that expire while the user waits. A bare "code" is left out, since source code is far more common.
THING = re.compile(
    r"\b(?:bank(?:ing)?|payments?|checkout|card|transfer|sign[- ]?ins?|log[- ]?ins?|logged\s+in|sessions?"
    r"|(?:verification|one[- ]time|confirmation|security|sms|text|login|sign[- ]?in|access|2fa)\s+codes?|otp|2fa|tan"
    r"|slots?|bookings?|reservations?|appointments?|delivery|deliveries|tickets?|carts?|baskets?|invoices?)\b", re.I)
ENDING = (r"(?:expires?|expiring|ends|ending|closes|closing|times?\s+out|signs?\s+(?:me\s+|us\s+)?out"
          r"|logs?\s+(?:me\s+|us\s+)?out|kicks?\s+(?:me\s+|us\s+)?out|runs\s+out|locks|is\s+valid|stays\s+valid)")
AMOUNT = r"(?:\d+|a|one|two|three|four|five|ten|fifteen|twenty|thirty|a\s+few|few)"
UNIT = r"(?:seconds?|secs?|minutes?|mins?)"
SETTING = r"(?!\s+(?:by\s+default|instead)\b)"  # "expires in 15 minutes by default" sets a time, it does not run out
HOUR = r"(?:[01]?\d|2[0-3])"
CLOCK_TIME = rf"(?:{HOUR}[:.][0-5]\d(?:\s*[ap]\.?m\b|(?!\d))|{HOUR}\s*(?:[ap]\.?m\b|o'?clock\b))"
CLOCK = rf"\b(?:(?:{ENDING}|due)\s+at|by|until|till|before)\s+{CLOCK_TIME}"
LIVE = re.compile("|".join((
    rf"\b{ENDING}\s+(?:in|within)\s+(?:about\s+|only\s+|just\s+)?{AMOUNT}\s*{UNIT}\b{SETTING}",
    rf"\bvalid\s+for\s+(?:about\s+|only\s+|just\s+)?{AMOUNT}\s*{UNIT}\b{SETTING}",
    rf"\b{ENDING}\s+soon\b",
    r"\bbefore\s+(?:\S+\s+){0,3}?(?:signs?|logs?|times?|kicks?)\s+(?:me\s+|us\s+)?out\b",
    r"\b(?:about|going)\s+to\s+(?:expire|end|close|time\s+out|sign\s+(?:me\s+|us\s+)?out|log\s+(?:me\s+|us\s+)?out"
    r"|run\s+out)\b(?!\s+(?:the|this|that|these|those|it|them|my|our|your|their|a|an|all|every|each|both|some|out|up)\b)",
    rf"\b{AMOUNT}\s*{UNIT}\s+left\b(?:\s+on\s+(?:the|my|our|this|your)\s+[\w-]+)?",  # "10 minutes left on the cart"
    CLOCK,
)), re.I)
# Quoted text, such as a banner's words in a typo fix, names no step of the user's. A single quote counts only with
# no letter outside it, so the apostrophes in "don't" and "o'clock" stay plain text.
QUOTED = re.compile("|".join((
    r'"[^"\n]*"', "\u201c[^\u201d\n]*\u201d", "\u2018[^\u2019\n]*\u2019", r"(?<!\w)'[^'\n]*'(?!\w)", r"`[^`\n]*`")))
SENTENCE_END = re.compile(r"[.!?](?=\s)|\n")


def short(phrase):
    phrase = " ".join(phrase.split())
    return phrase if len(phrase) <= PHRASE_CHARS else phrase[:PHRASE_CHARS - 3].rstrip() + "..."


def names_thing(message, live):
    """True when a thing that expires sits in the time phrase or in the few words before it, in the same sentence."""
    sentence = SENTENCE_END.split(message[max(0, live.start() - LOOK_BACK):live.start()])[-1]
    near = sentence.split()[-NEAR_WORDS:]
    return bool(THING.search(" ".join(near + [live.group(0)])))


def time_phrase(message):
    """The words that make the message timed, or "" when it names no step that runs out of time."""
    if not isinstance(message, str):
        return ""
    plain = QUOTED.sub(lambda quoted: " " * len(quoted.group(0)), message)
    live = next((found for found in LIVE.finditer(plain) if names_thing(plain, found)), None)
    return short(live.group(0)) if live else ""
