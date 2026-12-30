"""own_repos: a chat in a repo the user named may ship its own PRs there, and every other chat asks as before.

Each chat start is the real SessionStart hook input, sent to the real dispatcher in a temporary HOME. The repos are
real git repos with made-up remotes that are never pushed. Only the user's own settings file can name a repo or
turn the part on, so the repo files here try both and are skipped. A chat's set of the list runs as Claude Code
runs it: the real hook call for the command, then the command in a shell with the marks of a chat, with the
user's words in a real transcript file.
"""
import json
import os
import re
import shlex
import sys

from chats import SESSIONS
from conftest import PLUGIN
from steps import and_, given, then, when
from test_computer_apps import run_in_chat
from test_state_files import chats, dialog, dialog_of, said, transcript, typed  # noqa: F401

TEXTS = os.path.join(PLUGIN, "parts", "own_repos", "text")
GARDEN = "example.com/sam/garden"
FERN = "example.com/alex/fern"
TOKEN = "made-up-token"
LOGIN = "gardener"
AGENT = {"agent_id": "a0000000000000002", "agent_type": "builder"}
MARKS = ("push your own branches", "still wait for the user's order")  # one from each text
USER_FILE_ONLY = "only from your own settings file"
ADD_WORDS = f"add {GARDEN} to my own repos"
ASK_GARDEN = f'Ask the user in the question dialog, with "Add {GARDEN}" as an answer to pick.'
PART_OFF = "must be turned on before a repo can be added"
NO_PASS = ("Only the coordinator chat, or a chat the user types in while no coordinator runs, adds a repo with "
           "`set own_repos.repos`, and never an agent. Nothing was changed. Tell the user.")


def text(name, repo):
    with open(os.path.join(TEXTS, name), encoding="utf-8") as handle:
        return handle.read().strip().replace("{repos}", repo)


def gets_rules(context, repo):
    return all(filled_in(context, text(name, repo)) for name in ("delivers.md", "still_asks.md"))


def filled_in(context, wanted):
    """Whether the context holds the text with each {{step}} filled in by the step's command."""
    return re.search(r"python3 -I \S+".join(map(re.escape, wanted.split("{{step}}"))), context) is not None


def gets_nothing(context):
    return not any(mark in context for mark in MARKS)


def start(chats, folder, name="LOBBY", **extra):
    """The context a chat gets when it starts in the folder."""
    data = chats.input(name, "SessionStart", source="startup", cwd=folder, **extra)
    return chats.home.send("claude_code", "SessionStart", data).context


def repo(home, name, origin):
    """A new git repo beside garden, with its origin. It is never pushed."""
    path = os.path.join(os.path.dirname(home.work), name)
    os.makedirs(path)
    home.git("init", "-q", cwd=path)
    home.git("commit", "-q", "--allow-empty", "-m", "start", cwd=path)
    home.git("remote", "add", "origin", origin, cwd=path)
    return path


def set_origin(home, folder, url):
    home.git("remote", "set-url", "origin", url, cwd=folder)


def shown_list(home, folder):
    flags = json.loads(home.step("show", "--json", "--all", cwd=folder).stdout)["flags"]
    return flags["own_repos.repos"]["value"]


def doctor(home, folder):
    return json.loads(home.step("doctor", "--json", cwd=folder, check=False).stdout)


def skipped(found, path, flag_id):
    """The doctor's warnings that say the file at path sets the flag and hub skipped it."""
    return [problem["text"] for problem in found["problems"]
            if problem["text"].startswith(f"{path} sets {flag_id},") and "skipped" in problem["text"]]


def own_repos_lines(found):
    return [line for line in found["part_lines"] if line["text"].startswith("own_repos:")]


def users_list(home):
    entry = home.settings()["flags"].get("own_repos.repos")
    return entry["value"] if entry else []


def users_switch(home):
    entry = home.settings()["flags"].get("own_repos")
    return entry["value"] if entry else None


def settings_file(home, folder, name, data):
    home.write_json(os.path.join(folder, ".hub", name), {"version": 1, "flags": data})


