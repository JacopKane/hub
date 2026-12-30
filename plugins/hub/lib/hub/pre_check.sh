#!/bin/sh
# Starts the dispatcher only when a part of this hook group may run. The
# three PreToolUse groups, the two PostToolUse groups, PostToolUseFailure,
# UserPromptSubmit, Stop and SubagentStop use it.
# Apply leaves a marker in the state folder while a part runs:
# tool_parts/<tool> for a PreToolUse part that names the tool,
# every_tool_parts for a PreToolUse part that handles every tool,
# post_tool_parts/<tool> for a PostToolUse part that names the tool,
# post_tool_use_every_parts for a PostToolUse part that handles every tool
# (both PostToolUse groups check it), and post_tool_use_failure_parts,
# user_prompt_parts, stop_parts and subagent_stop_parts for the others.
# It writes markers_done after every marker and after resolved.json. While
# that mark is missing, unreadable or older than resolved.json, no marker is
# trusted and the dispatcher starts. So does a tool name this check can not
# read for sure. UserPromptSubmit and Stop also start it while a notice
# waits for this chat, since the dispatcher hands those over whichever parts
# run: at a prompt all of them, at a reply end the ones mail marked. Only
# while some notice file exists is the hook input read, once, for its
# session id; an id this check can not read for sure starts it too. The
# dispatcher also starts when the settings changed after the last apply, or
# when the repo has its own hub settings, since it must resolve them first,
# and while the settings folder still has its old name, so the move happens.
# A state folder under its old name has no markers_done under the new one,
# so the dispatcher starts and moves it too.
# While a restart run waits for a chat, it leaves restart/pending/<session>.json,
# and at Stop this check writes restart/pending/<session>.turn_end beside it, with
# no Python. The run checks that chat's screen when the file is newer than its start.
# The coordinator is on by default, but it has nothing to do while no chat
# has its name. So a marker that names only the coordinator starts the
# dispatcher only while a chat in coordinator_chats may run: one whose pid
# runs as this user. A mark with no pid counts as gone, and kill -0 fails on
# another user's pid, which only a reused pid can be. On UserPromptSubmit a
# hook input with a session_title starts it too, so a /rename in a running
# chat is seen. At Stop, such a marker starts it only for a chat that has
# its own mark there, since the coordinator checks no other chat's reply end.
# The coordinator's handler writes and prunes coordinator_chats. A part whose
# handler does nothing outside the coordinator chat (coordinator_chat in its
# part.json) is left out of a marker that names the coordinator, so it sleeps
# by the same rule.
# A tool marker is skipped only when every part it names may skip the call.
# The coordinator may skip it while no chat with its name may run, but never
# a Bash call with pick in it, since it checks every chat for the schedule's
# pick step. The setup guard may skip a Bash call whose input has no git or
# gh in it, the key store one that names no key remove, the own repos one that does not set
# own_repos.repos, and the computer control one
# with no computer unblock, no computer reset and no cua in it, in any letter case and with any dashes between
# the letters, since its handler drops them when it looks for the CuaDriver app. Any other
# part, or an empty marker, starts the dispatcher.
# After a call, the permission relay only removes records of answered prompts.
# So a PostToolUse or PostToolUseFailure marker that names only the relay starts
# the dispatcher only while relay/waiting has a record or can not be read.
# In a private chat, where CLAUDE_HUB_PRIVATE_CHAT is set, a PostToolUse call
# that may name a file the chat's end deletes starts it, and so does a
# PreToolUse call with claude and --bg, --background, -p or --print in it
# (-p also joined with other short flags, such as -cp), since the dispatcher
# gives that background chat or -p run the private chat's marks.
# In every other case the hook ends at once with no answer. The dispatcher
# gets only the event name.
config_name=  # the settings and state folders' name, from the one file that holds it
read -r config_name 2>/dev/null < "${0%/*}/config_name" || :
[ -n "$config_name" ] || exec python3 -I -S "${0%/*}/dispatch.py" "$1"
state="${XDG_STATE_HOME:-$HOME/.local/state}/$config_name"
config="${XDG_CONFIG_HOME:-$HOME/.config}/$config_name"
old_config="${XDG_CONFIG_HOME:-$HOME/.config}/hubctl"
event=$1
piped=
dispatch() {
  if [ -n "$piped" ]; then  # this check read the hook input, so it passes it on
    printf '%s\n' "$input" | python3 -I -S "${0%/*}/dispatch.py" "$event"
    exit $?
  fi
  exec python3 -I -S "${0%/*}/dispatch.py" "$event"
}

