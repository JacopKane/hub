"""The learn skill for every user, and the zone check it runs before each write.

hub-learn turns a correction into one lasting rule in the user's own Claude
folder. It starts on, also for a user who updates, and it leaves a learn skill
of the user's own as it was. Before each write the skill runs `zone <path>
--for sync`, which answers `ok` or `ask` on its first line and writes nothing.
It answers `ask` when the file's folder is in a git repo with a remote that is
not ignored, when git can not read the folder, and when even the chat's own
memory folder would be shared. It reads the same git config as the user's own
git, included files too. A chat's GIT_DIR or locale does not change the answer.
"""
import json
import os
import re
import shlex
import shutil

from chats import Chats
from conftest import PLUGIN, Home
from steps import and_, given, then, when

GARDEN_SESSION = "00000000-0000-4000-8000-0000000000c1"
LOBBY_SESSION = "00000000-0000-4000-8000-0000000000c2"
GARDEN_REMOTE = "https://example.com/sam/garden-rules.git"
OWN_SKILL = "---\nname: learn\ndescription: Sam's own way to keep a rule about the seed order.\n---\n\nKeep it short.\n"
OWN_NOTE = "Water plan rules go under Watering.\n"
HOOKS_LINE = "~/.claude/settings.json"


def own_learn_skill(home):
    """A learn skill of the user's own, with one reference file. Returns {path: bytes} of every file in it."""
    folder = os.path.join(home.root, ".claude", "skills", "learn")
    os.makedirs(os.path.join(folder, "references"))
    for name, text in (("SKILL.md", OWN_SKILL), (os.path.join("references", "watering.md"), OWN_NOTE)):
        with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
            handle.write(text)
    return files_in(folder)


def files_in(folder):
    found = {}
    for root, _folders, names in os.walk(folder):
        for name in names:
            with open(os.path.join(root, name), "rb") as handle:
                found[os.path.join(root, name)] = handle.read()
    return found


def hub_learn(home):
    return os.path.join(home.root, ".claude", "skills", "hub-learn")


def hub_learn_text(home):
    with open(os.path.join(hub_learn(home), "SKILL.md"), encoding="utf-8") as handle:
        return handle.read()


def without_learn_rows(child):
    """A coordinator flag as it was before the learn skill went live, when lost orders had no Learn rows."""
    if child.get("id") != "lost_orders":
        return child
    rows_gone = [grandchild for grandchild in child.get("children", []) if grandchild.get("id") != "learn_rows"]
    return {key: value for key, value in {**child, "children": rows_gone}.items() if key != "children" or value}


def without_learn(part):
    """The manifests of a hub from before the learn skill went live, and its coordinator skill, which then had no
    section of the learn part. Its coordinator then had no Learn rows, which need the learn part."""
    os.remove(os.path.join(part, "learn", "part.json"))
    manifest = os.path.join(part, "coordinator", "part.json")
    with open(manifest, encoding="utf-8") as handle:
        coordinator = json.load(handle)
    with open(manifest, "w", encoding="utf-8") as handle:
        json.dump({**coordinator, "children": [without_learn_rows(child) for child in coordinator["children"]]},
                  handle, indent=2)
    skill = os.path.join(part, "coordinator", "skill", "SKILL.md")
    with open(skill, encoding="utf-8") as handle:
        text = handle.read()
    with open(skill, "w", encoding="utf-8") as handle:
        handle.write(re.sub(r"<!-- hub:section learn\.[a-z_.]+ -->\n.*?<!-- hub:end -->\n", "", text, flags=re.S))


