"""Who a change is recorded as: the model, for a command it runs in a tool call, or else the user.

Claude Code starts a tool's command with AI_AGENT ending in "_agent", and a
hook with AI_AGENT ending in "_harness" (seen in Claude Code 2.1.319). The step
treats the first as a call the model made, and a change the model makes is
never a pin.
"""

from steps import and_, given, then, when

TOOL_CALL = {"AI_AGENT": "claude-code_2-1-319_agent", "CLAUDECODE": "1"}
HOOK = {"AI_AGENT": "claude-code_2-1-319_harness", "CLAUDECODE": "1"}


def as_caller(home, extra):
    home.env = dict(home.env, **extra)


def test_a_flag_nobody_pinned_still_changes_from_a_tool_call_so_the_switch_skill_works(home):
    with given("hub is installed and demo_gate.dashes holds its default"):
        home.install()
    with when("the model runs hub on for it inside a tool call"):
        as_caller(home, TOOL_CALL)
        done = home.step("on", "demo_gate.dashes", check=False)
    with then("the change lands"):
        assert done.returncode == 0, done.stderr
        assert home.settings()["flags"]["demo_gate.dashes"]["value"] == "on"


def test_a_hook_process_is_not_a_tool_call(home):
    with given("the user pinned demo_gate.dashes off"):
        home.install()
        home.step("off", "demo_gate.dashes")
    with when("the step runs with a hook's environment"):
        as_caller(home, HOOK)
        done = home.step("on", "demo_gate.dashes", check=False)
    with then("the change lands, set by the user"):
        assert done.returncode == 0, done.stderr
        assert home.history()[-1]["by"] == "user"


def test_the_clock_reads_hub_test_now(home):
    with given("HUB_TEST_NOW holds a fixed time"):
        home.install()
        home.env["HUB_TEST_NOW"] = "2026-03-04T05:06:07Z"
    with when("a change is made"):
        home.step("off", "demo_gate.dashes")
    with then("its history line carries that time"):
        line = home.history()[-1]
        assert (line["flag"], line["time"]) == ("demo_gate.dashes", "2026-03-04T05:06:07Z")
