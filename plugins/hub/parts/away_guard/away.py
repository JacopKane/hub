"""The away state that away_guard reads, and the step's `away` verb.

    away set "<reason>" [--hours N]   the user left; it ends after N hours, 12 by default
    away clear                        the user is back
    away status

The user is away while a set away state lasts, during the quiet hours until
they type, or after idle_minutes with no typed prompt and no dialog answer.
Idle time counts from the later of the last activity and the end of the last
away state, so a state that just ended does not turn straight into silence.
A typed prompt or a dialog answer after such a silence ends every away state.
The files live in hub's state folder: away.json, last_active.json and
last_return.json, the time the user last came back. A
broken file means not away, so a broken file never holds a question.
"""
import datetime
import json
import os
import sys

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import clock, files  # noqa: E402
from hub.clock import local as zoned_time  # noqa: E402

PART = "away_guard"
STATE = "away.json"
ACTIVE = "last_active.json"
RETURN = "last_return.json"  # its own file, since an older hub rewrites last_active.json
OLD_SILENCE = "silent, with no prompt or answer"  # a state an older hub wrote when the user came back
DEFAULT_HOURS = 12
IDLE_MINUTES = 60
UNREADABLE_HOURS = ("hub can not read the hours in away_guard.quiet_hours, so no hours count as away. Set them in "
                    "24-hour time such as 23:30-06:30, or to an empty text for none.")
USAGE = 'usage: away set "<reason>" [--hours N] | away clear | away status'


class Options:
    """The part's options: idle_minutes, time_zone ("" is the system's) and quiet_hours ("" is off)."""

    def __init__(self, idle_minutes=IDLE_MINUTES, time_zone="", quiet_hours=""):
        try:
            self.idle_minutes = float(idle_minutes)
        except (TypeError, ValueError):
            self.idle_minutes = IDLE_MINUTES
        self.time_zone = str(time_zone or "").strip()
        self.quiet_hours = str(quiet_hours or "").strip()

    @classmethod
    def from_values(cls, value):
        """value(flag_id) gives an option's value, or None."""
        return cls(*(value(f"{PART}.{name}") for name in ("idle_minutes", "time_zone", "quiet_hours")))

    def zone_name(self):
        return self.time_zone if clock.zone(self.time_zone) else "the system time zone"


def show(seconds_at, options):
    return clock.hour_minute(seconds_at, options.time_zone)


def _number(record, key):
    try:
        return float(record[key])
    except (KeyError, TypeError, ValueError):
        return None