def test_an_update_brings_hub_learn_to_every_user_and_keeps_their_own_learn_skill(tmp_path):
    with given("two homes with a learn skill of the user's own, one with a fresh install and one on the version "
               "before the learn skill went live"):
        fresh, updated = Home(tmp_path / "fresh"), Home(tmp_path / "updated")
        own = {home.root: own_learn_skill(home) for home in (fresh, updated)}
        fresh.install()
        updated.install()
        without_learn(os.path.join(updated.plugin, "parts"))
        updated.step("apply")
        assert not os.path.lexists(hub_learn(updated))
    with when("the old one updates to this version, and the GARDEN chat starts in each"):
        shutil.copy(os.path.join(PLUGIN, "parts", "learn", "part.json"),
                    os.path.join(updated.plugin, "parts", "learn", "part.json"))
        shutil.copy(os.path.join(PLUGIN, "parts", "coordinator", "skill", "SKILL.md"),
                    os.path.join(updated.plugin, "parts", "coordinator", "skill", "SKILL.md"))
        shutil.copy(os.path.join(PLUGIN, "parts", "coordinator", "part.json"),
                    os.path.join(updated.plugin, "parts", "coordinator", "part.json"))
        for home in (fresh, updated):
            chats = Chats(home)
            try:
                chats.start("GARDEN")
            finally:
                chats.close()
    for home in (fresh, updated):
        with then(f"in the {os.path.basename(home.root)} home, hub-learn is in the skills folder and runs"):
            assert home.show()["flags"]["learn"]["runs"]
            assert os.path.islink(hub_learn(home))
            assert hub_learn_text(home).startswith("---\nname: hub-learn\n")
        with and_("the user's own learn skill is the same, byte for byte"):
            assert files_in(os.path.join(home.root, ".claude", "skills", "learn")) == own[home.root]
        with and_("the learn hooks start off, so the built skill names no settings file to write hooks in"):
            assert not home.show()["flags"]["learn.instructions.hooks"]["runs"]
            assert HOOKS_LINE not in hub_learn_text(home)
            assert "zone <path> --for sync" in hub_learn_text(home)
    with when('the user says "turn on learn hooks"'):
        fresh.step("on", "learn.instructions.hooks")
    with then("the built skill may write a hook into the settings file"):
        assert HOOKS_LINE in hub_learn_text(fresh)
    with when('the user says "turn off learn"'):
        fresh.step("off", "learn")
    with then("hub-learn is gone, and the user's own learn skill is still there, unchanged"):
        assert not os.path.lexists(hub_learn(fresh))
        assert files_in(os.path.join(fresh.root, ".claude", "skills", "learn")) == own[fresh.root]


def zone(home, path, cwd=None, session=GARDEN_SESSION, chat_env=None):
    """(first line, the rest, the process) of `zone <path> --for sync`, as the chat with this session runs it.

    chat_env holds more variables the chat has set, such as GIT_DIR. Every call also checks that nothing in the
    whole home was added or removed, except Python's own byte code.
    """
    env = dict(home.env)
    home.env = {**env, **({"CLAUDE_CODE_SESSION_ID": session} if session else {}), **(chat_env or {})}
    before = listing(home.root)
    try:
        process = home.step("zone", path, "--for", "sync", cwd=cwd, check=False)
    finally:
        home.env = env
    assert listing(home.root) == before, f"zone {path} wrote into the home"
    first, _, rest = process.stdout.partition("\n")
    return first, rest, process


def listing(*folders):
    """Every path and its kind under these folders, to show that a check wrote nothing."""
    return sorted((root, tuple(sorted(set(dirs) - {"__pycache__"})), tuple(sorted(names)))
                  for folder in folders for root, dirs, names in os.walk(folder)
                  if "__pycache__" not in root.split(os.sep))


def a_chat_transcript(home, project, session):
    folder = os.path.join(home.root, ".claude", "projects", project)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, session + ".jsonl"), "w") as handle:
        handle.write("{}\n")
    return os.path.join(folder, "memory")


