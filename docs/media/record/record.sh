#!/bin/bash
# One take of a README GIF. It runs inside a throwaway container with no network, on an image with Claude Code,
# vhs, tmux, ffmpeg and Python, with the archive of the branch's last commit unpacked into $HOME/src:
#
#   git archive HEAD | docker run --rm -i --network none --memory 2g -e HOME=/home/sam \
#     --tmpfs /home/sam:rw,exec,mode=1777,size=512m -w /home/sam IMAGE \
#     bash -c 'mkdir src && tar -x -C src && exec bash src/docs/media/record/record.sh "$0"' NAME > take.tar
#
# NAME.json holds each chat's scripted model replies, and NAME.tape is what vhs types. Claude Code runs in its
# normal screen with hub installed, one chat per tmux pane, each on its own mock of the model on 127.0.0.1.
# Standard output carries one tar: the GIF, every screen text the take showed, the container's peak memory and the
# logs. Nothing else goes to standard output.
set -euo pipefail

name="$1"
record="$(cd "$(dirname "$0")" && pwd)"
source_folder="$(cd "$record/../../.." && pwd)"
out="$HOME/out"
mkdir -p "$out/screens" "$out/logs"
exec 3>&1 1>"$out/logs/record.log" 2>&1
trap 'tar -c -C "$out" . >&3' EXIT

export CLAUDE_CONFIG_DIR="$HOME/.claude" XDG_CONFIG_HOME="$HOME/.config" XDG_STATE_HOME="$HOME/.local/state"
export ANTHROPIC_API_KEY=sk-ant-lab-mock-0000 CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 DISABLE_AUTOUPDATER=1
export DISABLE_TELEMETRY=1 DISABLE_ERROR_REPORTING=1 TERM=xterm-256color

bash "$record/seed.sh"

# The copy Claude Code made must hold exactly the archive's parts, so no test part such as demo_gate can show.
version="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["version"])' \
  "$source_folder/plugins/hub/.claude-plugin/plugin.json")"
copy="${CLAUDE_CODE_PLUGIN_CACHE_DIR:-$CLAUDE_CONFIG_DIR/plugins}/cache/hub/hub/$version"
if [ "$(ls "$copy/parts")" != "$(ls "$source_folder/plugins/hub/parts")" ]; then
  echo "record: the installed copy's parts differ from the archive's" >&2
  exit 1
fi

# One script and one mock for each chat, in the order of NAME.json. The first chat takes the left pane.
chats=()
while IFS= read -r chat; do chats+=("$chat"); done < <(python3 - "$record/$name.json" "$HOME" <<'EOF'
import json
import sys

with open(sys.argv[1]) as handle:
    script = json.load(handle)
for chat, part in script.items():
    with open(f"{sys.argv[2]}/script-{chat}.json", "w") as handle:
        json.dump(part, handle)
    print(chat)
EOF
)
mocks=()
for index in "${!chats[@]}"; do
  chat="${chats[$index]}"
  python3 -I "$source_folder/tests/lab/mock_api.py" "$out/logs/$chat" "$HOME/script-$chat.json" "$((8411 + index))" &
  mocks+=("$!")
done

projects=(shop api docs)
{
  printf 'set -g status off\nset -g focus-events on\nset -g default-terminal tmux-256color\n'
  printf 'set -ga terminal-overrides ",*:Tc"\nset -g pane-border-lines heavy\n'
} > "$HOME/tmux.conf"
pane_command() {
  printf 'cd %s && ANTHROPIC_BASE_URL=http://127.0.0.1:%s claude --name %s' \
    "$HOME/${projects[$1]}" "$((8411 + $1))" "${chats[$1]}"
}
{
  echo "tmux -f $HOME/tmux.conf new-session -d -s take -x \"\$(tput cols)\" -y \"\$(tput lines)\" '$(pane_command 0)'"
  echo "tmux split-window -h -t take:0.0 '$(pane_command 1)'"
  echo "tmux split-window -v -t take:0.1 '$(pane_command 2)'"
  echo "tmux select-pane -t take:0.0"
  echo "exec tmux attach -t take"
} > "$HOME/take.sh"