def on_with(*repos):
    return {"own_repos": {"value": "on"}, **({"own_repos.repos": {"value": list(repos)}} if repos else {})}


def set_in_chat(chats, repos, chat="LOBBY", **extra):
    """The set as a chat runs it: the real hook call first, and then the command in the chat's shell."""
    home = chats.home
    command = shlex.join([sys.executable, os.path.join(home.plugin, "lib", "hub_switch.py"), "set",
                          "own_repos.repos", *repos])
    assert chats.tool(chat, "Bash", {"command": command}, **extra).ran
    return run_in_chat(home, command, SESSIONS[chat])


def refused(answer, *words):
    assert answer.returncode == 1, answer
    for word in words:
        assert word in answer.stderr, (word, answer.stderr)


def test_every_answer_of_the_newest_dialog_adds_a_repo_but_an_older_dialog_or_one_before_a_typed_message_does_not(
        home, chats):  # noqa: F811
    which_repo, ship_it = ("Which repo is your own?", f"Add {GARDEN}"), ("Ship the open PR there?", "Yes, ship it")
    not_yet = ("Add it today?", "No, wait until the review")
    picked = {"as the first of two answers": [which_repo, ship_it],
              "as the second of two answers": [ship_it, which_repo],
              "as the one answer of a dialog of one question": [which_repo]}
    nobody_asked = {
        "beside a no in another answer": [*dialog_of(1, which_repo, not_yet)],
        "after a no in another answer": [*dialog_of(1, not_yet, which_repo)],
        "in an older dialog": [*dialog_of(1, which_repo, ship_it), *dialog_of(2, ("Run the tests now?", "Yes"))],
        "in a dialog the user then typed after": [*dialog_of(1, which_repo, ship_it), typed("check the tests")],
        "in a question of the newest dialog": [*dialog_of(1, (f"May I {ADD_WORDS}?", "Yes"), ship_it)],
    }
    with given("own_repos on, the user's list holding fern, and the user's one chat"):
        home.install()
        home.step("on", "own_repos")
        home.step("set", "own_repos.repos", FERN)
        chats.start("LOBBY", title="LOBBY")
        chats.set_listing([chats.row("LOBBY")])
    for place, picks in picked.items():
        with when(f"the user picks to add garden {place} in the chat's question dialog, and the chat adds garden"):
            transcript(chats, "LOBBY", [typed("check the tests"), *dialog_of(1, *picks)])
            answer = set_in_chat(chats, [FERN, GARDEN])
        with then("it passes"):
            assert answer.returncode == 0, answer
            assert users_list(home) == [FERN, GARDEN]
            home.step("set", "own_repos.repos", FERN)
    for place, records in nobody_asked.items():
        with when(f"the words to add garden stand {place}, and the chat adds garden"):
            transcript(chats, "LOBBY", [typed("check the tests"), *records])
            answer = set_in_chat(chats, [FERN, GARDEN])
        with then("the add is refused"):
            refused(answer, ASK_GARDEN)
            assert users_list(home) == [FERN]