def test_the_zone_command_answers_ok_or_ask_and_writes_nothing(home):
    with given("hub installed, the GARDEN chat with its transcript, and a garden folder with no git"):
        home.install()
        memory = a_chat_transcript(home, "garden", GARDEN_SESSION)
        garden = os.path.join(home.root, "garden")
        os.makedirs(os.path.join(garden, "rules"))
        rules = os.path.join(garden, "rules", "watering.md")
        claude = os.path.join(home.root, ".claude")
    with when("the chat checks the rules file watering.md, given as a path relative to the garden folder"):
        first, rest, _ = zone(home, os.path.join("rules", "watering.md"), cwd=garden)
    with then("the first word is ok, and the text says why"):
        assert first == "ok"
        assert rest.strip() == f"{rules} may be written, because its folder stays on this machine."

    with given("the garden folder is a git repo with a remote others can read"):
        home.git("init", "-q", cwd=garden)
        home.git("remote", "add", "origin", GARDEN_REMOTE, cwd=garden)
    with when("the chat checks watering.md again"):
        first, rest, _ = zone(home, rules)
    with then("it must ask, and the question names the remote and offers the chat's own memory folder"):
        assert first == "ask"
        assert GARDEN_REMOTE in rest and "Keep it local (Recommended)" in rest and "**Skip**" in rest
        assert os.path.join(memory, "watering.md") in rest
        assert f"Never write to {rules}." in rest

    with given("a rule whose file name holds a word the state files guard watches, watering-rules.md"):
        first, rest, _ = zone(home, os.path.join(garden, "rules", "watering-rules.md"))
        kept = os.path.join(memory, "watering-rules.md")
        assert first == "ask" and kept in rest
    with when("the user keeps it local, and GARDEN writes it to the place the question offered"):
        chats = Chats(home)
        try:
            transcript = os.path.join(os.path.dirname(memory), GARDEN_SESSION + ".jsonl")
            written = chats.tool(GARDEN_SESSION, "Write", {"file_path": kept, "content": "Water before noon.\n"},
                                 transcript_path=transcript)
            beside = chats.tool(GARDEN_SESSION, "Write", {"file_path": os.path.join(os.path.dirname(memory),
                                                                                     "watering-rules.md"),
                                                         "content": "Water before noon.\n"},
                                transcript_path=transcript)
        finally:
            chats.close()
    with then("the state files guard lets the write into the memory folder run"):
        assert written.ran, written.reason
    with and_("the guard is on, because it refuses the same file one folder up"):
        assert beside.refused

    with given("the remote carries a user name and a token"):
        home.git("remote", "set-url", "origin", "https://sam:s3cret-token@example.com/sam/garden-rules.git",
                 cwd=garden)
    with then("the question names the remote without them, and nothing is written"):
        first, rest, _ = zone(home, rules)
        assert first == "ask" and GARDEN_REMOTE in rest
        assert "s3cret-token" not in rest and "sam:" not in rest

    with given("the rules folder is ignored by the garden repo"):
        with open(os.path.join(garden, ".gitignore"), "w") as handle:
            handle.write("rules/\n")
    with then("the file stays on this machine, so the answer is ok, and nothing is written"):
        assert zone(home, rules)[0] == "ok"

    with given("a rules file in the user's Claude folder that is a link into the garden repo"):
        os.remove(os.path.join(garden, ".gitignore"))
        os.makedirs(os.path.join(claude, "rules"))
        with open(rules, "w") as handle:
            handle.write("Water before noon.\n")
        linked = os.path.join(claude, "rules", "watering.md")
        os.symlink(rules, linked)
    with then("the check follows the link and asks, naming the garden remote, and nothing is written"):
        first, rest, _ = zone(home, linked)
        assert first == "ask" and GARDEN_REMOTE in rest

    with given("a chat with no transcript hub can find"):
        pass
    with then("the local place is named by the projects folder, not a made-up path"):
        first, rest, _ = zone(home, rules, session="")
        assert first == "ask"
        assert f"watering.md in the memory folder of this chat's project under {os.path.join(claude, 'projects')}" \
            in rest

    with given("odd paths: spaces and quotes, a file inside .git, and a folder that does not exist yet"):
        odd = [os.path.join(garden, "rules", "it's \"wet\" now.md"), os.path.join(garden, ".git", "seed-order.md"),
               os.path.join(garden, "new", "deeper", "plan.md"), "seed order.md"]
    for path in odd:
        with then(f"{path} gets ok or ask with a text, never a trace, and the folders are unchanged"):
            first, rest, process = zone(home, path, cwd=garden)
            assert process.returncode == 0, process.stderr
            assert first in ("ok", "ask") and rest.strip(), process.stdout
            assert "Traceback" not in process.stdout + process.stderr

    with given("a garden repo whose git config git can not read"):
        with open(os.path.join(garden, ".git", "config"), "w") as handle:
            handle.write("[remote \"origin\"\n\turl = \n")
    with then("it asks, because the folder could not be checked, and nothing is written"):
        first, rest, process = zone(home, rules)
        assert first == "ask" and "could not be checked" in rest, process.stdout + process.stderr


