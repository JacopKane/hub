"""The task list: each agent and background job a chat starts, from the hook payloads Claude Code sends.

Every payload here was captured from Claude Code 2.1.319 (fixtures under
hook_input/claude_code/tasks), then sent through the real dispatcher. The view
is the real `tasks` command reading the files the hooks wrote.
"""
import json
import os
import shutil
import subprocess
import sys
import time

import pytest

from conftest import PLUGIN, load_fixture
from dialogs import prompt
from steps import and_, given, then, when
from test_dispatch_order import AWAKE_PARTS, EveryToolGroup

PART = "task_list"
GLYPHS = "▶✓✗■?"
EMPTY = "No tasks yet. Agents, background jobs, questions, waits and timers show up here when they start."
NOON = 1794312000  # Tue 10 Nov 2026 12:00 UTC, so "today" never crosses midnight in a test
# A made-up gate that refuses a question dialog with no options. It runs after the task list, as a real
# gate would, so the task list only knows after every part answered whether the dialog opens.
QUESTION_GATE = {"$schema": "../../../../schema/part.schema.json", "id": "ask_gate", "family": "gates",
                 "kind": "hook", "default": "on", "runs_in": ["claude_code"],
                 "handlers": {"PreToolUse": {"tools": ["AskUserQuestion"]}},
                 "does": "Refuses a question dialog with no options."}
QUESTION_GATE_CODE = '''
def handle(event, hook_input, flags, answer):
    questions = hook_input.get("tool_input", {}).get("questions", [])
    if any(not question.get("options") for question in questions):
        answer.refuse("Give each question its options.")
'''


def transcript_path(home, session):
    return os.path.join(home.root, ".claude", "projects", "-home-sam-work-demo", f"{session}.jsonl")


def agent_transcript(home, session, agent_id):
    return os.path.join(home.root, ".claude", "projects", "-home-sam-work-demo", session, "subagents",
                        f"agent-{agent_id}.jsonl")