def stored():
    """The away record as written, ended or not, or {}."""
    try:
        record = files.read_json(files.state_path(STATE), {})
    except (OSError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


def flag(now=None):
    """The set away state while it lasts, or None."""
    now = clock.epoch() if now is None else now
    record = stored()
    since, until = _number(record, "since"), _number(record, "until")
    if since is None or until is None or until <= now:
        return None
    return {"kind": "flag", "since": since, "until": until, "reason": str(record.get("reason") or "")}


def last_active():
    """{"at": the last prompt or answer, "prompt": the last typed prompt}, or {}."""
    try:
        record = files.read_json(files.state_path(ACTIVE), {})
    except (OSError, ValueError):
        return {}
    if not isinstance(record, dict):
        return {}
    return {key: _number(record, key) for key in ("at", "prompt") if _number(record, key) is not None}


def mark_active(prompt):
    """The user typed a prompt (prompt=True) or answered a dialog."""
    now = clock.epoch()
    record = last_active()
    record["at"] = now
    if prompt:
        record["prompt"] = now
    files.write_json(files.state_path(ACTIVE), record)


def set_flag(reason, hours=DEFAULT_HOURS, since=None):
    now = clock.epoch()
    files.write_json(files.state_path(STATE), {"since": now if since is None else since,
                                               "until": now + hours * 3600, "reason": reason})
    return now


def clear(now=None):
    """End the away state now. The end time stays, so idle time counts from it."""
    record = stored()
    now = clock.epoch() if now is None else now
    until = _number(record, "until")
    if until is not None and until > now:
        files.write_json(files.state_path(STATE), dict(record, until=now))


def user_is_here(options, prompt):
    """The user typed a prompt (prompt=True) or answered a dialog. Returns when they last came back, or 0.

    They come back when they were silent over the idle limit, or when an away state ended since their last return. A
    second call for the same prompt finds neither, so one return counts once."""
    now = clock.epoch()
    try:
        came_back = _number(files.read_json(files.state_path(RETURN), {}), "at") or 0
    except (OSError, ValueError):
        came_back = 0
    silent = now - last_active().get("at", now) > options.idle_minutes * 60
    if silent or stored().get("reason") == OLD_SILENCE:
        clear(now)  # a later end would look like one more return
    until = _number(stored(), "until")
    if silent or (until is not None and came_back < until <= now):
        came_back = now
        files.write_json(files.state_path(RETURN), {"at": now})
    mark_active(prompt)
    return came_back


def wall_time(moment, days, minutes, options, fold=0):
    """Seconds since 1970 when the user's clock shows minutes after midnight, days after the moment's date.

    It goes by the clock on the wall, so the night of a clock change ends at the hour the user set.
    fold=1 is the second of two same times, in the night the clock goes back.
    """
    day = moment.date() + datetime.timedelta(days=days)
    return datetime.datetime.combine(day, datetime.time(minutes // 60, minutes % 60, fold=fold),
                                     tzinfo=clock.zone(options.time_zone)).timestamp()


def quiet_stretch(now, options):
    """(start, end) in seconds when now is inside the quiet hours, else None."""
    window = clock.hours_window(options.quiet_hours)
    if window is None:
        return None
    start_of_window, end_of_window = window
    moment = zoned_time(now, options.time_zone)
    minute = moment.hour * 60 + moment.minute
    if start_of_window < end_of_window:
        if not start_of_window <= minute < end_of_window:
            return None
        start_day, end_day = 0, 0
    elif minute >= start_of_window:
        start_day, end_day = 0, 1
    elif minute < end_of_window:
        start_day, end_day = -1, 0
    else:
        return None
    end = wall_time(moment, end_day, end_of_window, options)
    if end <= now:
        end = wall_time(moment, end_day, end_of_window, options, fold=1)
    # A start the clock jumped over counts as later than now, so it is capped.
    return min(wall_time(moment, start_day, start_of_window, options), now), end


def current(options):
    """The away state or None: a set state first, then the quiet hours, then silence over the idle limit."""
    now = clock.epoch()
    found = flag(now)
    if found:
        return found
    active = last_active()
    stretch = quiet_stretch(now, options)
    if stretch and active.get("at", 0) < stretch[0]:
        return {"kind": "quiet", "since": stretch[0], "until": stretch[1],
                "reason": f"in the quiet hours {options.quiet_hours} in {options.zone_name()}"}
    at = active.get("at")
    if at is None:
        return None
    base = max(at, _number(stored(), "until") or 0)
    if now - base > options.idle_minutes * 60:
        return {"kind": "idle", "since": base, "until": None, "reason": f"silent since {show(base, options)}"}
    return None


def describe(state, options):
    if state["kind"] == "flag":
        return (f"away since {show(state['since'], options)} until {show(state['until'], options)}, "
                f"{state['reason']}")
    return f"away, {state['reason']}"


def options_here():
    from hub import resolve

    flags = resolve.current(os.getcwd())["tools"]["claude_code"]["flags"]
    return Options.from_values(lambda flag_id: (flags.get(flag_id) or {}).get("value"))


def main(words):
    command = words[0] if words else "status"
    if command == "set":
        reason = words[1].strip() if len(words) > 1 else ""
        hours = DEFAULT_HOURS
        if len(words) == 4 and words[2] == "--hours":
            try:
                hours = float(words[3])
            except ValueError:
                hours = 0
        elif len(words) != 2:
            reason = ""
        if not reason or hours <= 0:
            print(USAGE, file=sys.stderr)
            return 2
        now = set_flag(reason, hours)
        options = options_here()
        print(f"away since {show(now, options)} until {show(now + hours * 3600, options)}, {reason}")
        return 0
    if command == "clear" and len(words) == 1:
        clear()
        print("not away")
        return 0
    if command == "status" and len(words) <= 1:
        options = options_here()
        state = current(options)
        print(describe(state, options) if state else "not away")
        if options.quiet_hours and clock.hours_window(options.quiet_hours) is None:
            print(UNREADABLE_HOURS)
        return 0
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