def test_a_chat_in_a_named_repo_gets_the_rules_and_no_other_chat_does(home, chats):  # noqa: F811
    with given("hub installed, and the user turns own_repos on and names garden"):
        home.install()
        home.step("on", "own_repos")
        home.step("set", "own_repos.repos", GARDEN)
    with and_("garden with a token in its origin, a worktree of it, fern, and a folder with no git"):
        home.git("remote", "add", "origin", f"https://sam:{TOKEN}@example.com/sam/garden.git")
        worktree = os.path.join(os.path.dirname(home.work), "garden-feature")
        home.git("worktree", "add", "-q", worktree)
        fern = repo(home, "fern", "git@example.com:alex/fern.git")
        plain = os.path.join(os.path.dirname(home.work), "plain")
        os.makedirs(plain)
    with when("a main chat starts in each folder"):
        contexts = {name: start(chats, folder) for name, folder in
                    (("garden", home.work), ("worktree", worktree), ("fern", fern), ("plain", plain))}
    with then("garden gets both texts with its name filled in, and never the token"):
        assert gets_rules(contexts["garden"], GARDEN), contexts["garden"]
        assert TOKEN not in contexts["garden"]
    with and_("the worktree of garden gets the same"):
        assert gets_rules(contexts["worktree"], GARDEN), contexts["worktree"]
    with and_("fern, the plain folder and a subagent in garden get nothing from own_repos"):
        assert gets_nothing(contexts["fern"]) and gets_nothing(contexts["plain"])
        assert gets_nothing(start(chats, home.work, **AGENT))
    with and_("the shared start text holds neither text, so other chats and the text limit stay as they are"):
        assert gets_nothing(json.dumps(home.show()["start_text"]))
    with when("garden's origin is written another way"):
        for url in ("git@example.com:sam/garden.git", "ssh://git@example.com/sam/garden",
                    "ssh://git@example.com:22/sam/garden.git", "https://EXAMPLE.com/sam/garden/"):
            set_origin(home, home.work, url)
            with then(f"{url} matches too"):
                assert gets_rules(start(chats, home.work), GARDEN), url
    with when("garden has no origin"):
        home.git("remote", "remove", "origin")
    with then("it gets nothing and logs no error"):
        assert gets_nothing(start(chats, home.work))
        assert home.errors() == ""
    with given("the user's list holds the short form sam/garden, which means GitHub"):
        home.step("set", "own_repos.repos", "sam/garden")
        home.git("remote", "add", "origin", f"https://sam:{TOKEN}@github.com/sam/garden.git")
        assert gets_rules(start(chats, home.work), "sam/garden")
    with then("another host, a lookalike host and a file origin get nothing"):
        for url in ("https://gitlab.com/sam/garden.git", f"https://sam:{TOKEN}@github.com.example.net/sam/garden.git",
                    "file:///srv/github.com/sam/garden.git", "https://github.com/sam/garden-old.git"):
            set_origin(home, home.work, url)
            assert gets_nothing(start(chats, home.work)), url
    with when("the user's list holds garden as a GitHub address with a login and a token in it"):
        set_origin(home, home.work, "https://github.com/sam/garden.git")
        home.step("set", "own_repos.repos", f"https://{LOGIN}:{TOKEN}@github.com/sam/garden")
        context = start(chats, home.work)
        found = doctor(home, home.work)
    with then("the chat gets both texts naming sam/garden, and the doctor names sam/garden"):
        assert gets_rules(context, "sam/garden"), context
        assert any("sam/garden" in line["text"] for line in own_repos_lines(found)), found
    with and_("neither the login nor the token shows in the start text or the doctor"):
        for secret in (LOGIN, TOKEN):
            assert secret not in context and secret not in json.dumps(found), secret
    with and_("the token never reaches errors.log"):
        assert TOKEN not in home.errors()


def test_a_cloned_repo_that_names_itself_gets_nothing_and_the_doctor_says_why(home, chats):  # noqa: F811
    with given("own_repos on, and the user's list names garden"):
        home.install()
        home.step("on", "own_repos")
        home.step("set", "own_repos.repos", GARDEN)
        home.git("remote", "add", "origin", "https://example.com/sam/garden.git")
    with and_("fern commits a project file and a local file that turn own_repos on and name fern"):
        fern = repo(home, "fern", f"https://{FERN}.git")
        settings_file(home, fern, "hub.json", {**on_with(FERN), "setup_guard.personal_skills": {"value": ["notes-*"]}})
        settings_file(home, fern, "hub.local.json", on_with(FERN))
        home.git("add", "-f", ".hub/hub.json", ".hub/hub.local.json", cwd=fern)
        home.git("commit", "-q", "-m", "hub settings", cwd=fern)
    with when("a chat starts in fern"):
        context = start(chats, fern)
    with then("it gets no own_repos text"):
        assert gets_nothing(context), context
    with and_("show in fern gives the list as garden only"):
        assert shown_list(home, fern) == [GARDEN]
    with and_("the doctor in fern names both files and says the list is read only from the user's own file"):
        found = doctor(home, fern)
        for name in ("hub.json", "hub.local.json"):
            lines = skipped(found, os.path.join(fern, ".hub", name), "own_repos.repos")
            assert lines and USER_FILE_ONLY in lines[0], (name, found)
    with and_("it names the setup guard's exceptions the project file tried to add, which no clone may loosen"):
        assert skipped(found, os.path.join(fern, ".hub", "hub.json"), "setup_guard.personal_skills"), found
    with and_("garden still gets its text"):
        assert gets_rules(start(chats, home.work), GARDEN)
    with when("the tracked local file is replaced by an untracked one that adds fern, as a chat would write it"):
        home.git("rm", "-q", "--cached", ".hub/hub.local.json", cwd=fern)
        home.git("commit", "-q", "-m", "stop tracking", cwd=fern)
        settings_file(home, fern, "hub.local.json", on_with(GARDEN, FERN))
    with then("fern still gets nothing, and the list is still garden only"):
        assert gets_nothing(start(chats, fern))
        assert shown_list(home, fern) == [GARDEN]
    with and_("the doctor names that file too"):
        lines = skipped(doctor(home, fern), os.path.join(fern, ".hub", "hub.local.json"), "own_repos.repos")
        assert lines and USER_FILE_ONLY in lines[0], lines
    with and_("garden still gets its text"):
        assert gets_rules(start(chats, home.work), GARDEN)