def payload(home, name, **changes):
    data = load_fixture("claude_code", "tasks", name)
    path = transcript_path(home, data["session_id"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not os.path.exists(path):
        open(path, "w").close()
    data.update(cwd=home.work, transcript_path=path)
    data.update(changes)
    return data


def notice(home, task_id, status, tool_use_id="toolu_lab0007"):
    """The captured agent notice, with its task id and status set. The words around them stay as captured."""
    data = payload(home, "UserPromptSubmit.notice.agent_completed.json")
    data["prompt"] = (data["prompt"].replace("a2a7db315f2641a17", task_id)
                      .replace("<status>completed</status>", f"<status>{status}</status>")
                      .replace("toolu_lab0007", tool_use_id))
    return data


def send(home, data):
    event = data["hook_event_name"]
    return home.send("claude_code", event, data)


def store(home):
    return os.path.join(home.state, PART)


def task_files(home):
    folder = os.path.join(store(home), "tasks")
    return sorted(os.listdir(folder)) if os.path.isdir(folder) else []


def view(home, *args):
    return home.step("tasks", *args).stdout


def listed(home):
    return json.loads(view(home, "--json"))["tasks"]


def by_key(home):
    return {task["source"]["key"]: task for task in listed(home)}


@pytest.fixture
def tasks_on(home):
    home.install()
    home.step("on", PART)
    home.env["HUB_NOW"] = str(NOON)
    return home


@pytest.mark.parametrize("status, outcome, opened", [
    ("completed", "ok", "PostToolUse.Agent.background.json"),
    ("failed", "failed", "PostToolUse.Agent.background.json"),
    ("killed", "stopped", "PostToolUse.Agent.background.long.json"),
])
def test_a_background_agent_opens_a_running_row_and_its_notice_closes_it(tasks_on, status, outcome, opened):
    home = tasks_on
    with given("a chat starts a background agent"):
        launch = payload(home, opened)
        agent_id = launch["tool_response"]["agentId"]
        send(home, launch)
    with then("the list shows it as a running agent, with its description and model"):
        task = by_key(home)[agent_id]
        assert (task["kind"], task["state"], task["outcome"]) == ("agent", "running", None)
        assert task["title"] == launch["tool_input"]["description"]
        assert task["model"] == "claude-haiku-5-5" and task["source"]["call"] == launch["tool_use_id"]
    with when(f"its notice arrives with the status {status}"):
        send(home, notice(home, agent_id, status, launch["tool_use_id"]))
    with then(f"the agent is done with the outcome {outcome}"):
        task = by_key(home)[agent_id]
        assert (task["state"], task["outcome"]) == ("done", outcome)


def test_the_captured_notices_close_with_their_own_words(tasks_on):
    home = tasks_on
    with given("a background agent, a killed agent and a background shell that fails, as captured"):
        for name in ("PostToolUse.Agent.background.json", "PostToolUse.Agent.background.long.json"):
            send(home, payload(home, name))
        send(home, payload(home, "PostToolUse.Bash.background.json", tool_input={
            "command": "sleep 1; exit 3", "description": "Fail in the background", "run_in_background": True},
            tool_response={"backgroundTaskId": "b8tlezr7l"}, tool_use_id="toolu_lab0013"))
    with when("the three captured notices arrive"):
        for name in ("UserPromptSubmit.notice.agent_completed.json", "UserPromptSubmit.notice.agent_killed.json",
                     "UserPromptSubmit.notice.shell_failed.json"):
            send(home, payload(home, name))
    with then("they close as ok, stopped and failed"):
        found = by_key(home)
        assert [found[key]["outcome"] for key in ("a2a7db315f2641a17", "afaf1c40eb2498bbf", "b8tlezr7l")] == [
            "ok", "stopped", "failed"]


def test_a_notice_the_prompt_hook_missed_is_closed_by_the_transcript_read(tasks_on):
    home = tasks_on
    with given("a running background agent"):
        launch = payload(home, "PostToolUse.Agent.background.json")
        send(home, launch)
    with when("its notice reaches the transcript, but no prompt hook ran for it"):
        line = {"type": "attachment", "attachment": {"type": "queued_command",
                                                     "prompt": notice(home, "a2a7db315f2641a17", "completed")["prompt"]}}
        with open(launch["transcript_path"], "a") as handle:
            handle.write(json.dumps(line) + "\n")
    with then("the list reads the transcript and shows the agent done ok"):
        task = by_key(home)["a2a7db315f2641a17"]
        assert (task["state"], task["outcome"]) == ("done", "ok")


def test_a_subagent_start_with_no_agent_call_opens_nothing(tasks_on):
    home = tasks_on
    with when("Claude Code sends a SubagentStart for an agent no Agent call started"):
        send(home, payload(home, "SubagentStart.json"))
    with then("no task is written"):
        assert task_files(home) == [] and listed(home) == []


def test_background_shells_and_monitors_open_job_rows_and_a_foreground_shell_writes_nothing(tasks_on):
    home = tasks_on
    with when("a foreground shell runs"):
        send(home, payload(home, "PostToolUse.Bash.foreground.json"))
    with then("the task list writes no file at all"):
        assert not os.path.exists(store(home))
    with when("a background shell and a Monitor start"):
        send(home, payload(home, "PostToolUse.Bash.background.json"))
        send(home, payload(home, "PostToolUse.Monitor.json"))
    with then("each opens a running job with its description"):
        found = by_key(home)
        assert {key: (task["kind"], task["state"], task["title"]) for key, task in found.items()} == {
            "bda1d6dpj": ("job", "running", "Sleep in the background"),
            "bmxlmw3bp": ("job", "running", "Watch two ticks")}
    with when("the Monitor sends an event notice, which has no status"):
        send(home, payload(home, "UserPromptSubmit.notice.monitor_event.json"))
    with then("the monitor keeps running"):
        assert by_key(home)["bmxlmw3bp"]["state"] == "running"


def test_task_stop_closes_a_shell_job_as_stopped(tasks_on):
    home = tasks_on
    with given("a long background shell, as captured"):
        send(home, payload(home, "PostToolUse.Bash.long.json"))
        assert by_key(home)["b1x3rooyv"]["state"] == "running"
    with when("the chat stops it with TaskStop, which sends no notice for a shell"):
        send(home, payload(home, "PostToolUse.TaskStop.shell.json"))
    with then("the job is done and stopped"):
        task = by_key(home)["b1x3rooyv"]
        assert (task["state"], task["outcome"]) == ("done", "stopped")


def test_a_foreground_agent_is_done_at_once_and_a_failed_one_is_done_failed(tasks_on):
    home = tasks_on
    with when("a foreground agent returns, and another fails with an API error"):
        send(home, payload(home, "PostToolUse.Agent.foreground.json"))
        send(home, payload(home, "PostToolUseFailure.Agent.json"))
    with then("the first is a done ok agent and the second a done failed agent"):
        tasks = {task["title"]: task for task in listed(home)}
        assert (tasks["Foreground helper"]["state"], tasks["Foreground helper"]["outcome"]) == ("done", "ok")
        assert (tasks["Failing foreground"]["state"], tasks["Failing foreground"]["outcome"]) == ("done", "failed")
        assert "API error" in tasks["Failing foreground"]["detail"]


def test_a_task_the_stop_list_no_longer_holds_closes_as_gone_until_its_notice_comes(tasks_on):
    home = tasks_on
    with given("a running background agent and background shell"):
        send(home, payload(home, "PostToolUse.Agent.background.json"))
        send(home, payload(home, "PostToolUse.Bash.background.json"))
    with when("a Stop arrives with no background_tasks field, as older versions send"):
        stop = payload(home, "Stop.background_tasks.json")
        old = dict(stop)
        del old["background_tasks"]
        send(home, old)
    with then("nothing closes"):
        assert {task["state"] for task in listed(home)} == {"running"}
    with when("a Stop lists only the shell"):
        stop["background_tasks"] = [task for task in stop["background_tasks"] if task["id"] == "bda1d6dpj"]
        send(home, stop)
    with then("the agent closes as gone and the shell keeps running"):
        found = by_key(home)
        assert (found["a2a7db315f2641a17"]["state"], found["a2a7db315f2641a17"]["outcome"]) == ("done", "gone")
        assert found["bda1d6dpj"]["state"] == "running"
    with when("the agent's notice arrives late"):
        send(home, payload(home, "UserPromptSubmit.notice.agent_completed.json"))
    with then("the notice sets the outcome"):
        assert by_key(home)["a2a7db315f2641a17"]["outcome"] == "ok"


def test_the_main_chats_stop_leaves_tasks_a_subagent_started(tasks_on):
    home = tasks_on
    with given("a subagent starts a background shell"):
        launch = payload(home, "PostToolUse.Bash.background.json", agent_id="a9191d1faf6f0d014",
                         agent_type="general-purpose")
        send(home, launch)
    with when("the main chat stops with an empty background list"):
        send(home, payload(home, "Stop.background_tasks.json", background_tasks=[]))
    with then("the subagent's shell still runs"):
        assert by_key(home)["bda1d6dpj"]["state"] == "running"


def test_session_end_closes_only_that_chats_running_tasks_as_gone(tasks_on):
    home = tasks_on
    with given("two chats, each with a running background shell"):
        send(home, payload(home, "PostToolUse.Bash.background.json"))
        send(home, payload(home, "PostToolUse.Bash.long.json"))
    with when("the first chat ends"):
        end = payload(home, "Stop.background_tasks.json", hook_event_name="SessionEnd", reason="other")
        for field in ("background_tasks", "session_crons", "stop_hook_active", "last_assistant_message"):
            end.pop(field)
        send(home, end)
    with then("its shell is gone and the other chat's shell still runs"):
        found = by_key(home)
        assert (found["bda1d6dpj"]["state"], found["bda1d6dpj"]["outcome"]) == ("done", "gone")
        assert found["b1x3rooyv"]["state"] == "running"


def usage_line(request, message, model, usage, tool=None):
    content = [{"type": "tool_use", "id": f"toolu_{message}", "name": tool[0], "input": tool[1]}] if tool else [
        {"type": "text", "text": "thinking"}]
    return json.dumps({"type": "assistant", "requestId": request, "timestamp": "2026-11-10T11:00:00.000Z",
                       "message": {"id": message, "model": model, "role": "assistant", "usage": usage,
                                   "content": content}}) + "\n"


OPUS_USAGE = {"input_tokens": 2000, "output_tokens": 40000, "cache_read_input_tokens": 900000,
              "cache_creation_input_tokens": 60000,
              "cache_creation": {"ephemeral_5m_input_tokens": 20000, "ephemeral_1h_input_tokens": 40000}}
SONNET_USAGE = {"input_tokens": 1000, "output_tokens": 20000, "cache_read_input_tokens": 500000,
                "cache_creation_input_tokens": 10000}
HAIKU_USAGE = {"input_tokens": 0, "output_tokens": 10000}
# $ per million tokens: opus 5.5 input 4, output 20, cache read 0.20; sonnet 5.5 2, 10, 0.10; haiku 5.5 output 0.50.
# A cache write costs input x1.25 for 5 minutes and x2 for an hour, and a write with no split counts as an hour.
OPUS_COST = (2000 * 4 + 40000 * 20 + 900000 * 0.20 + 20000 * 4 * 1.25 + 40000 * 4 * 2) / 1e6  # 1.408
SONNET_COST = (1000 * 2 + 20000 * 10 + 500000 * 0.10 + 10000 * 2 * 2) / 1e6  # 0.292
HAIKU_COST = 10000 * 0.50 / 1e6  # 0.005


def test_an_agents_cost_is_the_price_table_sum_of_its_own_transcript_counting_each_reply_once(tasks_on):
    home = tasks_on
    with given("a running background agent whose transcript holds an Opus reply twice and a Sonnet reply"):
        launch = payload(home, "PostToolUse.Agent.background.json")
        send(home, launch)
        path = agent_transcript(home, launch["session_id"], "a2a7db315f2641a17")
        os.makedirs(os.path.dirname(path))
        bash = ("Bash", {"command": "pytest -q", "description": "Run the tests"})
        with open(path, "w") as handle:
            handle.write(usage_line("req_1", "msg_1", "claude-opus-5-5", OPUS_USAGE))
            handle.write(usage_line("req_1", "msg_1", "claude-opus-5-5", OPUS_USAGE, tool=bash))
            handle.write(usage_line("req_2", "msg_2", "claude-sonnet-5-5", SONNET_USAGE))
    with then("its cost is the sum within 1 percent, and its now line is its last tool call"):
        task = by_key(home)["a2a7db315f2641a17"]
        assert abs(task["cost"]["usd"] - (OPUS_COST + SONNET_COST)) <= 0.01 * (OPUS_COST + SONNET_COST)
        assert task["now"] == "Run the tests"
    with when("one more reply lands, and the list reads again from where it stopped"):
        with open(path, "a") as handle:
            handle.write(usage_line("req_3", "msg_3", "claude-haiku-5-5", HAIKU_USAGE))
        task = by_key(home)["a2a7db315f2641a17"]
    with then("only the new reply is added"):
        total = OPUS_COST + SONNET_COST + HAIKU_COST
        assert abs(task["cost"]["usd"] - total) <= 0.01 * total
        assert task["cost"]["read_to"] == os.path.getsize(path)


def usage_cost(price, usage):
    """What a reply with these counts costs at an (input, output, cache read) price per million tokens."""
    paid_in, paid_out, paid_read = price
    split = usage.get("cache_creation", {})
    writes = (split.get("ephemeral_5m_input_tokens", 0) * 1.25 + split.get("ephemeral_1h_input_tokens", 0) * 2
              if split else usage.get("cache_creation_input_tokens", 0) * 2)
    return (usage.get("input_tokens", 0) * paid_in + usage.get("output_tokens", 0) * paid_out
            + usage.get("cache_read_input_tokens", 0) * paid_read + writes * paid_in) / 1e6


# The prices are the pricing page's, typed here, so a wrong row in the table fails the scenario.
@pytest.mark.parametrize("model, price, family", [
    ("claude-opus-5-6", (4, 20, 0.20), "opus"),
    ("claude-opus-6", (4, 20, 0.20), "opus"),
    ("claude-sonnet-5-6", (2, 10, 0.10), "sonnet"),
    ("claude-sonnet-6", (2, 10, 0.10), "sonnet"),
    ("claude-haiku-6", (0.10, 0.50, 0.01), "haiku"),
    ("claude-fable-5-3", (8, 40, 0.20), "fable"),
    ("claude-fable-6", (8, 40, 0.20), "fable"),
    ("claude-opus-4-1-20250805", (15, 75, 1.50), "opus"),
    ("claude-mythos-5-2", (8, 40, 0.20), "mythos"),
])
def test_a_model_the_price_table_does_not_name_costs_like_the_newest_row_of_its_family_below_it(
        tasks_on, model, price, family):
    home = tasks_on
    with given(f"a running background agent whose reply comes from {model}"):
        launch = payload(home, "PostToolUse.Agent.background.json")
        launch["tool_response"]["resolvedModel"] = model
        send(home, launch)
        path = agent_transcript(home, launch["session_id"], "a2a7db315f2641a17")
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as handle:
            handle.write(usage_line("req_1", "msg_1", model, OPUS_USAGE))
    with then("it costs like the newest version of its family at or below it, not $0"):
        task = by_key(home)["a2a7db315f2641a17"]
        expected = usage_cost(price, OPUS_USAGE)
        assert abs(task["cost"]["usd"] - expected) <= 0.01 * expected
    with and_("the list names it by its family"):
        row = next(line for line in view(home, "--width", "100").splitlines() if "Background helper" in line)
        assert f" {family} " in row and model.replace("claude-", "") not in row


def test_twenty_hook_runs_at_once_keep_twenty_tasks(tasks_on):
    home = tasks_on
    with given("twenty background agent results"):
        script = os.path.join(home.plugin, "lib", "hub", "dispatch.py")
        inputs = []
        for number in range(20):
            data = payload(home, "PostToolUse.Agent.background.json", tool_use_id=f"toolu_many{number:04d}")
            data["tool_response"] = dict(data["tool_response"], agentId=f"a{number:016x}")
            inputs.append(json.dumps(data))
    with when("all twenty hooks run at the same time"):
        processes = [subprocess.Popen([sys.executable, "-I", script, "PostToolUse"], cwd=home.work, env=home.env,
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                     for _ in inputs]
        for process, text in zip(processes, inputs):
            process.stdin.write(text)
            process.stdin.close()
        codes = [process.wait(timeout=60) for process in processes]
    with then("every hook ended well and the list holds twenty running agents"):
        assert codes == [0] * 20 and home.errors() == ""
        tasks = listed(home)
        assert len(tasks) == 20 and {task["state"] for task in tasks} == {"running"}


# Runs the real dispatcher and writes down each file it opens under one folder, through Python's audit hook.
OPENS_RECORDER = '''
import json, runpy, sys
folder, report, script = sys.argv[1], sys.argv[2], sys.argv[3]
opened = []
def note(event, args):
    if event == "open" and isinstance(args[0], str) and args[0].startswith(folder):
        opened.append(args[0])
sys.addaudithook(note)
sys.argv = [script, *sys.argv[4:]]
try:
    runpy.run_path(script, run_name="__main__")
except SystemExit:
    pass
with open(report, "w") as handle:
    json.dump(opened, handle)
'''


def test_a_prompt_in_a_long_chat_with_a_week_of_done_tasks_reads_only_the_open_ones(tasks_on, tmp_path):
    home = tasks_on
    folder = os.path.join(store(home), "tasks")
    recorder, report = tmp_path / "opens.py", tmp_path / "opens.json"
    recorder.write_text(OPENS_RECORDER)

    def prompt_hook(data):
        """How long the prompt hook took, and the task files it opened."""
        script = os.path.join(home.plugin, "lib", "hub", "dispatch.py")
        started = time.monotonic()
        home.run([sys.executable, "-I", str(recorder), folder + os.sep, str(report), script, "UserPromptSubmit"],
                 stdin=json.dumps(data))
        took = time.monotonic() - started
        assert home.errors() == ""
        return took, {os.path.basename(path) for path in json.loads(report.read_text())}

    def week_of(names):
        return {name for name in names if name.startswith("old")}

    with given("a chat whose transcript is 1.5 GB, that waits on another chat and has a permission prompt open"):
        sent = payload(home, "PostToolUse.SendMessage.notify.json")
        os.truncate(sent["transcript_path"], 1536 * 1024 * 1024)
        send(home, sent)
        send(home, payload(home, "PermissionRequest.Bash.denied.json"))
    with and_("12,000 done agents from the past week, as a busy coordinator keeps"):
        send(home, payload(home, "PostToolUse.Agent.foreground.json"))
        done = next(task for task in listed(home) if task["state"] == "done")
        for number in range(12_000):
            task_id = f"old{number:05d}"
            with open(os.path.join(folder, f"{task_id}.json"), "w", encoding="utf-8") as handle:
                json.dump(dict(done, id=task_id, source=dict(done["source"], key=task_id)), handle)
    with when("the user types a prompt, which closes the permission prompt"):
        prompt_hook(payload(home, "UserPromptSubmit.cross_session.idle.json", prompt="leave it, do the docs"))
    with and_("the idle notice of the chat it waits on arrives as the next prompt"):
        took, opened = prompt_hook(payload(home, "UserPromptSubmit.cross_session.idle.json"))
    with then("that prompt opened none of the week's done agents, only the wait it closed and the files changed "
              "since the last prompt, well inside the hook's 15 s"):
        assert f"{sent['tool_use_id']}.json" in opened and not week_of(opened) and len(opened) <= 3 and took < 10
        assert by_key(home)[sent["tool_use_id"]]["outcome"] == "ok"
    with when("an older hub copy writes a new wait on that chat, and the idle notice comes again"):
        wait = dict(by_key(home)[sent["tool_use_id"]], id="toolu_older", state="waiting_on_chat", outcome=None,
                    ended=None, source=dict(by_key(home)[sent["tool_use_id"]]["source"], key="toolu_older"))
        with open(os.path.join(folder, "toolu_older.json"), "w", encoding="utf-8") as handle:
            json.dump(wait, handle)
        took, opened = prompt_hook(payload(home, "UserPromptSubmit.cross_session.idle.json"))
    with then("the prompt still finds that wait and closes it, and opens no done task"):
        assert "toolu_older.json" in opened and not week_of(opened) and len(opened) <= 3 and took < 10
        assert by_key(home)["toolu_older"]["outcome"] == "ok"
    with when("an older hub copy writes a wait over one of the week's done agents, and the idle notice comes again"):
        with open(os.path.join(folder, "old00042.json"), "w", encoding="utf-8") as handle:
            json.dump(dict(wait, id="old00042", source=dict(wait["source"], key="old00042")), handle)
        took, opened = prompt_hook(payload(home, "UserPromptSubmit.cross_session.idle.json"))
    with then("the prompt reads that one file again and closes the wait, and opens no other done task"):
        assert week_of(opened) == {"old00042.json"} and len(opened) <= 3 and took < 10
        assert by_key(home)["old00042"]["outcome"] == "ok"
        assert sum(task["state"] == "done" for task in listed(home)) == 12_004


# Runs the real dispatcher while every open of one file fails, as on a disk error or a full file table.
FAILED_READ = '''
import errno, runpy, sys
path, script = sys.argv[1], sys.argv[2]
def refuse(event, args):
    if event == "open" and args[0] == path:
        raise OSError(errno.EIO, "Input/output error", path)
sys.addaudithook(refuse)
sys.argv = [script, *sys.argv[3:]]
try:
    runpy.run_path(script, run_name="__main__")
except SystemExit:
    pass
'''


def test_a_task_read_that_fails_once_or_a_damaged_index_never_hides_an_open_wait(tasks_on, tmp_path):
    home = tasks_on
    folder = os.path.join(store(home), "tasks")
    index_path = os.path.join(store(home), "index.json")
    failing = tmp_path / "failed_read.py"
    failing.write_text(FAILED_READ)
    script = os.path.join(home.plugin, "lib", "hub", "dispatch.py")
    typed = payload(home, "UserPromptSubmit.cross_session.idle.json", prompt="leave it, do the docs")

    def index():
        with open(index_path, encoding="utf-8") as handle:
            return json.load(handle)

    with given("a chat that waits on another chat"):
        sent = payload(home, "PostToolUse.SendMessage.notify.json")
        send(home, sent)
        name = f"{sent['tool_use_id']}.json"
    with when("the user types a prompt, and reading that wait's file fails during it"):
        home.run([sys.executable, "-I", str(failing), os.path.join(folder, name), script, "UserPromptSubmit"],
                 stdin=json.dumps(typed))
    with then("the index keeps the wait as one to read again, not as done"):
        assert index()[name][-1] is True
    with when("the idle notice of the chat it waits on arrives, and the file reads again"):
        send(home, payload(home, "UserPromptSubmit.cross_session.idle.json"))
    with then("the wait closes"):
        assert by_key(home)[sent["tool_use_id"]]["outcome"] == "ok"
    with given("a second wait on that chat, which the next prompt writes into the index as open"):
        second = payload(home, "PostToolUse.SendMessage.notify.json", tool_use_id="toolu_second_wait")
        send(home, second)
        send(home, typed)
        assert index()["toolu_second_wait.json"][-1] is True
    with when("the index is damaged so that every row holds a 0 where the open flag was"):
        write_json_file(index_path, {row: [*stamp[:-1], 0] for row, stamp in index().items()})
    with and_("the idle notice comes again"):
        send(home, payload(home, "UserPromptSubmit.cross_session.idle.json"))
    with then("the 0 does not count as done, so the prompt reads the second wait and closes it"):
        assert by_key(home)["toolu_second_wait"]["outcome"] == "ok"


def write_json_file(path, data):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle)


def open_three(home):
    launch = payload(home, "PostToolUse.Agent.background.json", session_title="DOCS",
                     tool_input={"description": "Plan the hub task manager with every slice and its tests",
                                 "prompt": "SUB-BG", "subagent_type": "planner", "run_in_background": True})
    send(home, launch)
    path = agent_transcript(home, launch["session_id"], "a2a7db315f2641a17")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(usage_line("req_1", "msg_1", "claude-opus-5-5", OPUS_USAGE))
    send(home, payload(home, "PostToolUse.Bash.background.json", session_title="WEB"))
    send(home, payload(home, "PostToolUse.Agent.foreground.json", session_title="DOCS"))


def cells(text):
    return len(text)  # the rows use no wide characters


def test_a_huge_width_gives_a_bounded_list(tasks_on):
    home = tasks_on
    with given("a running agent and a shell job"):
        open_three(home)
    with when("the list is drawn with a width of one hundred million columns"):
        text = view(home, "--width", "100000000")
    with then("no line is longer than the 300 column limit"):
        assert text.strip()
        assert all(cells(line) <= 300 for line in text.splitlines())


def test_the_rows_fit_at_60_and_100_columns(tasks_on):
    home = tasks_on
    with given("a long agent title, a shell job and a done agent"):
        open_three(home)
    for width in (60, 100):
        with when(f"the list is drawn {width} columns wide"):
            text = view(home, "--width", str(width))
        with then("every line fits, and each running row keeps its owner and the start of its title"):
            assert all(cells(line) <= width for line in text.splitlines()), text
            assert "DOCS" in text and "Plan the hub" in text and "WEB" in text
            assert "RUNNING  2" in text and "DONE TODAY  1" in text
    with and_("at 100 columns the agent row also shows its model, and at 60 the cost column goes first"):
        wide, narrow = view(home, "--width", "100"), view(home, "--width", "60")
        assert "haiku" in wide
        assert "~$" not in narrow


def test_plain_text_has_no_glyphs_and_show_done_brief_and_empty_state(tasks_on):
    home = tasks_on
    with then("an empty list says what will show there"):
        assert view(home).strip() == EMPTY
        assert view(home, "--brief").strip() == "No tasks yet."
    with given("a long agent title, a shell job and a done agent"):
        open_three(home)
    with then("the plain view has the same rows with no glyph and no rule"):
        plain = view(home, "--plain")
        assert "Plan the hub" in plain and not any(glyph in plain for glyph in GLYPHS + "─")
        assert any(glyph in view(home) for glyph in GLYPHS)
    with and_("show opens one record by its name"):
        record = view(home, "show", "Sleep in the background")
        assert record.splitlines()[0].startswith("Sleep in the background")
        assert "Owner     WEB" in record and "Source    background shell bda1d6dpj" in record
    with and_("done lists today's done tasks with their outcome"):
        done = view(home, "done")
        assert "Foreground helper" in done and "ok" in done and "Sleep in the background" not in done
    with and_("the brief gives the running tasks and the counts in two lines"):
        brief = view(home, "--brief").splitlines()
        assert len(brief) == 2
        assert brief[0].startswith("Running 2: ") and "WEB" in brief[0]
        assert brief[1].startswith("Running 2 · done today 1")
    with and_("show names a missing task plainly"):
        missing = home.step("tasks", "show", "nothing like it", check=False)
        assert missing.returncode == 1 and "No task is called" in missing.stdout + missing.stderr


def test_done_tasks_leave_the_list_after_seven_days_and_the_daily_prune_deletes_their_files(tasks_on):
    home = tasks_on
    with given("a foreground agent that was done at noon"):
        send(home, payload(home, "PostToolUse.Agent.foreground.json"))
        assert len(listed(home)) == 1
    with when("the list is read eight days later"):
        home.env["HUB_NOW"] = str(NOON + 8 * 86400)
        tasks = listed(home)
    with then("the task is gone from the list, and its file waits for the daily prune (test_task_prune.py)"):
        assert tasks == [] and len(task_files(home)) == 1
    with when("the prune runs"):
        home.step("tasks", "prune")
    with then("the file is gone"):
        assert task_files(home) == []


def test_the_owner_is_the_chat_title_from_the_hook_input(tasks_on):
    home = tasks_on
    with when("a chat titled API starts a background shell"):
        send(home, payload(home, "PostToolUse.Bash.background.json", session_title="API"))
    with then("the job's owner is API, with its session id"):
        owner = by_key(home)["bda1d6dpj"]["owner"]
        assert owner["name"] == "API" and owner["session"] == "00000000-0000-4000-8000-0000000000b1"


def test_the_command_refuses_while_the_part_is_off(home):
    with given("hub is installed, with the task list off"):
        home.install_without(PART)
    with then("tasks says how to switch it on"):
        result = home.step("tasks", check=False)
        assert result.returncode != 0 and "turn on task_list" in result.stdout + result.stderr


def test_the_tasks_command_reads_only_hubs_own_task_list(tasks_on, tmp_path):
    home = tasks_on
    with given("a running shell in hub's task list, and another folder that holds a task list of its own"):
        send(home, payload(home, "PostToolUse.Bash.background.json"))
        other = tmp_path / "other"
        (other / "tasks").mkdir(parents=True)
        (other / "sessions").mkdir()
        (other / "sessions" / "00000000-0000-4000-8000-0000000000b1.json").write_text("{}")
        before = sorted(str(path.relative_to(other)) for path in other.rglob("*"))
    with when("tasks is run with --store naming that folder"):
        listed_rows = json.loads(view(home, "--json", "--store", str(other)))["tasks"]
    with then("it lists hub's own task list"):
        assert [task["source"]["key"] for task in listed_rows] == ["bda1d6dpj"]
    with and_("the other folder is left as it was"):
        assert sorted(str(path.relative_to(other)) for path in other.rglob("*")) == before


def test_a_shell_result_starts_python_only_while_the_task_list_or_a_part_for_that_tool_runs(home):
    with given("hub without the parts that answer every call, and the PostToolUse group for named tools"):
        home.install_without(*AWAKE_PARTS)
        group = EveryToolGroup(home, "PostToolUse", 0)
        shell = payload(home, "PostToolUse.Bash.background.json")
        read = load_fixture("claude_code", "PostToolUse.Read.json")
        read.update(cwd=home.work, tool_input={"file_path": os.path.join(home.work, "notes.md")})
    with when("a background shell and a file read end with the task list off"):
        group.send(shell)
        group.send(read)
    with then("Python never starts"):
        assert group.python_starts() == 0 and group.fast_path()
    with when("the task list is on, and the same two calls end again"):
        home.step("on", PART)
        group.send(dict(shell, tool_use_id="toolu_again1"))
        group.send(dict(read, tool_use_id="toolu_again2"))
    with then("only the shell result starts the dispatcher, and it opens the job"):
        assert group.python_starts() == 1
        assert by_key(home)["bda1d6dpj"]["state"] == "running"
    with when("path_rules, which reads file reads, is on as well"):
        home.step("on", "path_rules")
        group.send(dict(read, tool_use_id="toolu_again3"))
    with then("the file read starts it too"):
        assert group.python_starts() == 2


# Slice 2: questions, waits and timers. Payloads captured from Claude Code 2.1.322.

SENDER = "00000000-0000-4000-8000-0000000000c1"
HELPER = "abdb64e3055b5455f"  # the subagent in the run2 captures


def tool_line(call, name, tool_input):
    """An assistant line with one tool call, shaped like the captured transcript."""
    return json.dumps({"type": "assistant", "message": {"id": f"msg_{call}", "role": "assistant", "content": [
        {"type": "tool_use", "id": call, "name": name, "input": tool_input}]}}) + "\n"


def result_line(call, text, is_error=False):
    """The user line Claude Code writes once the call ran or the prompt was denied."""
    return json.dumps({"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": call, "content": text, "is_error": is_error}]}}) + "\n"


