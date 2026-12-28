"""The lost-orders check as a kind of due work. The messages with no result, and the orders to look at again, are one
item for the coordinator, so one slice is out at a time.

found reads the store that `orders read` keeps and no new lines of a chat file, so the check stays quick. For an
order to look at again it reads only that message's own line. The item's upto is the time of the newest message it
hands out. That is the newest one in the slice or an order to look at again, since orders list prints all of those.
The item is done once no message and no order to look at again from upto or before is left. Messages after the
slice, and messages that came later, wait for the next slice, after again_hours.
"""
import importlib.util
import os

from hub import board, due_work

ORDERS_CLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "orders_cli.py")
KEY = "orders"  # one fixed key, so a second slice never goes out while one is out


def orders():
    spec = importlib.util.spec_from_file_location("hub_orders_cli", ORDERS_CLI)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def times_of(entries):
    return [moment for moment in (entry.get("time") for entry in entries) if due_work.is_time(moment)]


def times_left(store, cli, sliced=False):
    """The times of the messages with no result and of the orders to look at again. With sliced, only the messages
    in the slice count."""
    waiting = [entry for _, entry in cli.oldest_first(store)]
    again = cli.look_again(store, board.task_ledgers())
    return times_of(waiting[:cli.SLICE] if sliced else waiting) + times_of(again)


def found(now):
    cli = orders()
    store = cli.loaded()
    left = times_left(store, cli)
    if not left:
        return []
    return [{"key": KEY, "chat": due_work.COORDINATOR, "since": min(left),
             "values": {"count": len(left), "upto": max(times_left(store, cli, sliced=True))}}]


def done(record, now):
    cli = orders()
    upto = (record.get("values") or {}).get("upto")
    return not any(moment <= upto for moment in times_left(cli.loaded(), cli)) if due_work.is_time(upto) else True