# Save each pane's text whenever it changes, so the host can scan every screen the GIF shows.
save_screens() {
  local count=0
  while true; do
    for index in "${!chats[@]}"; do
      local now="$HOME/screen-now.txt" last="$HOME/screen-last-$index.txt"
      tmux capture-pane -p -t "take:0.$index" > "$now" 2>/dev/null || continue
      if ! cmp -s "$now" "$last"; then
        count=$((count + 1))
        cp "$now" "$last"
        cp "$now" "$out/screens/$(printf '%s-%04d' "${chats[$index]}" "$count").txt"
      fi
    done
    peak_memory
    sleep 0.3
  done
}
peak_memory() {
  local now
  now="$(cat /sys/fs/cgroup/memory.current 2>/dev/null || echo 0)"
  if [ "$now" -gt "$(cat "$HOME/memory-max" 2>/dev/null || echo 0)" ]; then echo "$now" > "$HOME/memory-max"; fi
}
save_screens &
saver="$!"

# vhs makes the GIF in one ffmpeg call that holds every frame in memory while the three chats still run, and that
# goes past the 2 GB cap. So vhs gets a stand-in ffmpeg that only keeps its frames and its call. The GIF is built
# after the chats stop, in two passes that read one frame at a time.
export real_ffmpeg="$(command -v ffmpeg)"
mkdir -p "$HOME/bin"
cat > "$HOME/bin/ffmpeg" <<'EOF'
#!/bin/bash
if [[ "${!#}" != *.gif ]]; then exec "$real_ffmpeg" "$@"; fi
arguments=("$@")
for index in "${!arguments[@]}"; do
  if [ "${arguments[$index]}" = -i ]; then frames="$(dirname "${arguments[$((index + 1))]}")"; break; fi
done
mv "$frames" "$frames.kept"
printf '%s' "$frames" > "$HOME/gif-frames"
printf '%s\0' "$@" > "$HOME/gif-call"
EOF
chmod +x "$HOME/bin/ffmpeg"

build_gif() {
  local frames call=() filter_at=0 rate="" index
  frames="$(cat "$HOME/gif-frames")"
  mapfile -d '' call < "$HOME/gif-call"
  for index in "${!call[@]}"; do
    call[$index]="${call[$index]//$frames\//$frames.kept/}"
    if [ "${call[$index]}" = -filter_complex ]; then filter_at=$((index + 1)); fi
    if [ "${call[$index]}" = -r ] && [ -z "$rate" ]; then rate="${call[$((index + 1))]}"; fi
  done
  # vhs's filter ends by splitting the picture into a palette and a GIF. Both passes keep everything before that,
  # and keep the tape's frame rate, since the background vhs lays under the picture runs faster.
  local filter="${call[$filter_at]}"
  local picture="${filter%%\[withbg\]split*}"
  if [ "$filter_at" = 0 ] || [ -z "$rate" ] || [ "$picture" = "$filter" ]; then
    echo "record: vhs's GIF call has a shape this script does not know" >&2
    return 1
  fi
  local inputs=("${call[@]:0:$((filter_at - 1))}")
  "$real_ffmpeg" "${inputs[@]}" -filter_complex "${picture}[withbg]fps=$rate,palettegen=max_colors=256[palette]" \
    -map '[palette]' -update 1 "$HOME/palette.png"
  "$real_ffmpeg" "${inputs[@]}" -i "$HOME/palette.png" \
    -filter_complex "${picture}[withbg]fps=$rate[paced];[paced][3]paletteuse[gif]" -map '[gif]' "$out/$name.gif"
}

cd "$out"
PATH="$HOME/bin:$PATH" vhs "$record/$name.tape"

kill "$saver" "${mocks[@]}" 2>/dev/null || true
tmux kill-server 2>/dev/null || true
build_gif
peak="$(cat /sys/fs/cgroup/memory.peak 2>/dev/null || cat "$HOME/memory-max")"
echo "$peak" > "$out/memory-peak.txt"