def write(path, *lines):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as handle:
        handle.write("".join(lines))


def open_tasks(home):
    return {task["source"]["key"]: task for task in listed(home) if task["state"] != "done"}


def test_a_question_dialog_needs_you_until_it_is_answered(tasks_on):
    home = tasks_on
    with when("a chat opens a question dialog"):
        send(home, payload(home, "PreToolUse.AskUserQuestion.json"))
        send(home, payload(home, "PermissionRequest.AskUserQuestion.json"))
    with then("one question needs you, named by its question"):
        task = by_key(home)["toolu_lab0002"]
        assert (task["kind"], task["state"]) == ("question", "waiting_on_you")
        assert task["title"] == "Which colour should the band use?" and len(listed(home)) == 1
    with when("the user answers it"):
        send(home, payload(home, "PostToolUse.AskUserQuestion.json"))
    with then("the question is done ok"):
        task = by_key(home)["toolu_lab0002"]
        assert (task["state"], task["outcome"]) == ("done", "ok")


def test_a_question_dialog_without_a_question_list_is_named_by_its_call(tasks_on):
    home = tasks_on
    with when("a chat opens a dialog whose questions value is not a list"):
        ask = payload(home, "PreToolUse.AskUserQuestion.json")
        ask["tool_input"] = {"questions": {"question": "Which colour?"}}
        send(home, ask)
    with then("the question still opens, named by its call"):
        assert by_key(home)["toolu_lab0002"]["title"] == "toolu_lab0002"


