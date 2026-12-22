# Sourced by an eval scaffold before it applies hub.
# hub writes into HOME, and into CLAUDE_CONFIG_DIR, XDG_CONFIG_HOME and
# XDG_STATE_HOME when they are set. XDG_DATA_HOME is checked too. Each must be
# inside a temporary folder.
# claude plugin eval makes home, config and tmp side by side. The run's chat
# reads config, but the scaffold is not told about it. So when CLAUDE_CONFIG_DIR
# is not set, this file sets it to the config folder beside HOME, if there is one.
real_path() { python3 -I -c 'import os, sys; print(os.path.realpath(sys.argv[1]))' "$1"; }
user_home="$(python3 -I -c 'import os, pwd; print(os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir))')"
stop_unless_temporary() {
  folder="$(real_path "$2")"
  inside_temp=no
  for root in "${TMPDIR:-/tmp}" /tmp /var/folders; do
    real_root="$(cd "$root" 2>/dev/null && pwd -P)" || continue
    case "$folder" in "$real_root"/?*) inside_temp=yes ;; esac
  done
  if [ "$inside_temp" = no ] || [ "$folder" = "$user_home" ]; then
    echo "scaffold.sh stopped. $1 is $2, and that is not inside a temporary folder. Run it only with the eval run's own $1." >&2
    exit 1
  fi
}
if [ -z "${HOME:-}" ] || ! [ -d "$HOME" ]; then
  echo "scaffold.sh stopped. HOME is ${HOME:-empty}, and that is not inside a temporary folder. Run it only with the eval run's own HOME." >&2
  exit 1
fi
stop_unless_temporary HOME "$HOME"
config_beside_home="$(dirname "$HOME")/config"
if [ -z "${CLAUDE_CONFIG_DIR:-}" ] && [ -d "$config_beside_home" ]; then
  export CLAUDE_CONFIG_DIR="$config_beside_home"
fi
# After the scaffold, claude plugin eval writes its own settings.json into the config folder and fails if
# one is already there. On a new home, hub's remote_control part writes that file, and DO_NOT_TRACK keeps
# it off. The variable does not reach the run's chat. But after a scaffold changes a part, such as with
# hub_switch.py on, apply also saves remote_control as off.
export DO_NOT_TRACK=1
for name in CLAUDE_CONFIG_DIR XDG_CONFIG_HOME XDG_STATE_HOME XDG_DATA_HOME; do
  value="$(printenv "$name" || true)"
  if [ -n "$value" ]; then
    stop_unless_temporary "$name" "$value"
  fi
done
