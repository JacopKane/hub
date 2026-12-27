"""The task sweep as a kind of due work. The sweep that a wake of the periodic check left due is one item for the
coordinator.

It is done once a coordinator prompt took that mark, so the state holds it neither as due nor as lost. The periodic
check keeps a mark older than the period as lost, so a lost mark is not read as taken. A mark that a newer mark
replaced also reads as done, and the newer one's late clock starts from the replaced one's. A late mark follows the
newer ones and stays late until a prompt takes the one it follows, and a mark the user pressed Try again on goes out
again whatever this says (due_work.chained).
"""
from hub import board, files, due_work

STATE = "coordinator_periodic.json"  # handler.PERIODIC_STATE


def periodic_state():
    found = board.read(files.state_path(STATE))
    return found if isinstance(found, dict) else {}


def mark_time(mark):
    return mark.get("at") if isinstance(mark, dict) and due_work.is_time(mark.get("at")) else None


def found(now):
    mark = periodic_state().get("due")
    at = mark_time(mark)
    if at is None:
        return []
    return [{"key": f"mark-{at}", "chat": due_work.COORDINATOR, "since": at,
             "values": {"rows": mark.get("rows", [])}}]


def done(record, now):
    state = periodic_state()
    return record["since"] not in (mark_time(state.get("due")), mark_time(state.get("lost")))