def test_a_question_another_part_refuses_opens_nothing_and_the_next_one_still_opens(home, tmp_path):
    source = os.path.join(str(tmp_path), "plugin-with-gate")
    with given("the task list is on, with a gate that refuses a question dialog with no options"):
        shutil.copytree(PLUGIN, source, ignore=shutil.ignore_patterns("__pycache__"))
        os.makedirs(os.path.join(source, "parts", "ask_gate"))
        with open(os.path.join(source, "parts", "ask_gate", "part.json"), "w") as handle:
            json.dump(QUESTION_GATE, handle)
        with open(os.path.join(source, "parts", "ask_gate", "handler.py"), "w") as handle:
            handle.write(QUESTION_GATE_CODE)
        home.install(source)
        home.step("on", PART)
        home.env["HUB_NOW"] = str(NOON)
    with when("a chat opens a dialog whose question has no options"):
        full = payload(home, "PreToolUse.AskUserQuestion.json")
        bare = dict(full, tool_use_id="toolu_lab0090",
                    tool_input={"questions": [dict(full["tool_input"]["questions"][0], options=[])]})
        refused = send(home, bare)
    with then("the gate refuses it, and the task list has no question"):
        assert refused.refused and refused.reason == "Give each question its options."
        assert listed(home) == []
    with when("the chat opens the same dialog with its options"):
        opened = send(home, payload(home, "PreToolUse.AskUserQuestion.json"))
    with then("it runs, and the task list shows it as a question that waits on the user"):
        task = by_key(home)["toolu_lab0002"]
        assert opened.ran and (task["kind"], task["state"]) == ("question", "waiting_on_you")
        assert len(listed(home)) == 1