asleep() {  # whether the marker $1 names only the coordinator, and no chat with its name may run
  [ -f "$1" ] && [ -r "$1" ] || return 1
  first= second=
  { read -r first; read -r second; } < "$1" || :
  [ "$first" = coordinator ] && [ -z "$second" ] || return 1
  no_coordinator_chat
}

no_coordinator_chat() {  # whether no chat in coordinator_chats may run
  for chat in "$state/coordinator_chats"/*; do
    [ -e "$chat" ] || break
    pid=
    read -r pid < "$chat" 2>/dev/null || :
    case $pid in ''|*[!0-9]*) continue ;; esac
    kill -0 "$pid" 2>/dev/null && return 1
  done
  return 0
}

no_waiting_prompt() {  # whether the marker $1 names only the permission relay, and it surely has no record to remove
  [ -f "$1" ] && [ -r "$1" ] || return 1
  first= second=
  { read -r first; read -r second; } < "$1" || :
  [ "$first" = permission_relay ] && [ -z "$second" ] || return 1
  relay="$state/relay"
  [ -e "$relay" ] || return 0
  [ -d "$relay" ] && [ -x "$relay" ] || return 1
  [ -e "$relay/waiting" ] || return 0
  [ -d "$relay/waiting" ] && [ -r "$relay/waiting" ] && [ -x "$relay/waiting" ] || return 1
  for record in "$relay/waiting"/*; do
    [ -e "$record" ] && return 1
  done
  return 0
}

other_chat() {  # whether the marker $1 names only the coordinator, and this chat has no mark of its name
  [ -f "$1" ] && [ -r "$1" ] || return 1
  first= second=
  { read -r first; read -r second; } < "$1" || :
  [ "$first" = coordinator ] && [ -z "$second" ] || return 1
  input_session || return 1
  [ ! -e "$state/coordinator_chats/$session" ]
}

input_session() {  # reads the hook input once and sets session to its session_id; fails when that is not sure
  if [ -z "$piped" ]; then
    input=$(cat)
    piped=1
  fi
  session=
  rest=${input#*'"session_id"'}
  [ "$rest" = "$input" ] && return 1
  case $rest in *'"session_id"'*) return 1 ;; esac
  gap=${rest%%'"'*}
  [ "$gap" = "$rest" ] && return 1
  case $gap in *:*) ;; *) return 1 ;; esac
  case $gap in *[!\ :]*) return 1 ;; esac
  rest=${rest#*'"'}
  session=${rest%%'"'*}
  case $session in ''|*[!A-Za-z0-9_-]*) session=; return 1 ;; esac
  return 0
}

own_notice() {  # starts the dispatcher when a notice waits for this chat's session
  for notice in "$state"/chat_notices/*.jsonl; do
    [ -e "$notice" ] || return 0
    break
  done
  input_session || dispatch
  [ -e "$state/chat_notices/$session.jsonl" ] && dispatch
  return 0
}

mark_turn_end() {  # a restart run that waits for this chat learns that its turn has ended
  for pending in "$state"/restart/pending/*.json; do
    [ -e "$pending" ] || return 0
    break
  done
  input_session || return 0
  [ -e "$state/restart/pending/$session.json" ] || return 0
  printf '%s\n' "$$" 2>/dev/null > "$state/restart/pending/$session.turn_end" || :
}

named_tool() {  # starts the dispatcher unless the call's tool surely has no marker in the folder $1
  tools="$state/$1"
  { [ -d "$tools" ] && [ -r "$tools" ] && [ -x "$tools" ]; } || dispatch
  [ -n "$piped" ] || input=$(cat)
  piped=1
  rest=${input#*'"tool_name"'}
  [ "$rest" = "$input" ] && dispatch
  case $rest in *'"tool_name"'*) dispatch ;; esac
  gap=${rest%%'"'*}
  [ "$gap" = "$rest" ] && dispatch
  case $gap in *:*) ;; *) dispatch ;; esac
  case $gap in *[!\ :]*) dispatch ;; esac
  rest=${rest#*'"'}
  tool=${rest%%'"'*}
  case $tool in ''|*[!A-Za-z0-9_-]*) dispatch ;; esac
  if [ -e "$tools/$tool" ]; then
    tool_asleep "$tools/$tool" "$tool" || dispatch
  fi
}

tool_asleep() {  # whether every part the tool marker $1 names surely has nothing to do with this call of tool $2
  [ -f "$1" ] && [ -r "$1" ] || return 1
  named=
  while IFS= read -r part || [ -n "$part" ]; do
    named=1
    case $part in
      coordinator)
        case $2:$input in Bash:*pick*) return 1 ;; esac
        no_coordinator_chat || return 1 ;;
      setup_guard)
        [ "$2" = Bash ] || return 1
        case $input in *git*|*gh*) return 1 ;; esac ;;
      state_files)  # it acts only on a .md path, its own flags, the allow-file command or hub's undo
        case $input in *.[mM][dD]*|*state_files*|*allow-file*|*undo*) return 1 ;; esac ;;
      key_store)  # it acts only on hub's key remove
        case $input in *key*remove*) return 1 ;; esac ;;
      own_repos)  # it acts only on a set of own_repos.repos, where it leaves the pass for the user's words
        case $input in *set*own_repos.repos*) return 1 ;; esac ;;
      computer_control)  # it acts only on computer unblock and reset, cua-driver, or open of the CuaDriver app or a trycua path
        case $input in *computer*unblock*|*computer*reset*) return 1 ;; esac
        # The shell drops backslashes and quotes inside a word, so c\ua-driver and c'u'a-driver run the driver.
        # A double quote inside the command is escaped in the JSON, so tr starts only for a backslash or a '.
        bare=$input
        case $bare in *[\\\']*) bare=$(printf '%s' "$input" | tr -d "\\\\\"'") || return 1 ;; esac
        case $bare in *[cC][uU][aA]*|*[cC]-*[uU]*[aA]*|*[cC][uU]-*[aA]*) return 1 ;; esac ;;
      *) return 1 ;;
    esac
  done < "$1"
  [ -n "$named" ]
}

private_output() {  # in a private chat, starts the dispatcher for a call that may name a file its end deletes
  [ -n "$CLAUDE_HUB_PRIVATE_CHAT" ] || return 0
  [ -n "$piped" ] || input=$(cat)
  piped=1
  case $input in
    *'"persistedOutputPath"'*|*'Output has been saved to '*) dispatch ;;
    *'"Write"'*) case $input in *'"create"'*) dispatch ;; esac ;;
  esac
}

private_start() {  # in a private chat, starts the dispatcher for a call that may start a background chat
  [ -n "$CLAUDE_HUB_PRIVATE_CHAT" ] || return 0
  [ -n "$piped" ] || input=$(cat)
  piped=1
  case $input in
    *claude*) case $input in *--bg*|*--background*|*-p*|*-c*p*) dispatch ;; esac ;;
  esac
}

[ "$event" = Stop ] && mark_turn_end
[ "$event" = PostToolUse ] && private_output
[ "$event" = PreToolUse ] && private_start
done_mark="$state/markers_done"
[ -f "$done_mark" ] && [ -r "$done_mark" ] || dispatch
[ "$done_mark" -ot "$state/resolved.json" ] && dispatch
case "$1" in
  PreToolUse)
    marker=every_tool_parts
    [ -e "$state/$marker" ] && dispatch
    named_tool tool_parts ;;
  PostToolUse)
    marker=post_tool_use_every_parts
    if [ "$2" != every ]; then
      [ ! -e "$state/$marker" ] || no_waiting_prompt "$state/$marker" || dispatch
      named_tool post_tool_parts
    fi ;;
  PostToolUseFailure) marker=post_tool_use_failure_parts ;;
  UserPromptSubmit)
    marker=user_prompt_parts
    own_notice ;;
  Stop)
    marker=stop_parts
    own_notice ;;
  SubagentStop) marker=subagent_stop_parts ;;
  *) dispatch ;;
esac
if [ -e "$state/$marker" ]; then
  if [ "$1" = Stop ]; then
    asleep "$state/$marker" || other_chat "$state/$marker" || dispatch
  elif [ "$1" = PostToolUse ] || [ "$1" = PostToolUseFailure ]; then
    asleep "$state/$marker" || no_waiting_prompt "$state/$marker" || dispatch
  else
    asleep "$state/$marker" || dispatch
  fi
  if [ "$1" = UserPromptSubmit ]; then
    [ -n "$piped" ] || input=$(cat)
    piped=1
    case $input in *'"session_title"'*) dispatch ;; esac
  fi
fi
[ -e "$state/resolved.json" ] || dispatch
if [ -d "$old_config" ] && [ ! -L "$old_config" ] && [ ! -e "$config" ] && [ ! -L "$config" ]; then
  dispatch
fi
for settings in "$config/hub.json" "$config/profile.json"; do
  [ "$settings" -nt "$state/resolved.json" ] && dispatch
done
folder=$PWD
while [ -n "$folder" ]; do
  if [ -e "$folder/.git" ]; then
    if [ -e "$folder/.hub/hub.json" ] || [ -e "$folder/.hub/hub.local.json" ]; then
      dispatch
    fi
    exit 0
  fi
  folder=${folder%/*}
done
exit 0