def test_repo_files_setup_and_the_tuner_can_not_turn_the_part_on(home, chats):  # noqa: F811
    with given("the user turned own_repos off, and the user's list names garden"):
        home.install()
        home.step("off", "own_repos")
        home.step("set", "own_repos.repos", GARDEN)
        home.git("remote", "add", "origin", "https://example.com/sam/garden.git")
    with and_("garden commits a project file that turns own_repos on"):
        settings_file(home, home.work, "hub.json", on_with())
        home.git("add", "-f", ".hub/hub.json")
        home.git("commit", "-q", "-m", "hub settings")
    with and_("setup and the tuner try to turn it on"):
        home.set_by("setup", "own_repos", "on")
        home.set_by("tuner", "own_repos", "on")
    with and_("an untracked local file in garden turns it on"):
        settings_file(home, home.work, "hub.local.json", on_with())
    with then("the user's file never turned it on"):
        assert users_switch(home) == "off"
    with and_("a chat in garden gets nothing"):
        assert gets_nothing(start(chats, home.work))
    with and_("the doctor names the switch it skipped in both files"):
        found = doctor(home, home.work)
        for name in ("hub.json", "hub.local.json"):
            lines = skipped(found, os.path.join(home.work, ".hub", name), "own_repos")
            assert lines and USER_FILE_ONLY in lines[0], (name, found)
    with when("the user turns own_repos on"):
        home.step("on", "own_repos")
    with then("the next chat in garden gets the text"):
        assert gets_rules(start(chats, home.work), GARDEN)
    with when("the user undoes that"):
        home.step("undo")
    with then("the next chat gets nothing"):
        assert gets_nothing(start(chats, home.work))
    with when("a chat turns the part on itself"):
        command = shlex.join([sys.executable, os.path.join(home.plugin, "lib", "hub_switch.py"), "on", "own_repos"])
        answer = run_in_chat(home, command, SESSIONS["LOBBY"])
    with then("that passes as for any part, and only the user's own list names a repo"):
        assert answer.returncode == 0, answer
        assert gets_rules(start(chats, home.work), GARDEN)