def test_a_permission_prompt_needs_you_until_the_call_runs(tasks_on):
    home = tasks_on
    with when("Claude Code asks to run a shell command"):
        ask = payload(home, "PermissionRequest.Bash.allowed.json")
        send(home, ask)
    with then("a question needs you, saying which tool asks and for what"):
        (task,) = listed(home)
        assert (task["kind"], task["state"]) == ("question", "waiting_on_you")
        assert task["title"] == "Allow Bash: Make an allowed file"
    with when("the user allows it and the command runs"):
        send(home, payload(home, "PostToolUse.Bash.allowed.json"))
    with then("the question is done ok"):
        (task,) = listed(home)
        assert (task["state"], task["outcome"]) == ("done", "ok")


def test_a_denied_prompt_closes_when_its_result_reaches_the_transcript_or_at_stop(tasks_on):
    home = tasks_on
    with given("two shell prompts in one chat, whose calls the transcript already holds"):
        denied, allowed = payload(home, "PermissionRequest.Bash.denied.json"), payload(home, "PermissionRequest.Bash.allowed.json")
        write(denied["transcript_path"], tool_line("toolu_lab0006", "Bash", denied["tool_input"]))
        send(home, denied)
        write(denied["transcript_path"], tool_line("toolu_lab0004", "Bash", allowed["tool_input"]))
        send(home, allowed)
        assert len(open_tasks(home)) == 2
    with when("the user denies the first, and only its denial reaches the transcript"):
        write(denied["transcript_path"], result_line("toolu_lab0006", "the lab host says no", is_error=True))
    with then("the list reads it and shows that question done ok, and the other still open"):
        found = {task["title"]: task for task in listed(home)}
        assert found["Allow Bash: Make a denied file"]["outcome"] == "ok"
        assert found["Allow Bash: Make an allowed file"]["state"] == "waiting_on_you"
    with when("the chat stops"):
        send(home, payload(home, "Stop.session_crons.json", session_id=SENDER, session_crons=[]))
    with then("the open question closes as gone"):
        found = {task["title"]: task for task in listed(home)}
        assert (found["Allow Bash: Make an allowed file"]["state"],
                found["Allow Bash: Make an allowed file"]["outcome"]) == ("done", "gone")


def test_a_subagents_prompt_stays_open_through_the_main_chat_and_closes_at_its_own_stop(tasks_on):
    home = tasks_on
    with given("a subagent asks to run a shell command"):
        send(home, payload(home, "PermissionRequest.Bash.subagent.json"))
        (task,) = listed(home)
        assert task["state"] == "waiting_on_you" and task["opened_by"] == HELPER
    with when("the main chat stops and the user types a new prompt"):
        send(home, payload(home, "Stop.session_crons.json", session_crons=[]))
        send(home, payload(home, "UserPromptSubmit.cross_session.idle.named.json", prompt="next step"))
    with then("the subagent's question still needs you"):
        assert listed(home)[0]["state"] == "waiting_on_you"
    with when("the subagent stops"):
        send(home, payload(home, "SubagentStop.first.json"))
    with then("its question is done"):
        assert listed(home)[0]["state"] == "done"


def test_a_main_chat_prompt_closes_when_the_user_types_again(tasks_on):
    home = tasks_on
    with given("a shell prompt in the main chat"):
        send(home, payload(home, "PermissionRequest.Bash.denied.json"))
    with when("an idle notice from another chat arrives as a prompt"):
        send(home, payload(home, "UserPromptSubmit.cross_session.idle.json"))
    with then("the question still needs you, since no one typed"):
        assert listed(home)[0]["state"] == "waiting_on_you"
    with when("a relay from another session, a system reminder and restart's resume line arrive as prompts"):
        with open(os.path.join(PLUGIN, "parts", "restart", "text", "resume.md"), encoding="utf-8") as handle:
            resumed = handle.read().split(":", 1)[0] + ": this chat was restarted."
        for words in ("Another Claude session sent this: check the build", "\n<system-reminder>note</system-reminder>",
                      resumed):
            send(home, payload(home, "UserPromptSubmit.cross_session.idle.json", prompt=words))
    with then("the question still needs you, since none of them is the user's answer"):
        assert listed(home)[0]["state"] == "waiting_on_you"
    with when("the user types a new prompt instead of answering"):
        send(home, payload(home, "UserPromptSubmit.cross_session.idle.json", prompt="leave it, do the docs"))
    with then("the question is done"):
        assert listed(home)[0]["state"] == "done"


def test_a_message_sent_with_notify_when_idle_waits_on_that_chat_until_it_replies(tasks_on):
    home = tasks_on
    with when("a chat sends a message with no notify_when_idle"):
        send(home, payload(home, "PostToolUse.SendMessage.plain.json"))
    with then("nothing waits"):
        assert listed(home) == []
    with when("it sends one with notify_when_idle"):
        sent = payload(home, "PostToolUse.SendMessage.notify.json")
        send(home, sent)
    with then("a wait on that chat opens, named by the message summary"):
        task = by_key(home)[sent["tool_use_id"]]
        assert (task["kind"], task["state"]) == ("wait", "waiting_on_chat")
        assert task["title"] == "PING please check the build" and task["waits_on"] == "uds:/tmp/cc-socks/1001.sock"
    with when("the other chat's reply arrives as a prompt"):
        send(home, payload(home, "UserPromptSubmit.cross_session.reply.json"))
    with then("the wait is done ok"):
        task = by_key(home)[sent["tool_use_id"]]
        assert (task["state"], task["outcome"]) == ("done", "ok")