def test_when_the_users_claude_folder_is_shared_too_the_zone_command_offers_only_to_show_the_rule(home):
    with given("hub installed, the LOBBY chat, and a Claude folder that is a git repo with a remote, whose projects "
               "folder is not ignored"):
        home.install()
        memory = a_chat_transcript(home, "lobby", LOBBY_SESSION)
        claude = os.path.join(home.root, ".claude")
        home.git("init", "-q", cwd=claude)
        home.git("remote", "add", "origin", GARDEN_REMOTE, cwd=claude)
    with when("the chat checks the user's CLAUDE.md"):
        first, rest, _ = zone(home, os.path.join(claude, "CLAUDE.md"), session=LOBBY_SESSION)
    with then("it asks, offers to show the rule in the chat or skip, and never names a place to write it"):
        assert first == "ask"
        assert "Show it here (Recommended)" in rest and "**Skip**" in rest
        assert "Keep it local" not in rest
        assert f"Never write to {os.path.join(claude, 'CLAUDE.md')} or to {os.path.join(memory, 'CLAUDE.md')}." \
            in rest

    with given("the projects folder is ignored"):
        with open(os.path.join(claude, ".gitignore"), "w") as handle:
            handle.write("projects/\n")
    with then("the chat's memory folder is offered as the local place again"):
        first, rest, _ = zone(home, os.path.join(claude, "CLAUDE.md"), session=LOBBY_SESSION)
        assert first == "ask" and "Keep it local (Recommended)" in rest
        assert os.path.join(memory, "CLAUDE.md") in rest
    with given("only the memory folder's index MEMORY.md is ignored, not the rule file Keep it local would write"):
        with open(os.path.join(claude, ".gitignore"), "w") as handle:
            handle.write("projects/*/memory/MEMORY.md\n")
    with then("the memory folder is no safer, so it offers only to show the rule, and nothing is written"):
        first, rest, _ = zone(home, os.path.join(claude, "CLAUDE.md"), session=LOBBY_SESSION)
        assert first == "ask" and "Show it here (Recommended)" in rest
        assert "Keep it local" not in rest


def a_git_that_can_not_read_its_config(home):
    """A folder holding a `git` that fails every config call and runs the real git for the rest."""
    folder = os.path.join(home.root, "broken-git")
    os.makedirs(folder)
    real = shutil.which("git", path=home.env["PATH"])
    with open(os.path.join(folder, "git"), "w") as handle:
        handle.write("#!/bin/sh\n"
                     'case " $* " in *" config "*) echo "fatal: bad config line 1" >&2; exit 128;; esac\n'
                     f'exec {shlex.quote(real)} "$@"\n')
    os.chmod(os.path.join(folder, "git"), 0o755)
    return folder