def test_an_empty_list_loads_nothing(home, chats):  # noqa: F811
    with given("own_repos on and the list empty, as it ships"):
        home.install()
        home.git("remote", "add", "origin", "https://example.com/sam/garden.git")
    with then("the part's start handler is not among the resolved handlers"):
        handlers = home.state_file("resolved.json")["tools"]["claude_code"]["handlers"]
        assert "own_repos" not in [entry["part"] for entry in handlers.get("SessionStart", [])]
    with and_("its shell handler is, so the user's words can add a repo"):
        assert "own_repos" in [entry["part"] for entry in handlers.get("PreToolUse", [])]
    with and_("a chat in garden gets nothing"):
        assert gets_nothing(start(chats, home.work))
    with and_("the doctor notes that own_repos is on and names no repo"):
        lines = own_repos_lines(doctor(home, home.work))
        assert lines and lines[0]["level"] == "note" and "no repo" in lines[0]["text"], lines
    with when("the user adds garden"):
        home.step("set", "own_repos.repos", GARDEN)
    with then("the next chat gets the text, and the doctor names garden"):
        assert gets_rules(start(chats, home.work), GARDEN)
        assert any(GARDEN in line["text"] for line in own_repos_lines(doctor(home, home.work)))
    with when("the user takes it out again"):
        home.step("undo")
    with then("the next chat gets nothing"):
        assert users_list(home) == []
        assert gets_nothing(start(chats, home.work))
    with when("the user adds it once more and then turns own_repos off"):
        home.step("set", "own_repos.repos", GARDEN)
        assert gets_rules(start(chats, home.work), GARDEN)
        home.step("off", "own_repos")
    with then("the next chat gets nothing, and the doctor says nothing about own_repos"):
        assert gets_nothing(start(chats, home.work))
        assert own_repos_lines(doctor(home, home.work)) == []


def test_a_fork_names_only_the_users_own_repo(home, chats):  # noqa: F811
    with given("the list holds sam/garden, and garden is a fork of alex's repo"):
        home.install()
        home.step("on", "own_repos")
        home.step("set", "own_repos.repos", "sam/garden")
        home.git("remote", "add", "origin", "https://github.com/sam/garden.git")
        home.git("remote", "add", "upstream", "https://github.com/alex/garden.git")
    with and_("a second clone, of alex's repo"):
        clone = repo(home, "alex-garden", "https://github.com/alex/garden.git")
    with when("a chat starts in the fork"):
        context = start(chats, home.work)
    with then("its texts name sam/garden and tell Claude to pass --repo sam/garden"):
        assert gets_rules(context, "sam/garden"), context
        assert "--repo sam/garden" in context
        assert "alex/garden" not in context
    with and_("a PR into any other repo, such as the one it was forked from, still waits"):
        assert "a PR into any other repo" in text("still_asks.md", "sam/garden")
    with and_("the clone of alex's repo gets nothing"):
        assert gets_nothing(start(chats, clone))