@pytest.mark.parametrize("sent, notice", [
    ("PostToolUse.SendMessage.notify.json", "UserPromptSubmit.cross_session.idle.json"),
    ("PostToolUse.SendMessage.notify.named.json", "UserPromptSubmit.cross_session.idle.named.json"),
])
def test_a_wait_closes_on_the_idle_notice_by_address_or_by_name(tasks_on, sent, notice):
    home = tasks_on
    with given("a chat waits on another chat"):
        message = payload(home, sent)
        send(home, message)
        assert by_key(home)[message["tool_use_id"]]["state"] == "waiting_on_chat"
    with when("the idle notice for that chat arrives"):
        send(home, payload(home, notice))
    with then("the wait is done ok"):
        assert by_key(home)[message["tool_use_id"]]["outcome"] == "ok"


def test_a_reply_no_prompt_hook_saw_closes_the_wait_from_the_transcript(tasks_on):
    home = tasks_on
    with given("a chat waits on another chat"):
        sent = payload(home, "PostToolUse.SendMessage.notify.json")
        send(home, sent)
    with when("the reply reaches the transcript as a queued prompt, with no prompt hook"):
        reply = payload(home, "UserPromptSubmit.cross_session.reply.json")["prompt"]
        write(sent["transcript_path"], json.dumps({"type": "attachment", "attachment": {
            "type": "queued_command", "prompt": reply}}) + "\n")
    with then("the wait is done ok"):
        assert by_key(home)[sent["tool_use_id"]]["outcome"] == "ok"


def test_a_second_wait_on_a_chat_stays_open_until_that_chat_says_something_new(tasks_on):
    home = tasks_on
    with given("a chat waits on another chat, whose reply closes the wait and then stands in the transcript"):
        first = payload(home, "PostToolUse.SendMessage.notify.json")
        send(home, first)
        reply = payload(home, "UserPromptSubmit.cross_session.reply.json")
        send(home, reply)
        line = json.dumps({"type": "user", "message": {"role": "user", "content": reply["prompt"]}}) + "\n"
        write(first["transcript_path"], line)
    with when("in the turn of that reply the chat sends a second message, and then stops"):
        second = dict(first, tool_use_id="toolu_second")
        send(home, second)
        stop = payload(home, "Stop.session_crons.json", session_id=first["session_id"], background_tasks=[],
                       session_crons=[], transcript_path=first["transcript_path"])
        send(home, stop)
    with then("the first wait is done, and the second one still waits"):
        assert by_key(home)[first["tool_use_id"]]["outcome"] == "ok"
        assert by_key(home)["toolu_second"]["state"] == "waiting_on_chat"
    with when("the other chat replies once more"):
        with open(first["transcript_path"], "a", encoding="utf-8") as handle:
            handle.write(line)
    with then("the second wait is done too"):
        assert by_key(home)["toolu_second"]["outcome"] == "ok"


def test_the_open_tasks_of_a_killed_chat_close_and_a_chat_hub_has_no_record_of_keeps_its_own(tasks_on):
    home = tasks_on
    running = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    ids = {name: f"00000000-0000-4000-8000-0000000000{number}" for name, number in
           (("killed", "c1"), ("running", "c2"), ("unknown", "c3"), ("damaged", "c4"))}
    try:
        with given("four chats each with a permission prompt, a background shell and a wait on another chat"):
            for name, session in ids.items():
                send(home, payload(home, "PermissionRequest.Bash.denied.json", session_id=session))
                send(home, payload(home, "PostToolUse.Bash.background.json", session_id=session,
                                   tool_response={"backgroundTaskId": "shell-" + name}))
                send(home, payload(home, "PostToolUse.SendMessage.notify.json", session_id=session,
                                   tool_use_id="wait-" + name))
        with and_("hub holds a record of a process that is gone, of one that runs, none, and one with no process"):
            sys.path.insert(0, os.path.join(PLUGIN, "lib"))
            from hub import sessions
            alive = {"pid": running.pid, "start": sessions.process_info(running.pid)["start"]}
            for name, process in (("killed", dict(alive, start="us:1.000000")), ("running", alive),
                                  ("unknown", None), ("damaged", {"pid": None, "start": None})):
                path = os.path.join(home.state, "sessions", ids[name] + ".json")
                if process:
                    home.write_json(path, {"session": ids[name], **process})
                elif os.path.exists(path):
                    os.unlink(path)
        with when("the list is read 60 days later, with no event of any of them in between"):
            home.env["HUB_NOW"] = str(NOON + 60 * 86400)
            found = listed(home)
        with then("the killed chat's three tasks are gone, and every other chat's are still open"):
            states = {name: sorted(task["state"] for task in found if task["owner"]["session"] == session)
                      for name, session in ids.items()}
            still_open = ["running", "waiting_on_chat", "waiting_on_you"]
            assert states == {"killed": ["done"] * 3, "running": still_open, "unknown": still_open,
                              "damaged": still_open}
            assert {task["outcome"] for task in found if task["owner"]["session"] == ids["killed"]} == {"gone"}
    finally:
        running.stdin.close()
        running.wait(timeout=10)


def test_timers_follow_the_stop_list(tasks_on):
    home = tasks_on
    with when("a Stop lists a one-shot and a recurring timer"):
        stop = payload(home, "Stop.session_crons.json")
        send(home, stop)
    with then("each is a held timer named by its prompt, with its schedule"):
        found = by_key(home)
        assert {key: (task["kind"], task["state"], task["title"], task["detail"]) for key, task in found.items()} == {
            "cron-0b127d7d": ("timer", "held", "Send the public steps", "0 7 * * *"),
            "cron-a5b221a9": ("timer", "held", "Look at the queue", "*/10 * * * *")}
    with when("a Stop with no session_crons field arrives"):
        older = dict(stop)
        del older["session_crons"]
        send(home, older)
    with then("nothing closes"):
        assert {task["state"] for task in listed(home)} == {"held"}
    with when("the recurring timer is no longer listed"):
        send(home, dict(stop, session_crons=stop["session_crons"][:1]))
    with then("it was deleted, so it is done stopped"):
        task = by_key(home)["cron-a5b221a9"]
        assert (task["state"], task["outcome"]) == ("done", "stopped")
    with when("the one-shot timer is no longer listed"):
        send(home, dict(stop, session_crons=[]))
    with then("it fired, so it is done ok"):
        task = by_key(home)["cron-0b127d7d"]
        assert (task["state"], task["outcome"]) == ("done", "ok")


def test_session_end_closes_the_chats_questions_waits_and_timers_as_gone(tasks_on):
    home = tasks_on
    with given("a chat with a question, a wait and a timer"):
        chat = {"session_id": SENDER}
        send(home, payload(home, "Stop.session_crons.json", **chat))
        send(home, payload(home, "PermissionRequest.Bash.denied.json"))
        send(home, payload(home, "PostToolUse.SendMessage.notify.json"))
        assert len(open_tasks(home)) == 4
    with when("the chat ends"):
        end = payload(home, "Stop.session_crons.json", hook_event_name="SessionEnd", reason="other", **chat)
        for field in ("background_tasks", "session_crons", "stop_hook_active", "last_assistant_message"):
            end.pop(field)
        send(home, end)
    with then("all four are done and gone"):
        assert {(task["state"], task["outcome"]) for task in listed(home)} == {("done", "gone")}


def test_a_timer_listed_again_after_the_chat_is_resumed_is_held_again(tasks_on):
    home = tasks_on
    with given("a chat with a one-shot and a recurring timer, which ends, so both close as gone"):
        stop = payload(home, "Stop.session_crons.json")
        send(home, stop)
        end = dict(stop, hook_event_name="SessionEnd", reason="other")
        for field in ("background_tasks", "session_crons", "stop_hook_active", "last_assistant_message"):
            end.pop(field)
        send(home, end)
        assert {(task["state"], task["outcome"]) for task in listed(home)} == {("done", "gone")}
    with when("the chat is resumed and its next Stop lists the same timers"):
        send(home, stop)
    with then("both are held again"):
        assert {key: (task["state"], task["outcome"], task["ended"]) for key, task in by_key(home).items()} == {
            "cron-0b127d7d": ("held", None, None), "cron-a5b221a9": ("held", None, None)}
    with when("the recurring timer is deleted, and one more Stop still lists it"):
        send(home, dict(stop, session_crons=stop["session_crons"][:1]))
        send(home, stop)
    with then("it stays done stopped, since only a timer closed as gone opens again"):
        task = by_key(home)["cron-a5b221a9"]
        assert (task["state"], task["outcome"]) == ("done", "stopped")


