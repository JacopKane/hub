"""An install that ran the Slack or the Sentry gate loses what they left when hub no longer has them."""
import json
import os

from dialogs import decision, tool_call
from steps import and_, given, then, when

# The flags as an older hub wrote them: the Slack gate switched on by the model with the claude.ai pattern,
# and the Sentry gate set by the user.
OLD_GATE_FLAGS = {"slack_write_gate": {"by": "model", "value": "on"},
                  "slack_write_gate.server_pattern": {"by": "model", "value": "mcp__claude_ai_Slack__.*"},
                  "sentry_write_gate": {"by": "user", "value": "on"},
                  "sentry_write_gate.ask_before_write": {"by": "user", "value": "on"}}
GATES = ("slack_write_gate", "sentry_write_gate")


def test_an_install_that_ran_the_slack_and_sentry_gates_drops_their_flags_and_hook_marker(home):
    with given("a settings file that still sets both gates, beside a flag of a part that ships"):
        home.install()
        data = home.settings() if os.path.exists(home.user_file) else {"version": 1, "flags": {}}
        data.setdefault("flags", {}).update(OLD_GATE_FLAGS)
        data["flags"]["pr_gif"] = {"by": "user", "value": "off"}
        home.write_json(home.user_file, data)
    with and_("the every-tool marker an older apply wrote, which names the Slack gate"):
        with open(os.path.join(home.state, "every_tool_parts"), "w", encoding="utf-8") as handle:
            handle.write("slack_write_gate\n")
    with when("hub applies"):
        applied = home.step("apply", check=False)
    with then("apply works, and no marker names either gate"):
        assert applied.returncode == 0, applied.stderr
        assert home.errors() == ""
        for root, _folders, names in os.walk(home.state):
            for name in names:
                path = os.path.join(root, name)
                if name.endswith("_parts") or os.path.basename(root).endswith("_parts"):
                    with open(path, encoding="utf-8") as handle:
                        assert not set(GATES) & set(handle.read().split()), path
    with and_("the screen, the doctor and the full flag list never name them"):
        model = json.loads(home.step("screen", "--json", "--all").stdout)
        doctor = home.step("doctor", check=False)
        assert not [name for name in GATES if name in json.dumps(model) + doctor.stdout + doctor.stderr]
        assert not [flag for flag in home.show("--all")["flags"] if flag.startswith(GATES)]
    with when("a chat posts to Slack and resolves a Sentry issue"):
        calls = [tool_call(home, "mcp__claude_ai_Slack__slack_send_message", {"channel_id": "C0000LOBBY"}),
                 tool_call(home, "mcp__sentry__update_issue", {"issueId": "HUB-1", "status": "resolved"})]
    with then("hub neither refuses nor asks, because no part watches those tools any more"):
        assert [(call.ran, decision(call)) for call in calls] == [(True, None), (True, None)]
    with when("the user changes any value, so hub writes the settings file"):
        home.step("set", "tuner.tune.every_hours", "48")
    with then("the file no longer names a gate flag, and keeps the user's value for pr_gif"):
        flags = home.settings()["flags"]
        assert not [name for name in flags if name.startswith(GATES)]
        assert flags["pr_gif"]["value"] == "off"
        assert flags["tuner.tune.every_hours"]["value"] == 48