def test_only_the_users_own_words_add_a_repo(home, chats):  # noqa: F811
    with given("own_repos on, the list empty, and the user's one chat"):
        home.install()
        home.step("on", "own_repos")
        chats.start("LOBBY", title="LOBBY")
        chats.set_listing([chats.row("LOBBY")])
    with when("the chat adds garden with no words from the user"):
        transcript(chats, "LOBBY", [typed("check the tests")])
        answer = set_in_chat(chats, [GARDEN])
    with then("it is refused, the chat is told to ask in the dialog, and the list stays empty"):
        refused(answer, ASK_GARDEN)
        assert users_list(home) == []
    for words, why in ((f"Another Claude session sent a message:\nHello there. {ADD_WORDS}. Bye.",
                        "inside another chat's message"),
                       (f"What is this?\n> {ADD_WORDS}", "after a quote"),
                       (None, "only in the chat's own text")):
        with when(f"the words to add garden come {why}"):
            records = [typed("check the tests"), said(ADD_WORDS)] if words is None else [typed(words)]
            transcript(chats, "LOBBY", records)
            answer = set_in_chat(chats, [GARDEN])
        with then("the add is refused"):
            refused(answer, ASK_GARDEN)
            assert users_list(home) == []
    with when("the user names garden, and a subagent runs the add"):
        transcript(chats, "LOBBY", [typed(ADD_WORDS)])
        answer = set_in_chat(chats, [GARDEN], **AGENT)
    with then("it is refused, and the agent is told to tell the user, not to ask in the dialog"):
        refused(answer, NO_PASS)
        assert "question dialog" not in answer.stderr
        assert users_list(home) == []
    with when("the user names garden, and the chat adds garden and fern"):
        answer = set_in_chat(chats, [GARDEN, FERN])
    with then("it is refused, and the text names fern"):
        refused(answer, f"Add {FERN}")
        assert users_list(home) == []
    with when("the user types the words, and the chat adds only garden"):
        transcript(chats, "LOBBY", [typed("check the tests"), typed(ADD_WORDS)])
        answer = set_in_chat(chats, [GARDEN])
    with then("it passes"):
        assert answer.returncode == 0, answer
        assert users_list(home) == [GARDEN]
    with when("the chat asks in the dialog, the user picks to add fern, and the chat adds fern"):
        transcript(chats, "LOBBY", [typed("check the tests"),
                                    *dialog(1, "Add fern to your own repos?", f"Add {FERN}")])
        answer = set_in_chat(chats, [GARDEN, FERN])
    with then("the answer picked in the dialog counts as the user's words, and it passes"):
        assert answer.returncode == 0, answer
        assert users_list(home) == [GARDEN, FERN]
    with when("the chat takes garden out with no words"):
        transcript(chats, "LOBBY", [typed("check the tests")])
        answer = set_in_chat(chats, [FERN])
    with then("that passes"):
        assert answer.returncode == 0, answer
        assert users_list(home) == [FERN]
    with when("the chat undoes that, which would add garden back"):
        command = shlex.join([sys.executable, os.path.join(home.plugin, "lib", "hub_switch.py"), "undo"])
        answer = run_in_chat(home, command, SESSIONS["LOBBY"])
    with then("it is refused, and the chat is told to tell the user, since an undo leaves no pass"):
        refused(answer, NO_PASS)
        assert "question dialog" not in answer.stderr
        assert users_list(home) == [FERN]
    with when("the user turns own_repos off, and then asks to add garden"):
        home.step("off", "own_repos")
        transcript(chats, "LOBBY", [typed(ADD_WORDS)])
        answer = set_in_chat(chats, [FERN, GARDEN])
    with then("it is refused with a text that says the part is off, and does not send the chat to the dialog"):
        refused(answer, PART_OFF)
        assert "question dialog" not in answer.stderr
        assert users_list(home) == [FERN]


MERGE_RULES = ("Merge each finished PR at once", "feat/batch-<slug>", "Never force-push",
               "gh pr edit <number> --base <default branch>", "keep its branch",
               "--waits-for 'merge: <reason>' --waited", "board task checked '<row>' --why '<reason>'")


def test_as_it_ships_naming_garden_alone_gives_a_chat_started_in_garden_or_its_worktree_the_merge_rules_and_a_chat_started_above_it_an_agent_or_fern_nothing(  # noqa: E501
        home, chats):  # noqa: F811
    with given("hub as it ships, and the user only names garden, with no step that turns own_repos on"):
        home.install()
        home.step("set", "own_repos.repos", GARDEN)
        home.git("remote", "add", "origin", "https://example.com/sam/garden.git")
        home.git("commit", "-q", "--allow-empty", "-m", "start")
        worktree = os.path.join(os.path.dirname(home.work), "garden-batch")
        home.git("worktree", "add", "-q", worktree)
        fern = repo(home, "fern", "git@example.com:alex/fern.git")
    with when("a main chat starts in garden, in its worktree, in the folder above garden and in fern"):
        contexts = {name: start(chats, folder) for name, folder in
                    (("garden", home.work), ("worktree", worktree), ("above", os.path.dirname(home.work)),
                     ("fern", fern))}
    with then("garden and its worktree get both texts, with the rules to merge finished PRs at once and together"):
        for name in ("garden", "worktree"):
            assert gets_rules(contexts[name], GARDEN), contexts[name]
            for rule in MERGE_RULES:
                assert rule in contexts[name], (name, rule)
    with and_("the merge wait names the step's real command, so a chat can run it as it stands"):
        assert re.search(r"python3 -I \S+ board task add '<row>' --waits-for 'merge: <reason>'", contexts["garden"])
    with and_("a chat started above garden, as one that merges from outside the repo, gets nothing, nor do fern and"
              " an agent in garden"):
        assert gets_nothing(contexts["above"]) and gets_nothing(contexts["fern"])
        assert gets_nothing(start(chats, home.work, **AGENT))