def test_half_an_emoji_in_a_command_and_a_line_separator_in_a_notice_stop_no_task(tasks_on):
    home = tasks_on
    with when("Claude Code asks to run a command that was cut in the middle of an emoji"):
        ask = payload(home, "PermissionRequest.Bash.allowed.json")
        ask["tool_input"] = dict(ask["tool_input"], command="echo \ud83d")
        send(home, ask)
    with then("the question needs you, with no error"):
        (task,) = listed(home)
        assert task["state"] == "waiting_on_you"
    with when("the command runs"):
        ran = payload(home, "PostToolUse.Bash.allowed.json")
        send(home, dict(ran, tool_input=ask["tool_input"]))
    with then("the question is done ok"):
        assert [(task["state"], task["outcome"]) for task in listed(home)] == [("done", "ok")]
    with given("a running background agent"):
        launch = payload(home, "PostToolUse.Agent.background.json")
        send(home, launch)
    with when("its notice reaches only the transcript, with a U+2028 line separator written as itself"):
        text = notice(home, "a2a7db315f2641a17", "completed")["prompt"] + "\u2028more"
        line = {"type": "attachment", "attachment": {"type": "queued_command", "prompt": text}}
        with open(launch["transcript_path"], "a", encoding="utf-8") as handle:
            handle.write(json.dumps(line, ensure_ascii=False) + "\n")
    with then("the list reads the whole line and shows the agent done ok"):
        assert by_key(home)["a2a7db315f2641a17"]["outcome"] == "ok"


def test_a_subagent_stop_closes_a_shell_that_subagent_started_once_it_is_no_longer_listed(tasks_on):
    home = tasks_on
    with given("a subagent starts a background shell"):
        send(home, payload(home, "PostToolUse.Bash.subagent_background.json"))
    with when("the subagent stops while the shell still runs"):
        send(home, payload(home, "SubagentStop.first.json"))
    with then("the shell keeps running"):
        assert by_key(home)["bthrzux39"]["state"] == "running"
    with when("the subagent stops again and the list no longer holds the shell"):
        send(home, payload(home, "SubagentStop.second.json"))
    with then("the shell is done and gone"):
        task = by_key(home)["bthrzux39"]
        assert (task["state"], task["outcome"]) == ("done", "gone")


def test_the_view_and_brief_put_what_needs_you_first(tasks_on):
    home = tasks_on
    with given("a question, a running shell, a wait and a timer"):
        chat = {"session_title": "DOCS", "session_id": SENDER}
        send(home, payload(home, "Stop.session_crons.json", **chat, session_crons=[
            {"id": "0b127d7d", "schedule": "0 7 * * *", "recurring": False, "prompt": "Send the public steps"}]))
        send(home, payload(home, "PermissionRequest.Bash.denied.json", **chat))
        send(home, payload(home, "PostToolUse.Bash.background.json", session_title="WEB"))
        send(home, payload(home, "PostToolUse.SendMessage.notify.json", **chat))
    with then("the groups come in order: needs you, running, waits on a chat, held"):
        plain = view(home, "--plain", "--width", "60")
        order = [plain.index(label) for label in ("NEEDS YOU  1", "RUNNING  1", "WAITS ON A CHAT  1", "HELD  1")]
        assert order == sorted(order) and all(len(line) <= 60 for line in plain.splitlines()), plain
        assert not any(glyph in plain for glyph in GLYPHS + "…‖")
    with and_("the drawn view marks each group with its glyph"):
        drawn = view(home, "--width", "100")
        assert all(glyph in drawn for glyph in "?▶…‖")
    with and_("the brief names the question first, and its counts add the new states"):
        brief = view(home, "--brief").splitlines()
        assert brief[0] == "Needs you 1: Allow Bash: Make a denied file (DOCS)"
        assert brief[-1] == "Running 1 · done today 0 · needs you 1 · waits on a chat 1 · held 1"


@pytest.mark.parametrize("record", ["{not json", "[1, 2]"])
def test_a_bad_chat_record_still_lets_a_question_run(tasks_on, record):
    home = tasks_on
    with given("hub's record of the asking chat is damaged"):
        folder = os.path.join(home.state, "sessions")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, f"{SENDER}.json"), "w") as handle:
            handle.write(record)
    with when("that chat opens a question dialog with no title in the hook input"):
        result = send(home, payload(home, "PreToolUse.AskUserQuestion.json"))
    with then("the dialog runs"):
        assert result.ran
    with and_("the same chat's next prompt runs through every part without an error"):
        prompt(home, "Go on.", session=SENDER)


# A made-up value that stands in for a key typed into a command. It is in no title, no task file and no view.
TYPED = "made-up-value"
TYPED_COMMANDS = [
    ("settings and a quoted flag", f"WATER_KEY={TYPED} ./water-plan.sh --order '{TYPED}'", "water-plan.sh"),
    ("cd first", f"cd garden && ./water-plan.sh --key {TYPED}", "water-plan.sh"),
    ("export on a line of its own", f"export WATER_KEY={TYPED}\n./water-plan.sh", "water-plan.sh"),
    ("a comment line first", f"# water the beds with {TYPED}\n./water-plan.sh", "water-plan.sh"),
    ("a subshell", f"(cd garden; WATER_KEY={TYPED} bin/water-plan.sh)", "water-plan.sh"),
    ("a for loop", f"for bed in north south; do WATER_KEY={TYPED} ./water-plan.sh $bed; done", "water-plan.sh"),
    ("a redirect first", f"2>/dev/null WATER_KEY={TYPED} ./water-plan.sh", "water-plan.sh"),
    ("wrappers and their options", f"sudo -u gardener timeout 30 caffeinate -i -w 4242 nohup env -u HOME "
                                   f"SEED_KEY={TYPED} /usr/local/bin/seed-order --now &", "seed-order"),
    ("only settings", f"WATER_KEY={TYPED}", ""),
    ("an open quote", f'WATER_KEY="{TYPED} ./water-plan.sh', ""),
    ("a backslash line break after cd", f"cd garden && \\\nWATER_KEY={TYPED} ./water-plan.sh", "water-plan.sh"),
    ("a backslash line break after a wrapper", f"timeout 30 \\\nWATER_KEY={TYPED} ./water-plan.sh", "water-plan.sh"),
    ("a heredoc of notes before the command", f": <<'NOTE'\n{TYPED} is the water key\nNOTE\n./water-plan.sh", ""),
    ("a long option with its value apart", f"sudo --user {TYPED} ./water-plan.sh", "water-plan.sh"),
    ("an added setting", f"WATER_KEY+={TYPED} ./water-plan.sh", "water-plan.sh"),
    ("an array setting", f"BEDS[0]={TYPED} ./water-plan.sh", "water-plan.sh"),
    ("a quoted first word with a space", f"'{TYPED} more' ./water-plan.sh", ""),
    ("a URL with a password first", f"https://gardener:{TYPED}@seeds.example.com", ""),
    ("a process substitution first", f"<(echo {TYPED}) ./water-plan.sh", ""),
    ("an option first", f"-{TYPED} ./water-plan.sh", ""),
    ("an array setting then a command", f"KEYS=(sk-{TYPED}-123 other); ./water-plan.sh", ""),
    ("a quoted array setting before the command", f'KEYS=("sk-{TYPED}-123") ./water-plan.sh', ""),
    ("an added array", f"arr+=(sk-{TYPED}-123)", ""),
    ("an array over several lines", f"KEYS=(\n  sk-{TYPED}-123\n  other\n)\n./water-plan.sh", ""),
    ("a heredoc after $#", f"[ $# -gt 0 ] || cat <<EOF\nUsage:\nsk-{TYPED}-123\nEOF", ""),
    ("a heredoc after ${#", f"COUNT=${{#ITEMS[@]}} ./seed-order.sh <<EOF\nsk-{TYPED}-123\nEOF", ""),
    ("a heredoc after a URL fragment",
     f"URL=https://garden.example/#/login ./garden-sensor-job.sh <<'EOF'\nsk-{TYPED}-123\nEOF", "garden-sensor-job.sh"),
    ("a heredoc after an ANSI-C quote", f"X=$'a\\'b' <<EOF\nNote it's:\nsk-{TYPED}-123\nEOF", ""),
    ("a default value with spaces", f"TOKEN=${{TOKEN:-a sk-{TYPED}-123 b}} ./water-plan.sh", ""),
    ("a default value with a space at its end", f"MSG=${{MSG:-Deploy sk-{TYPED}-123}} ./seed-order.sh", ""),
    ("a backtick setting with spaces", f"TOKEN=`echo sk-{TYPED}-123 | tr -d x` ./water-plan.sh", ""),
    ("a second backtick setting", f"OUT=`date` LABEL=`echo sk-{TYPED}-123` ./water-plan.sh", ""),
    ("escaped brackets in a test", f'[ \\( "sk-{TYPED}-123" = "$T" \\) ] && ./water-plan.sh', ""),
    ("env with a split string", f"env -S sk-{TYPED}-123 ./water-plan.sh", "water-plan.sh"),
    ("sudo with a login class", f"sudo -c sk-{TYPED}-123 ./water-plan.sh", "water-plan.sh"),
    ("time with an output file", f"time -o sk-{TYPED}-123 ./water-plan.sh", "water-plan.sh"),
    ("a lone carriage return in a setting", f"X=1\rsk-{TYPED}-123 ./garden-sensor-job.sh", "garden-sensor-job.sh"),
    ("a closing brace in quotes before a default value", f"X='}}'${{A:-a sk-{TYPED}-123 b}} ./water-plan.sh", ""),
    ("a case pattern with a bar", f"case bed in north|sk-{TYPED}-123) ./water-plan.sh;; esac", ""),
    ("a double bracket test with &&", f"[[ -n bed && sk-{TYPED}-123 == x ]] && ./water-plan.sh", "water-plan.sh"),
    ("a double bracket test with a regex group", f"[[ bed =~ (sk-{TYPED}-123) ]] && ./seed-order.sh", "seed-order.sh"),
    ("quotes inside a command substitution in quotes", f'X="$(echo "a sk-{TYPED}-123 b")" ./water-plan.sh', ""),
    ("arithmetic", f"(( sk-{TYPED}-123 > 1 )) && ./water-plan.sh", ""),
    ("brace expansion in a wrapper option", f"sudo -u {{gardener,root}} sk-{TYPED}-123", ""),
    ("an escaped backslash before a space", f"X=a\\\\ sk-{TYPED}-123", ""),
    ("a redirect between a wrapper's number and the program", f"timeout 30 > water.log ./water-plan.sh sk-{TYPED}-123",
     "water-plan.sh"),
    ("a process substitution after a set-up command", f"source <(./seed-order.sh) sk-{TYPED}-123", ""),
    ("short options in one word, the last one taking a value", f"env -iS sk-{TYPED}-123 ./seed-order.sh",
     "seed-order.sh"),
    ("nested brackets in an array setting", f"BEDS[[]=1 sk-{TYPED}-123 ]=2 ./garden-sensor-job.sh", ""),
    ("a ]] inside a regex group", f"[[ bed =~ ( ]] )|( sk-{TYPED}-123 ) ]] && ./water-plan.sh", ""),
    ("a ]] after a bar in a regex", f"[[ bed =~ a|]]|sk-{TYPED}-123 ]] || ./water-plan.sh", ""),
    ("a ]] right after a regex group", f"[[ bed =~ (a)]]|sk-{TYPED}-123 ]] || ./water-plan.sh", ""),
    ("a # and a ]] inside a regex group", f"[[ bed =~ ( #(\n ) ]] && sk-{TYPED}-123 ) ]] || ./water-plan.sh", ""),
    ("a regex with a bar", f"[[ bed =~ north|sk-{TYPED}-123 ]] && ./water-plan.sh", "water-plan.sh"),
]


