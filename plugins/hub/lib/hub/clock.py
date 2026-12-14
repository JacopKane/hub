"""The time for parts that keep times: now, and a time shown in the user's time zone.

Tests fix the clock with HUB_TEST_NOW, an ISO UTC time such as
2026-03-02T09:00:00Z. A time zone is an IANA name such as Europe/Paris. An
empty or unknown name means the system's time zone.
"""
import calendar
import datetime
import os
import re
import time

TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
HOURS = re.compile(r"\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*")


def epoch():
    """Seconds since 1970 in UTC."""
    fixed = os.environ.get("HUB_TEST_NOW")
    if fixed:
        return calendar.timegm(time.strptime(fixed, TIME_FORMAT))
    return time.time()


def awake():
    """Seconds this machine has run since it started, without the time it slept. Only a difference means something.

    Tests move it with the fixed clock, less the seconds HUB_TEST_SLEPT names."""
    if os.environ.get("HUB_TEST_NOW"):
        return epoch() - float(os.environ.get("HUB_TEST_SLEPT") or 0)
    return time.monotonic()  # stands still while macOS or Linux sleeps


def stamp(seconds=None):
    """An ISO UTC time, now or at seconds."""
    return time.strftime(TIME_FORMAT, time.gmtime(epoch() if seconds is None else seconds))


def zone(name):
    """A tzinfo for the name, or None for the system's time zone."""
    if not name:
        return None
    try:
        import zoneinfo

        return zoneinfo.ZoneInfo(str(name))
    except (ImportError, ValueError, OSError, LookupError):
        return None


def local(seconds_at, zone_name=""):
    """A datetime at seconds_at in the named time zone, or in the system's."""
    found = zone(zone_name)
    moment = datetime.datetime.fromtimestamp(seconds_at, datetime.timezone.utc)
    return moment.astimezone(found) if found else moment.astimezone()


def hours_window(hours):
    """(start, end) in minutes after midnight of hours such as 22:00-07:00, or None when hub can not read them."""
    match = HOURS.fullmatch(hours)
    if not match:
        return None
    start_hour, start_minute, end_hour, end_minute = (int(part) for part in match.groups())
    if max(start_hour, end_hour) > 23 or max(start_minute, end_minute) > 59:
        return None
    start, end = start_hour * 60 + start_minute, end_hour * 60 + end_minute
    return None if start == end else (start, end)


def hour_minute(seconds_at, zone_name=""):
    return local(seconds_at, zone_name).strftime("%H:%M")
