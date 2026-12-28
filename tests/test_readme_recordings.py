"""The README's GIFs are recorded from scripts with made-up data, and every picture in the README is described.

The recording itself runs in a container with the real claude binary, which CI does not have. Here the fake
claude (tests/fakes/claude_recorder.py) installs hub the way a user does and plays each chat's scripted replies
in a real tmux server, so the seed and the private data check run on every CI run.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time

from conftest import REPO
from steps import and_, given, then, when
from tmux_servers import REAL_TMUX, server_name

RECORD = os.path.join(REPO, "docs", "media", "record")
PICTURE = re.compile(r"!\[([^\]]*)\]\((docs/media/[^)\s]+)\)")
CAPTION = re.compile(r"\*[^*\s][^*]*[^*\s]\*")


def copy_of_the_archive(root):
    """The parts of the branch that `git archive` would give the container, unpacked into root/src."""
    source = os.path.join(root, "src")
    for part in (".claude-plugin", "plugins", os.path.join("docs", "media", "record")):
        shutil.copytree(os.path.join(REPO, part), os.path.join(source, part))
    return source


def scan(files, repo):
    return subprocess.run([sys.executable, "-I", os.path.join(RECORD, "scan_screens.py"), "--repo", repo, *files],
                          capture_output=True, text=True, timeout=60)


def made_up_worktree(tmp_path):
    """A main checkout next to folders named moonrover and star-pilot-tool, and a worktree of it in another folder."""
    main = tmp_path / "projects" / "shop"
    (tmp_path / "projects" / "moonrover").mkdir(parents=True)
    (tmp_path / "projects" / "star-pilot-tool").mkdir()
    main.mkdir()
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    git = ["git", "-c", "user.name=Sam Example", "-c", "user.email=sam@example.com"]
    subprocess.run([*git, "init", "-q"], cwd=main, check=True, env=env)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "start"], cwd=main, check=True, env=env)
    worktree = tmp_path / "elsewhere" / "shop-job"
    subprocess.run([*git, "worktree", "add", "-q", "-b", "job", str(worktree)], cwd=main, check=True, env=env)
    return str(worktree)


def planted_seed(tmp_path, name, line):
    path = tmp_path / name
    with open(os.path.join(RECORD, "seed.sh")) as handle:
        path.write_text(handle.read() + f"\necho {line}\n")
    return str(path)


def play_chats(home, script, screens):
    """Start each chat of the GIF's script in its own window of a real tmux server, and save each screen's text."""
    config = os.path.join(home.root, "take.conf")
    with open(config, "w") as handle:
        handle.write("set -g remain-on-exit on\nset -g status off\n")
    server = [REAL_TMUX, "-L", server_name("rec"), "-f", config]
    try:
        for number, (chat, part) in enumerate(script.items()):
            part_file = os.path.join(home.root, f"{chat}.json")
            home.write_json(part_file, part)
            command = f"CLAUDE_RECORDER_SCRIPT={part_file} claude --name {chat}"
            first = ["new-session", "-d", "-s", "take", "-x", "120", "-y", "40"]
            start = ["new-window", "-t", "take"] if number else first
            home.run([*server, *start, "-n", chat, command])
        for chat in script:
            for _ in range(100):
                if home.run([*server, "display", "-p", "-t", f"take:{chat}", "#{pane_dead}"]).stdout.strip() == "1":
                    break
                time.sleep(0.1)
            text = home.run([*server, "capture-pane", "-p", "-t", f"take:{chat}"]).stdout
            path = os.path.join(screens, f"{chat}.txt")
            with open(path, "w") as handle:
                handle.write(text)
            yield chat, path, text
    finally:
        subprocess.run([*server, "kill-server"], capture_output=True)


def test_a_recording_with_made_up_data_passes_the_private_data_check_and_a_planted_leak_does_not(home, tmp_path):
    with given("the branch's files unpacked into a temporary HOME, with the plugin cache folder inside it"):
        calls = home.record_claude()
        source = copy_of_the_archive(home.root)
        cache = os.path.join(home.root, "plugins-cache")
        home.env["CLAUDE_CODE_PLUGIN_CACHE_DIR"] = cache
        with open(os.path.join(REPO, "plugins", "hub", ".claude-plugin", "plugin.json")) as handle:
            version = json.load(handle)["version"]

    with when("the seed runs"):
        home.run(["bash", os.path.join(source, "docs", "media", "record", "seed.sh")], cwd=home.root)
    with then("it installed hub only with Claude Code's two plugin commands, pointed at the archive"):
        plugin_calls = [call for call in home.claude_calls() if call[:1] == ["plugin"]]
        assert plugin_calls == [["plugin", "marketplace", "add", source], ["plugin", "install", "hub@hub"]]
    with and_("the copy holds exactly the archive's parts, with nothing from tests/fixtures"):
        copy = os.path.join(cache, "cache", "hub", "hub", version)
        parts = sorted(os.listdir(os.path.join(REPO, "plugins", "hub", "parts")))
        assert sorted(os.listdir(os.path.join(copy, "parts"))) == parts
        with open(os.path.join(RECORD, "seed.sh")) as handle:
            seed = handle.read()
        assert "tests/fixtures" not in seed and "demo_gate" not in seed
    with and_("the first-run setup ran from that copy, so hub.json is written and no question waits"):
        assert os.path.exists(home.user_file) and os.path.exists(calls)

    worktree = made_up_worktree(tmp_path)
    with when("each chat of the routing GIF's script plays in a real tmux server under that HOME"):
        with open(os.path.join(RECORD, "routing.json")) as handle:
            script = json.load(handle)
        screens = tmp_path / "screens"
        screens.mkdir()
        played = list(play_chats(home, script, str(screens)))
    with then("every chat printed its scripted replies"):
        assert [chat for chat, _, _ in played] == list(script)
        assert all(text.strip() for _, _, text in played)
    with and_("the screen texts, the seed and the script hold no refused shape and no private word"):
        files = [path for _, path, _ in played] + [os.path.join(RECORD, name) for name in ("seed.sh", "routing.json")]
        result = scan(files, worktree)
        assert result.returncode == 0, result.stdout + result.stderr

    with when("a seed prints a home path, built here so this file holds no refused shape"):
        result = scan([planted_seed(tmp_path, "home-seed.sh", "/" + "Users/jordan/shop")], worktree)
    with then("the shape check fails and names the line, never the path"):
        assert result.returncode != 0
        assert "jordan" not in result.stdout + result.stderr

    with when("a seed prints the name of a folder next to the main checkout, scanned from the worktree"):
        result = scan([planted_seed(tmp_path, "word-seed.sh", "moonrover is ready")], worktree)
    with then("the word check fails and gives a count, never the word"):
        assert result.returncode != 0
        assert "moonrover" not in result.stdout + result.stderr

    with when("a seed prints a common word that is only one part of a folder's name"):
        result = scan([planted_seed(tmp_path, "part-seed.sh", "the tool is ready")], worktree)
    with then("the scan passes, since a folder's name counts only as a whole"):
        assert result.returncode == 0, result.stdout + result.stderr
    with when("a seed prints that folder's whole name"):
        result = scan([planted_seed(tmp_path, "whole-seed.sh", "star-pilot-tool is ready")], worktree)
    with then("the word check fails"):
        assert result.returncode != 0


def readme_pictures():
    """(alt text, path, the next text line after the picture) for each picture in the README."""
    with open(os.path.join(REPO, "README.md")) as handle:
        lines = handle.read().splitlines()
    found = []
    for number, line in enumerate(lines):
        for match in PICTURE.finditer(line):
            after = next((later.strip() for later in lines[number + 1:] if later.strip()), "")
            found.append((match.group(1).strip(), match.group(2), after))
    return found


def test_every_readme_picture_has_alt_text_and_a_caption_and_every_tape_makes_one(capsys):
    with given("the pictures in the README and the tapes in docs/media/record"):
        pictures = readme_pictures()
        tapes = sorted(name[:-len(".tape")] for name in os.listdir(RECORD) if name.endswith(".tape"))
        shown = {os.path.basename(path) for _, path, _ in pictures}
    with then("every picture has alt text and a one-line caption in italics under it"):
        assert pictures
        assert [path for alt, path, _ in pictures if len(alt.split()) < 5] == []
        assert [path for _, path, after in pictures if not CAPTION.fullmatch(after)] == []
    with and_("every picture is in docs/media"):
        assert [path for _, path, _ in pictures if not os.path.isfile(os.path.join(REPO, path))] == []
    with and_("every tape makes a GIF that is in docs/media and shows in the README"):
        assert tapes
        assert [tape for tape in tapes if f"{tape}.gif" not in shown] == []
    with and_("a picture with no tape passes and is named as such, so a picture made by hand is never blocked"):
        for name in sorted(shown - {f"{tape}.gif" for tape in tapes}):
            print(f"no tape: {name}")
        assert "no tape: band.png" in capsys.readouterr().out