def typed_value_places(home, names):
    """Each task file and each view of the task list that holds the typed value."""
    places = []
    for folder, _dirs, files in os.walk(store(home)):
        for name in files:
            with open(os.path.join(folder, name), "rb") as handle:
                if TYPED.encode() in handle.read():
                    places.append(os.path.relpath(os.path.join(folder, name), store(home)))
    views = [("tasks",), ("tasks", "--plain"), ("tasks", "--json"), ("tasks", "--brief"), ("tasks", "done")]
    views += [("tasks", "show", name) for name in names]
    places += [" ".join(args) for args in views if TYPED in home.step(*args).stdout]
    return places


@pytest.mark.parametrize("command, program", [case[1:] for case in TYPED_COMMANDS],
                         ids=[case[0] for case in TYPED_COMMANDS])
def test_a_typed_command_never_reaches_the_task_list_which_still_names_the_program(tasks_on, command, program):
    home = tasks_on
    with given("a chat starts a background shell and asks to run the same command, both with no description"):
        send(home, payload(home, "PostToolUse.Bash.background.json", tool_use_id="toolu_lab0101",
                           tool_input={"command": command, "run_in_background": True},
                           tool_response={"backgroundTaskId": "bwaterplan1"}))
        send(home, payload(home, "PermissionRequest.Bash.allowed.json", tool_input={"command": command}))
    with then("the job is named by its program, or by its key when the command names none"):
        found = by_key(home)
        assert found["bwaterplan1"]["title"] == (program or "bwaterplan1")
    with and_("the prompt says which program asks, or only the tool when the command names none"):
        (prompt_task,) = [task for task in found.values() if task["kind"] == "question"]
        assert prompt_task["title"] == (f"Allow Bash: {program}" if program else "Bash")
    with and_("the typed value is in no task file, and not in the list, the brief or any task shown"):
        names = [task["title"] for task in found.values()] + list(found)
        assert typed_value_places(home, names) == []


def test_the_recorded_monitor_loop_with_no_description_is_named_by_its_first_program(tasks_on):
    home = tasks_on
    with given("the recorded Monitor call, a for loop, sent with no description"):
        monitor = payload(home, "PostToolUse.Monitor.json")
        monitor["tool_input"] = {key: value for key, value in monitor["tool_input"].items() if key != "description"}
        send(home, monitor)
    with then("the job is named echo, the first program the loop runs, and not by the loop's keyword"):
        assert by_key(home)["bmxlmw3bp"]["title"] == "echo"


@pytest.mark.parametrize("url, what", [
    (f"https://gardener:{TYPED}@seeds.example.com/orders/{TYPED}/list?token={TYPED}", "Allow WebFetch: seeds.example.com"),
    (f"no-scheme/{TYPED}", "WebFetch"),
    (f"https://seeds.example.com;{TYPED}/orders", "WebFetch"),
    (f"https://seeds.example.com\\@{TYPED}/orders", "WebFetch"),
    (f"https://seeds.example.com\t{TYPED}/orders", "WebFetch"),
    (f"https://[2001:db8::1]/orders/{TYPED}", "Allow WebFetch: 2001:db8::1"),
], ids=["a URL with a password and a token path", "a URL with no host", "a semicolon in the host",
        "a backslash before an at sign", "a tab in the host", "an IPv6 host"])
def test_a_fetch_prompt_names_only_the_host_of_its_url(tasks_on, url, what):
    home = tasks_on
    with given("a chat asks to fetch a page, with no description"):
        ask = payload(home, "PermissionRequest.Bash.allowed.json", tool_name="WebFetch",
                      tool_input={"url": url, "prompt": "List the seed orders."})
        send(home, ask)
    with then("the prompt names the host only, or only the tool when the URL has no plain host"):
        (task,) = listed(home)
        assert task["title"] == what
    with and_("the password and the token path are in no task file and in no view"):
        assert typed_value_places(home, [task["title"], task["id"]]) == []


MEGABYTE = 1024 * 1024


def timed_background_shell(home, task_id, command):
    """Seconds the hook takes to record a background shell with this command and no description."""
    started = time.monotonic()
    send(home, payload(home, "PostToolUse.Bash.background.json", tool_use_id=f"toolu_{task_id}",
                       tool_input={"command": command, "run_in_background": True},
                       tool_response={"backgroundTaskId": task_id}))
    return time.monotonic() - started


@pytest.mark.parametrize("command", [
    "./compost-turn --notes '" + "turn the heap " * (MEGABYTE // 14) + "'",
    "./compost-turn " + "c" * MEGABYTE,
], ids=["a 1 MB quoted note", "a 1 MB word"])
def test_a_one_megabyte_command_is_named_within_five_seconds(tasks_on, command):
    home = tasks_on
    with given("a background shell with a short command, timed as the baseline"):
        short = timed_background_shell(home, "bshort1", "./compost-turn")
    with when("a background shell runs a 1 MB command with no description"):
        huge = timed_background_shell(home, "bhuge1", command)
    with then("the hook takes less than five seconds longer than for the short command"):
        assert huge - short < 5.0
    with and_("the job is still named by its program"):
        assert by_key(home)["bhuge1"]["title"] == "compost-turn"
