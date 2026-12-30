"""The setup guard: a commit or push to the personal Claude config repo that brings in a hook, script, agent,
command or shared skill is stopped, unless a commit says why it is personal or what it retires.

Each scenario runs real git: a bare remote, the config repo cloned where CLAUDE_CONFIG_DIR points, a second
clone and a worktree of the config repo. A chat's Bash call goes through Claude Code's real Bash hook group.
When the hook lets the call through, the scenario runs the call itself, so the next step sees what it did.
"""
import os

from conftest import load_fixture
from steps import and_, given, then, when
from test_dispatch_order import AWAKE_PARTS, EveryToolGroup, tool_marker

CHECK = "setup_guard.check"
HEREDOC_MESSAGE = "git commit -m \"$(cat <<'EOF'\nAdd a hook for my photo export\n\nPersonal-because: {why}\nEOF\n)\""


class SetupRepos:
    """The personal config repo, its remote, a second clone of it and a worktree, all in the test's HOME."""

    def __init__(self, home):
        self.home = home
        top = os.path.join(home.root, "setup")
        self.remote = os.path.join(top, "remote.git")
        self.config = os.path.join(top, "config")
        self.second = os.path.join(top, "second")
        self.worktree = os.path.join(top, "worktree")
        os.makedirs(top)
        home.git("init", "-q", "--bare", "-b", "main", self.remote, cwd=top)
        home.git("clone", "-q", self.remote, self.config, cwd=top)
        self.write(self.config, "README.md", "My setup\n")
        self.write(self.config, "hooks/old_check.sh", "echo old\n")
        self.write(self.config, "scripts/backup.sh", "echo backup\n")
        self.write(self.config, "skills/shared_tool/SKILL.md", "A skill\n")
        home.git("add", "-A", cwd=self.config)
        home.git("commit", "-q", "-m", "Start", cwd=self.config)
        home.git("push", "-q", "origin", "HEAD:main", cwd=self.config)
        home.git("clone", "-q", self.remote, self.second, cwd=top)
        home.git("worktree", "add", "-q", "-b", "work", self.worktree, cwd=self.config)
        self.group = EveryToolGroup(home, "PreToolUse", 0)
        self.group.env["CLAUDE_CONFIG_DIR"] = self.config

    @staticmethod
    def write(repo, path, text):
        full = os.path.join(repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as handle:
            handle.write(text)

    def checked(self, command, cwd):
        """A chat's Bash call from the folder cwd, as the hook group sees it. Only the hook runs."""
        self.group.calls += 1
        data = load_fixture("claude_code", "PreToolUse.SubagentHandback.json")
        for key in ("agent_id", "agent_type", "agent_transcript_path"):
            data.pop(key, None)
        data.update(cwd=cwd, tool_name="Bash", tool_use_id=f"toolu_setup_{self.group.calls:06d}",
                    tool_input={"command": command, "description": "Run it"})
        return self.group.send(data)[0]

    def chat_runs(self, command, cwd):
        """A chat's Bash call: the hook group checks it, and when the hook lets it through, it runs."""
        result = self.checked(command, cwd)
        if result.ran:
            self.home.run(["/bin/sh", "-c", command], cwd=cwd)
        return result

    def signals(self):
        return [record["signal"] for record in self.home.signals() if record["flag"] == CHECK]

    def subjects(self, repo, range_text):
        return self.home.git("log", "--format=%s", range_text, cwd=repo).stdout.split("\n")[:-1]


def test_a_new_hook_is_refused_on_commit_and_on_push_until_a_commit_says_it_is_personal(home):
    with given("a hub maintainer's setup: hub_repo is set, and the config repo has a second clone and a worktree"):
        home.install()
        home.step("set", "setup_guard.hub_repo", "example/hub")
        repos = SetupRepos(home)
        repos.write(repos.second, "hooks/photo_export.sh", "echo export\n")

    with when("a chat in the second clone adds the new hook and commits it in one call"):
        result = repos.chat_runs("git add hooks/photo_export.sh && git commit -m 'Add the photo export hook'", repos.second)
    with then("the call is refused, and the text names the file and the hub repo"):
        assert result.refused
        assert "hub's setup guard stopped this commit" in result.reason
        assert "hooks/photo_export.sh" in result.reason and "example/hub" in result.reason
        assert repos.signals() == ["refused"]
    with and_("nothing was staged or committed, since the call never ran"):
        assert home.git("status", "--porcelain", cwd=repos.second).stdout == "?? hooks/photo_export.sh\n"

    with when("the chat stages everything with git add -A from another folder, through git -C"):
        result = repos.chat_runs(f"git -C {repos.second} add -A && git -C {repos.second} commit -m 'Add it'",
                                 home.work)
    with then("the guard finds the repo through -C and the file through add -A, and refuses"):
        assert result.refused and "hooks/photo_export.sh" in result.reason

    with when("the chat moves into the repo with cd and commits a file it staged earlier"):
        home.git("add", "hooks/photo_export.sh", cwd=repos.second)
        result = repos.chat_runs(f"cd {repos.second} && git commit -m 'Add it'", home.work)
    with then("the guard follows the cd and refuses"):
        assert result.refused and "hooks/photo_export.sh" in result.reason

    with when("the message says why the hook is personal, written in a heredoc as chats write it"):
        result = repos.chat_runs(HEREDOC_MESSAGE.format(why="it reads my own photo folder"), repos.second)
    with then("the commit passes and lands"):
        assert result.ran
        assert repos.subjects(repos.second, "-1") == ["Add a hook for my photo export"]

    with when("another hook's message comes on stdin through git commit -F /dev/stdin and a heredoc"):
        repos.write(repos.second, "hooks/photo_resize.sh", "echo resize\n")
        home.git("add", "hooks/photo_resize.sh", cwd=repos.second)
        result = repos.chat_runs("git commit -F /dev/stdin <<'EOF'\nAdd a hook to resize my photos\n\n"
                                 "Personal-because: it reads my own photo folder\nEOF", repos.second)
    with then("the guard reads the heredoc as the message, as it does for -F -, and the commit lands"):
        assert result.ran
        assert repos.subjects(repos.second, "-1") == ["Add a hook to resize my photos"]

    with when("a commit with no reason is made while the guard is not looking, and the chat pushes it"):
        repos.write(repos.second, "scripts/sync_notes.py", "print('sync')\n")
        home.git("add", "scripts/sync_notes.py", cwd=repos.second)
        home.git("commit", "-q", "-m", "Add the notes sync", cwd=repos.second)
        result = repos.chat_runs("git push origin HEAD:main", repos.second)
    with then("the push is refused, and it names only the file no commit gave a reason for"):
        assert result.refused and "hub's setup guard stopped this push" in result.reason
        assert "scripts/sync_notes.py" in result.reason and "hooks/photo_export.sh" not in result.reason
        assert home.git("ls-remote", repos.remote, "main", cwd=repos.second).stdout.split()[0] == \
            home.git("rev-parse", "origin/main", cwd=repos.second).stdout.strip()

    with when("the chat amends that commit with a reason and pushes again"):
        home.git("commit", "-q", "--amend", "-m", "Add the notes sync\n\nPersonal-because: my own notes folder",
                 cwd=repos.second)
        result = repos.chat_runs("git push origin HEAD:main", repos.second)
    with then("the push passes and both commits reach the remote"):
        assert result.ran
        home.git("fetch", "-q", cwd=repos.config)
        assert repos.subjects(repos.config, "origin/main") == [
            "Add the notes sync", "Add a hook to resize my photos", "Add a hook for my photo export", "Start"]

    with when("in a worktree of the config repo, a commit adds a new hook with only a Retires: line"):
        repos.write(repos.worktree, "hooks/new_check.sh", "echo new\n")
        result = repos.chat_runs(
            f"git -C {repos.worktree} add hooks/new_check.sh && "
            f"git -C {repos.worktree} commit -m 'Move the check' -m 'Retires: the old check'", home.work)
    with then("Retires: never carries a new file in, so the commit is refused"):
        assert result.refused and "hooks/new_check.sh" in result.reason

    with when("the commit instead changes an existing hook and a shared skill, with a Retires: line"):
        home.git("reset", "-q", cwd=repos.worktree)
        os.remove(os.path.join(repos.worktree, "hooks", "new_check.sh"))
        repos.write(repos.worktree, "hooks/old_check.sh", "exec hub-check\n")
        repos.write(repos.worktree, "skills/shared_tool/SKILL.md", "Moved to the plugin\n")
        result = repos.chat_runs("git commit -a -m 'Point the old check at hub' -m 'Retires: the old check'",
                                 repos.worktree)
    with then("it passes"):
        assert result.ran and repos.subjects(repos.worktree, "-1") == ["Point the old check at hub"]

    with when("in the config repo's scripts folder, a commit changes existing files with a Retires: line"):
        home.git("merge", "-q", "--ff-only", "origin/main", cwd=repos.config)
        repos.write(repos.config, "scripts/backup.sh", "exec hub-backup\n")
        repos.write(repos.config, "hooks/old_check.sh", "exec hub-check\n")
        scripts = os.path.join(repos.config, "scripts")
        result = repos.chat_runs(f"cd {scripts} && git commit -am 'Point the backup at hub' -m 'Retires: the backup'",
                                 home.work)
    with then("the guard reads the files from the repo's top, sees they exist, and the commit passes"):
        assert result.ran and repos.subjects(repos.config, "-1") == ["Point the backup at hub"]
    with and_("a push of that commit from the same folder passes too"):
        assert repos.chat_runs("git push -q origin HEAD:main", scripts).ran
        assert home.git("rev-parse", "HEAD", cwd=repos.config).stdout == \
            home.git("ls-remote", repos.remote, "main", cwd=repos.config).stdout.split()[0] + "\n"

    with when("the next commit deletes the old hook and says nothing"):
        result = repos.chat_runs("git rm -q hooks/old_check.sh && git commit -m 'Remove the old check'",
                                 repos.worktree)
    with then("a delete always passes, and so does a change outside the guarded folders"):
        assert result.ran
        repos.write(repos.worktree, "README.md", "My setup, now smaller\n")
        assert repos.chat_runs("git commit -am 'Update the readme'", repos.worktree).ran
        assert repos.signals() == ["refused"] * 5
        assert not home.errors()


def test_a_rebased_draft_passes_on_push_and_the_guard_leaves_other_repos_and_unreadable_calls_alone(home):
    with given("a maintainer's setup with an open draft branch whose hook reached the remote before the guard"):
        home.install()
        home.step("set", "setup_guard.hub_repo", "example/hub")
        repos = SetupRepos(home)
        home.git("checkout", "-q", "-b", "draft", cwd=repos.second)
        repos.write(repos.second, "hooks/draft_hook.sh", "echo draft\n")
        home.git("add", "hooks/draft_hook.sh", cwd=repos.second)
        home.git("commit", "-q", "-m", "Add the draft hook", cwd=repos.second)
        home.git("push", "-q", "-u", "origin", "draft", cwd=repos.second)
    with and_("main moved on, and the draft was rebased onto it"):
        repos.write(repos.config, "README.md", "My setup, rewritten\n")
        home.git("commit", "-q", "-am", "Rewrite the readme", cwd=repos.config)
        home.git("push", "-q", "origin", "HEAD:main", cwd=repos.config)
        home.git("fetch", "-q", cwd=repos.second)
        home.git("rebase", "-q", "origin/main", cwd=repos.second)

    with when("the chat pushes the rebased draft"):
        result = repos.chat_runs("git push -q --force-with-lease origin draft", repos.second)
    with then("it passes, since the remote branch already had that hook"):
        assert result.ran and repos.signals() == []
        assert home.git("rev-parse", "origin/draft", cwd=repos.second).stdout == \
            home.git("rev-parse", "HEAD", cwd=repos.second).stdout

    with when("the draft then gets a new hook with no reason, and the chat opens a pull request for it"):
        repos.write(repos.second, "hooks/second_hook.sh", "echo second\n")
        home.git("add", "hooks/second_hook.sh", cwd=repos.second)
        home.git("commit", "-q", "-m", "Add a second hook", cwd=repos.second)
        result = repos.checked("gh pr create --draft --fill", repos.second)
    with then("it is refused as a push, and it names only the new hook"):
        assert result.refused and "hub's setup guard stopped this push" in result.reason
        assert "hooks/second_hook.sh" in result.reason and "draft_hook.sh" not in result.reason

    with when("a chat commits a new hook in a repo that is not the config repo"):
        SetupRepos.write(home.work, "hooks/app_hook.sh", "echo app\n")
        result = repos.chat_runs("git add -A && git commit -q -m 'Add an app hook'", home.work)
    with then("the guard does not look at it, and leaves no signal"):
        assert result.ran and repos.signals() == ["refused"]

    with when("the message is in a shell variable the guard can not read"):
        repos.write(repos.second, "hooks/third_hook.sh", "echo third\n")
        home.git("add", "hooks/third_hook.sh", cwd=repos.second)
        result = repos.checked('git commit -m "$message"', repos.second)
    with then("the call passes, and the guard leaves the unreadable signal"):
        assert result.ran and repos.signals() == ["refused", "unreadable"]

    with when("the command has a quote that never closes"):
        result = repos.checked("git commit -m 'Add it", repos.second)
    with then("it passes the same way, and nothing went to the error log"):
        assert result.ran and repos.signals() == ["refused", "unreadable", "unreadable"]

    with when("a new branch that was never pushed goes to the remote given by its path, not by a remote name"):
        home.git("checkout", "-q", "-b", "fresh", cwd=repos.second)
        home.git("commit", "-q", "-m", "Add a third hook", cwd=repos.second)
        result = repos.chat_runs(f"git push -q {repos.remote} fresh", repos.second)
    with then("the guard can not tell where the branch started, so the push passes with the unreadable signal"):
        assert result.ran and repos.signals() == ["refused", "unreadable", "unreadable", "unreadable"]
        assert home.git("ls-remote", repos.remote, "fresh", cwd=repos.second).stdout.split()[0] == \
            home.git("rev-parse", "HEAD", cwd=repos.second).stdout.strip()
        assert not home.errors()


def test_the_guard_costs_nothing_until_a_maintainer_sets_hub_repo_and_only_git_calls_start_python(home):
    with given("hub without the parts that answer every call, where the guard is on but hub_repo is empty, "
               "and no chat has the coordinator's name"):
        home.install_without(*AWAKE_PARTS, "state_files", "key_store", "computer_control", "own_repos")
        repos = SetupRepos(home)
        repos.write(repos.second, "hooks/photo_export.sh", "echo export\n")
    with then("the guard runs, but its handler does not load, and the Bash marker names only the coordinator"):
        assert home.show("--all")["flags"]["setup_guard"]["runs"]
        assert tool_marker(home, "Bash") == ["coordinator"]

    with when("a chat commits a new hook to the config repo"):
        result = repos.chat_runs("git add hooks/photo_export.sh && git commit -q -m 'Add it'", repos.second)
    with then("it passes, and Python never starts"):
        assert result.ran and repos.group.python_starts() == 0

    with when("a maintainer sets hub_repo"):
        home.step("set", "setup_guard.hub_repo", "example/hub")
    with then("the Bash marker names the guard"):
        assert tool_marker(home, "Bash") == ["coordinator", "setup_guard"]

    with when("a chat runs a Bash call with no git or gh in it"):
        result = repos.chat_runs("ls hooks", repos.second)
    with then("the shell check skips Python"):
        assert result.ran and repos.group.python_starts() == 0
    with and_("a call that names git starts the dispatcher once"):
        assert repos.chat_runs("git status --short", repos.second).ran
        assert repos.group.python_starts() == 1

    with when("the maintainer switches off only the check"):
        home.step("off", CHECK)
    with then("the Bash marker is back to the coordinator alone, and switching the check on brings the guard back"):
        assert tool_marker(home, "Bash") == ["coordinator"]
        home.step("on", CHECK)
        assert tool_marker(home, "Bash") == ["coordinator", "setup_guard"]

    with when("the maintainer turns the guard off, and a chat commits another new hook"):
        home.step("off", "setup_guard")
        repos.write(repos.second, "hooks/another.sh", "echo another\n")
        result = repos.chat_runs("git add hooks/another.sh && git commit -q -m 'Add another'", repos.second)
    with then("it passes, the marker is back to the coordinator alone, and Python does not start again"):
        assert result.ran and tool_marker(home, "Bash") == ["coordinator"]
        assert repos.group.python_starts() == 1 and repos.signals() == []


def test_the_guard_follows_variables_subshells_pipes_and_paths_and_lets_the_same_shapes_pass_in_another_repo(home):
    with given("a maintainer's setup with a new hook that is not staged, a staged one, and another repo"):
        home.install()
        home.step("set", "setup_guard.hub_repo", "example/hub")
        repos = SetupRepos(home)
        config, other = repos.second, home.work
        repos.write(config, "hooks/staged_hook.sh", "echo staged\n")
        home.git("add", "hooks/staged_hook.sh", cwd=config)
        repos.write(config, "hooks/new_hook.sh", "echo new\n")
        with open(os.path.join(home.root, "message.txt"), "w") as handle:
            handle.write("An old message")
        in_home = os.path.relpath(config, home.root)
    commit = "git commit -m 'Add it'"
    refused = {
        "a variable": (f'W={config}; git -C "$W" commit -m "Add it"', other),
        "an exported variable and a path under it": (f"export W={repos.config}/..\ncd ${{W}}/second && {commit}", other),
        "$HOME": (f'cd "$HOME/{in_home}" && {commit}', other),
        "a variable with a ~": (f"W=~/{in_home}; cd $W && {commit}", other),
        "after a cd in a subshell": (f"(cd {other} && ls); {commit}", config),
        "inside a subshell": (f"(cd {config} && {commit})", other),
        "after a cd in a group into a pipe": (f"{{ cd {other}; ls; }} | cat; {commit}", config),
        "in a group after another one in a pipe": (
            f"{{ cd {config}; ! {{ cd {other}; ls; }} | cat; {commit}; }}", other),
        "in a group after a timed one in a pipe": (
            f"{{ cd {config}; time -p {{ ls; }} | cat; {commit}; }}", other),
        "in a group after a select loop in a pipe": (
            f"{{ cd {config}; {{ select x in a; do ls; done; }} | cat; {commit}; }}", other),
        "in a group after zsh's repeat in a pipe": (
            f"{{ cd {config}; repeat 3 {{ ls; }} | cat; {commit}; }}", other),
        "in a group after a repeat loop in a pipe": (
            f"{{ cd {config}; {{ repeat 3; do ls; done; }} | cat; {commit}; }}", other),
        "in a group after zsh's always in a pipe": (
            f"{{ cd {config}; {{ ls; }} always {{ ls; }} | cat; {commit}; }}", other),
        "after a cd in a group with zsh's while into a pipe": (
            f"{{ cd {other}; while [[ -d x ]] {{ ls; }}; }} | cat; {commit}", config),
        "a variable set after &&": (f'true && W={config}; git -C "$W" commit -m "Add it"', other),
        "commands a shell reads from a heredoc": (f"bash <<'END'\ncd {config}\n{commit}\nEND", other),
        "commands a shell reads from a string": (f'bash -s <<< "git -C {config} commit -m new"', other),
        "after a cd in a pipe": (f"cd {other} | cat; {commit}", config),
        "into a pipe": (f"cd {config} && {commit} | tail -5", other),
        "a login shell": (f"bash -lc 'cd {config} && {commit.replace(chr(39), chr(34))}'", other),
        "a shell with pipefail": (f"/bin/bash -o pipefail -c 'git -C {config} commit -m new'", other),
        "a time limit": (f"timeout -k 5 60 {commit}", config),
        "timed with an option": (f"time -p {commit}", config),
        "timed by the program": (f"/usr/bin/time -o spent.txt {commit}", config),
        "in a timed group": (f"time -p {{ cd {config}; {commit}; }}", other),
        "in a group after a lone { argument": (f"echo {{ ; {{ cd {config}; {commit}; }}", other),
        "in a group after a piped one with a lone { argument": (
            f"{{ cd {other}; echo {{ ; }} | cat; {{ {commit}; }}", config),
        "in zsh's repeat": (f"repeat 1 {{ {commit}; }}", config),
        "in zsh's while": (f"while [[ -d x ]] {{ {commit}; }}", config),
        "in a function": (f"function save {{ {commit}; }}; save", config),
        "in zsh's group with no ; at its end": (f"{{ {commit} }}", config),
        "timed": (f"time {commit}", config),
        "through command": (f"command {commit}", config),
        "through command with an option": (f"command -p {commit}", config),
        "with a variable from env": (f"env NAME=value {commit}", config),
        "with a variable env takes away": (f"/usr/bin/env -u NAME {commit}", config),
        "with a low priority": (f"nice {commit}", config),
        "with a given priority": (f"nice -n 10 {commit}", config),
        "after a cd that nice runs on its own": (f"nice cd {other}; {commit}", config),
        "after a cd that env runs on its own": (f"env -u NAME cd {other}; {commit}", config),
        "after a cd that env runs by its path": (f"/usr/bin/env cd {other}; {commit}", config),
        "after a popd that nice runs on its own": (f"nice popd; {commit}", config),
        "after a cd behind a variable whose path ends in env": (f"PLACE=/app/env cd {config} && {commit}", other),
        "with a priority in a time limit": (f"timeout 60 nice -10 git -C {config} commit -m new", other),
        "under another name": (f"exec -a save {commit}", config),
        "turned around": (f"! {commit}", config),
        "through git -C": (f"git -C {config} commit -m new", other),
        "only the added path": ("git add hooks/new_hook.sh && git commit -m 'Add it' -- hooks/new_hook.sh", config),
        "only the added folder": ("cd hooks && git add new_hook.sh && git commit -m 'Add it' .", config),
    }
    with when("a chat commits the hook in each shape the guard can follow"):
        results = {name: repos.checked(command, folder).refused for name, (command, folder) in refused.items()}
    with then("each one is refused"):
        assert results == {name: True for name in refused} and set(repos.signals()) == {"refused"}

    repos.write(config, "notes.txt", "x\n")
    passing = {
        "a variable for another repo": (f'W={other}; git -C "$W" commit -m "Add it"', config),
        "after a cd in a subshell": (f"(cd {config} && ls); {commit}", other),
        "after a cd in a pipe": (f"cd {config} | cat; {commit}", other),
        "after a cd in a group into a pipe": (f"{{ cd {config}; ls; }} | cat; {commit}", other),
        "a variable set in the same && list": (f'cd {config} &&\nW={other} && git -C "$W" commit -m "Add it"', config),
        "a heredoc for a script file": (f"bash run.sh <<'END'\ncd {config}\n{commit}\nEND", other),
        "a login shell in another repo": (f"bash -lc '{commit.replace(chr(39), chr(34))}'", other),
        "a time limit in another repo": (f"timeout 60 {commit}", other),
        "after a cd to another repo": (f"cd {other} && git add -A && {commit}", config),
        "timed in another repo": (f"cd {other} && time -p {commit}", config),
        "with a priority in another repo": (f"nice -n 10 git -C {other} commit -m new", config),
        "in a group after a piped one with a lone { argument, in another repo": (
            f"{{ cd {config}; echo {{ ; }} | cat; {{ {commit}; }}", other),
        "in a function in another repo": (f"function save {{ {commit}; }}; save", other),
        "a question where git is": ("command -v git commit", config),
        "words that only name a commit": (f"echo time -p {commit}; echo {{ {commit}", config),
        "only another path": ("git add notes.txt hooks/new_hook.sh && git commit -m 'Add a note' -- notes.txt", config),
        "the reason in a variable": (
            f'M="Personal-because: it reads my photo folder"; git commit -m "Add it" -m "$M"', config),
    }
    with when("the same shapes commit somewhere else, or only another path, or with a reason"):
        before = len(repos.signals())
        results = {name: repos.checked(command, folder).ran for name, (command, folder) in passing.items()}
    with then("each one passes with no signal"):
        assert results == {name: True for name in passing} and len(repos.signals()) == before

    unknown = {
        "a variable set twice": f'W={other}; W={config}; git -C "$W" commit -m "Add it"',
        "a variable set in a subshell": f'(W={config}); git -C "$W" commit -m "Add it"',
        "a variable set after && that may not run": f'false && W={other}; git -C "$W" commit -m "Add it"',
        "a variable set after ||": f'true || W={other}; cd "$W"; git commit -m "Add it"',
        "a variable set in an if": f'if false; then\nW={other}\nfi\ngit -C "$W" commit -m "Add it"',
        "a heredoc for a shell with a variable": 'bash <<END\ncd "$FOLDER"\ngit commit -m new\nEND',
        "env with a folder of its own": f"env -C {config} {commit}",
        "env with the command in an option": "env -S 'git commit -m new'",
        "an array": f'repos=({config} {other}); cd "$repos"; git commit -m "Add it"',
        "a variable a loop sets": f'for W in a b; do git -C "$W" commit -m "Add it"; done',
        "a message file the call writes": f"echo 'Personal-because: mine' > ~/message.txt && cd {config} "
                                          "&& git commit -F ~/message.txt",
        "a message file written behind env with a folder": f"cd {config}; env -C . echo 'Personal-because: mine' "
                                                           "> ~/message.txt; git commit -F ~/message.txt",
        "a message file tee writes": f"echo 'Personal-because: mine' | tee ~/message.txt; cd {config} "
                                     "&& git commit -F ~/message.txt",
    }
    with when("the folder or the message is only known while the call runs"):
        results = {name: repos.checked(command, other).ran for name, command in unknown.items()}
    with then("each one passes with the unreadable signal"):
        assert results == {name: True for name in unknown}
        assert repos.signals()[before:] == ["unreadable"] * len(unknown) and not home.errors()


def test_a_command_too_deep_or_too_long_to_check_may_not_commit_and_a_long_everyday_one_still_passes(home):
    with given("a maintainer's setup with a staged new hook, and another repo"):
        home.install()
        home.step("set", "setup_guard.hub_repo", "example/hub")
        repos = SetupRepos(home)
        config, other = repos.second, home.work
        repos.write(config, "hooks/staged_hook.sh", "echo staged\n")
        home.git("add", "hooks/staged_hook.sh", cwd=config)
    commit = "git commit -m 'Add it'"

    def in_heredocs(command, levels):
        for level in range(levels):
            command = f"bash <<'END{level}'\n{command}\nEND{level}"
        return command

    doubling = "A0=0123456789\n" + "".join(f'A{step + 1}="$A{step}$A{step}"\n' for step in range(24))
    long_script = "A0='echo one; echo two; echo three; '\n" + "".join(
        f'A{step + 1}="$A{step}$A{step}"\n' for step in range(11))
    deep = "{ " * 3000 + "ls; " + "} | cat; " * 3000
    too_much = {
        "3,000 groups in pipes": deep + commit,
        "3,000 open subshells": "( ls; " * 3000 + commit,
        "600 heredocs in each other": in_heredocs(commit, 600),
        "600 $( ) in each other": "echo " + "$(echo " * 600 + "x" + ")" * 600 + f"; {commit}",
        "20,000 commands": "ls\n" * 20000 + commit,
        "a variable that doubles 24 times": doubling + commit,
        "a push": deep + "git push origin HEAD:main",
        "a commit with quotes in its name": deep + "git 'comm'it -m x",
        "a pull request over two lines": deep + "gh pr \\\n  create --fill",
        "a script of 6,000 commands that runs 400 times": long_script + 'bash -c "$A11"\n' * 400 + commit,
    }
    with when("a chat commits or pushes in a command that is nested too deep or is too long for the guard"):
        results = {name: repos.checked(command, config) for name, command in too_much.items()}
    with then("each one is refused, and the text says to run git in a call of its own"):
        assert {name: result.refused and "in a call of its own" in result.reason
                and '"turn off the setup guard"' in result.reason
                for name, result in results.items()} == {name: True for name in too_much}
        assert repos.signals() == ["refused"] * len(too_much) and not home.errors()
    with and_("in another repo the same shape is refused too, and the commit alone then lands"):
        SetupRepos.write(other, "notes.txt", "x\n")
        home.git("add", "notes.txt", cwd=other)
        assert repos.checked(too_much["600 heredocs in each other"], other).refused
        assert repos.chat_runs(commit, other).ran and repos.subjects(other, "-1") == ["Add it"]

    before = len(repos.signals())
    with when("a command as deep only reads the history"):
        result = repos.checked(in_heredocs("git log -1", 600), config)
    with then("it passes with the unreadable signal"):
        assert result.ran and repos.signals()[before:] == ["unreadable"] and not home.errors()

    script = "".join(f"if [ -f file{number} ]; then\n  echo {number} | cat\nfi\n" for number in range(500))
    message = "".join(f"Line {number} says what changed, for $5 or `less`.\n" for number in range(3000))
    everyday = {
        "a long script": script + commit,
        "a long message": f"git commit -F - <<'EOF'\n{message}EOF",
        "20 heredocs in each other": in_heredocs(commit, 20),
        "20 groups in pipes": "{ " * 20 + "ls; " + "} | cat; " * 20 + commit,
    }
    with when("a long script, a long message or a few levels commit in another repo"):
        results = {name: repos.checked(command, other).ran for name, command in everyday.items()}
    with then("each one passes with no signal"):
        assert results == {name: True for name in everyday} and len(repos.signals()) == before + 1
    with and_("in the config repo the guard still reads them, and names the hook"):
        assert all("hooks/staged_hook.sh" in repos.checked(command, config).reason for command in everyday.values())
