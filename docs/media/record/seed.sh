#!/bin/bash
# The made-up world of a README take: three projects, Claude Code's first-run record and hub installed the way a
# user installs it, from the unpacked archive. Every path comes from HOME, so the same file runs in the recording
# container and under the test's temporary HOME. It writes nothing a take does not need, and shows no question.
set -euo pipefail

record="$(cd "$(dirname "$0")" && pwd)"
source_folder="$(cd "$record/../../.." && pwd)"
config="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
if [ -n "${CLAUDE_CONFIG_DIR:-}" ]; then first_run="$CLAUDE_CONFIG_DIR/.claude.json"; else first_run="$HOME/.claude.json"; fi
cache="${CLAUDE_CODE_PLUGIN_CACHE_DIR:-$config/plugins}"
mock_key="${ANTHROPIC_API_KEY:-sk-ant-lab-mock-0000}"

git config --global user.name "Sam Example"
git config --global user.email sam@example.com
git config --global init.defaultBranch main
for project in shop api docs; do
  mkdir -p "$HOME/$project"
  git -C "$HOME/$project" init -q
done

mkdir -p "$config"
python3 - "$first_run" "$config/settings.json" "$mock_key" "$HOME" <<'EOF'
import json
import sys

first_run, settings, key, home = sys.argv[1:]
record = {
    "hasCompletedOnboarding": True, "theme": "dark", "numStartups": 5,
    "customApiKeyResponses": {"approved": [key[-20:]], "rejected": []},
    "projects": {f"{home}/{name}": {"hasTrustDialogAccepted": True, "hasCompletedProjectOnboarding": True}
                 for name in ("shop", "api", "docs")},
}
with open(first_run, "w") as handle:
    json.dump(record, handle)
# Exactly the tools the scripted replies call, so no permission prompt shows.
with open(settings, "w") as handle:
    json.dump({"permissions": {"allow": ["SendMessage", "ListAgents", "ToolSearch"]}}, handle)
EOF

claude plugin marketplace add "$source_folder"
claude plugin install hub@hub

version="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["version"])' \
  "$source_folder/plugins/hub/.claude-plugin/plugin.json")"
copy="$cache/cache/hub/hub/$version"
if [ ! -f "$copy/lib/hub_switch.py" ]; then
  echo "seed: hub's copy is not in the plugin cache" >&2
  exit 1
fi

# hub's first-run setup, from the copy Claude Code made: no question, so hub.json is written and the first run ends.
answer="$(mktemp "$HOME/setup-answer.XXXXXX")"
printf '%s\n' '{"profile": {"this_machine": "garden"}, "questions": [], "instructions_off": [], "offers": []}' > "$answer"
(cd "$HOME" && DISABLE_TELEMETRY=1 python3 "$copy/lib/hub_switch.py" setup --answer "$answer" > /dev/null)
(cd "$HOME" && DISABLE_TELEMETRY=1 python3 "$copy/lib/hub_switch.py" setup --reply '{}' > /dev/null)
rm -f "$answer"