def test_the_zone_command_reads_the_git_config_the_users_own_git_reads(home):
    with given("hub installed, the GARDEN chat, and a seeds repo with no remote of its own"):
        home.install()
        a_chat_transcript(home, "garden", GARDEN_SESSION)
        claude = os.path.join(home.root, ".claude")
        seeds = os.path.join(home.root, "seeds")
        os.makedirs(seeds)
        home.git("init", "-q", cwd=seeds)
        order = os.path.join(seeds, "seed-order.md")
    with then("the seed order file is ok"):
        assert zone(home, order)[0] == "ok"

    with given("the repo's config includes a shared file that sets the remote"):
        shared = os.path.join(home.root, "shared.gitconfig")
        with open(shared, "w") as handle:
            handle.write(f"[remote \"origin\"]\n\turl = {GARDEN_REMOTE}\n")
        home.git("config", "include.path", shared, cwd=seeds)
    with then("it asks, naming the remote from the included file, and nothing is written"):
        first, rest, _ = zone(home, order)
        assert first == "ask" and GARDEN_REMOTE in rest

    with given("the include is gone, and the remote is in the global config the chat's git reads"):
        home.git("config", "--unset", "include.path", cwd=seeds)
        global_config = os.path.join(home.root, "garden.gitconfig")
        shutil.copy(home.env["GIT_CONFIG_GLOBAL"], global_config)
        with open(global_config, "a") as handle:
            handle.write(f"[remote \"origin\"]\n\turl = {GARDEN_REMOTE}\n")
    with then("it asks, naming that remote"):
        first, rest, _ = zone(home, order, chat_env={"GIT_CONFIG_GLOBAL": global_config})
        assert first == "ask" and GARDEN_REMOTE in rest

    with given("git fails to read the config of the well-formed seeds repo"):
        broken = a_git_that_can_not_read_its_config(home)
    with then("it asks, because the folder could not be checked, and nothing is written"):
        first, rest, process = zone(home, order, chat_env={"PATH": broken + os.pathsep + home.env["PATH"]})
        assert first == "ask" and "could not be checked" in rest, process.stdout + process.stderr

    with given("a shed folder with no git, while the chat's GIT_DIR points at a garden repo with a remote"):
        garden = os.path.join(home.root, "garden")
        os.makedirs(garden)
        home.git("init", "-q", cwd=garden)
        home.git("remote", "add", "origin", GARDEN_REMOTE, cwd=garden)
        shed = os.path.join(home.root, "shed")
        os.makedirs(shed)
    with then("the shed file is ok, the garden remote is not named, and nothing is written"):
        first, rest, _ = zone(home, os.path.join(shed, "watering.md"),
                              chat_env={"GIT_DIR": os.path.join(garden, ".git")})
        assert first == "ok" and GARDEN_REMOTE not in rest

    with given("the chat runs in a German locale, where git words its messages in German"):
        german = {"LC_ALL": "de_DE.UTF-8", "LANGUAGE": "de"}
    with then("the shed file is still ok, because the check reads git's messages in English"):
        assert zone(home, os.path.join(shed, "watering.md"), chat_env=german)[0] == "ok"

    with given("the garden repo has one staged file, and the chat's git config runs a hook that writes a marker"):
        with open(os.path.join(garden, "seed-list.md"), "w") as handle:
            handle.write("Beans.\n")
        home.git("add", "seed-list.md", cwd=garden)
        marker = os.path.join(home.root, "fsmonitor-ran")
        hook_config = os.path.join(home.root, "hook.gitconfig")
        shutil.copy(home.env["GIT_CONFIG_GLOBAL"], hook_config)
        with open(hook_config, "a") as handle:
            handle.write(f"[core]\n\tfsmonitor = touch {shlex.quote(marker)} #\n")
    with then("the check still answers, and neither the hook nor anything else wrote into the home"):
        first, rest, _ = zone(home, os.path.join(garden, "rules", "watering.md"),
                              chat_env={"GIT_CONFIG_GLOBAL": hook_config})
        assert first == "ask" and GARDEN_REMOTE in rest
        assert not os.path.exists(marker)
