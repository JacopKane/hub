# Tests by feature

This page lists every scenario under the part it checks, in the order of the [feature flags table](feature-flags.md#feature-flags). Each line is one scenario, named for what it checks. A part is thin when two scenarios or fewer check it.

A test file can check more than one part, and `tests/feature_map.json` says which of its scenarios count for each one. When several parts count the same scenarios, they are listed once, under the first of those parts, and the other parts link there.

`tests/make_test_map.py` writes this page from `tests/feature_map.json`, which names the parts of each test file. Do not edit the page by hand.

## core

272 scenarios.

`plugins/hub/mod/tests/hub.test.tsx`

- /hub prints what hub show prints, without a model turn
- /hub off changes the flag through the step, prints the row and redraws the band
- a change the user types or clicks runs the step with nothing on stdin, and the mod writes no file
- /hub doctor redraws the band, so a fixed problem leaves it at once
- /hub keeps quoted words together
- /hub prints the step's error when a change fails
- when the user has a /hub, the command is /hub-flags, the user's /hub still runs, and the band says so
- the mod tells the step which names were refused, so hub doctor can name the clash
- a change notice still comes before the clash line, so undo stays one key away
- when /hub-flags is taken too, hub has no command and the band says to rename the other /hub
- once /hub is free again, the mod clears the clash the step holds
- the first session that finds a clash shows its line and tells the step the band drew it
- a first session keeps its line while later reads return the record it just marked as drawn
- an offer that keeps the clash line away in the first session leaves the clash new for the next one
- a later session shows the line when the held clash was never drawn, as after an offer or a band that was off
- a later session with a clash the band already drew shows no clash line, and /hub-flags doctor still names it
- a clash that changed since the band drew it shows the line again
- when the first screen read fails, the band can not tell an old clash from a new one, so it shows the line
- when /hub and /hub-flags are both taken, every session shows the clash line, even after the band drew it
- a /hub change from … is refused in one line and changes nothing, while show still answers
- /hub board from … prints the board, and a task or page change in it counts as a change
- /hub tasks from … prints the task list, since it only reads
- /hub-flags refuses a change that did not come from the user too
- a change the user sends through the Remote Control bridge goes through
- a session start and a turn end do not wait for the step, and the band keeps its last state meanwhile
- turn ends that come while the step is still reading share one more read
- a session start does not wait for a step that never answers

`plugins/hub/mod/tests/picker.test.tsx`

- /hub pick opens the picker pane with the keyboard, and it reads the full model
- the band's features button opens the picker too
- the picker rows equal the model, and only the first family with a new or waiting part starts open
- with nothing new, the first family with a part that is on but waits starts open
- a new part shows new, and so does its family
- instructions sit behind one row per part, and value lines are not buttons
- a press on an off row runs on, and a press on an on row runs off, with nothing on stdin and no file written
- a privacy check turns off only through its own control
- a select runs set with the picked mode
- a child that is on under an off part shows [~] and says what it waits for
- u takes back the changes this visit made, newest first, and shows only while there is one
- quick presses and quick undos run one after the other, so each change is taken back once
- a change taken back elsewhere leaves the undo of the pane, which then takes back the one before
- when the list can not be read after a change, a toast says the change is saved
- a change the step refuses says why in a toast, and the row keeps its mark
- when the step does not answer, the pane says so in one line
- a pick from … opens nothing and says only the user can open it
- at 40 columns every name fits, and no does text is drawn
- at 40 columns the legend, the keys and undo come after the list and stay in view wherever the ring is
- at 40 columns Up and Down walk the ring one control at a time through the whole list, past ▼ and ▲, and round at both ends
- the list window keeps its last row for ▼, and a row for ▲ while lines are hidden above
- at 140 columns the keys line is drawn after the list
- at … columns no control comes before the first family row, also once undo shows
- at 40 columns a second Enter on the same place takes the same row back
- at … columns the last undo lands on the row it took back
- at 40x13 the last undo of a row the list moved past brings the list back and lands the ring on that row
- a move onto ▲ or ▼ from a control the list does not draw lands on the last or the first drawn list row, whichever side the arrow came from
- after the last undo the stored focus is the landing row, so the narrow does line follows the ring
- a last undo of a row in a folded family lands on the family line
- a last undo of a row in a closed part lands on the part row
- a last undo of an instruction row lands on the instructions fold while it is folded
- an undo stack stored as plain strings before rows were kept still undoes, and lands nowhere
- opening a family keeps the open family above it open, and the ring stays on its header
- at … columns a press or a pick on any control leaves every control above it as it was
- a picker state stored before families opened on their own still loads, with its one family open
- at 100 columns a part row shows what it does

`tests/test_beta_stage.py`

- a beta part stays off is never offered and every door names its group
- setup leaves a beta part off and every step that turns one on notes the beta
- a beta flag that could default on or sit outside a beta part fails the tree check

`tests/test_cursor_support_removed.py`

- a fresh install offers and writes nothing for cursor
- the first apply after an update removes what an older hub wrote for cursor
- the doctor does not crash on a clash record that hub 0 20 7 wrote for a folder

`tests/test_dispatch_order.py`

- the hooks file starts the dispatcher only for the tools parts handle
- the group for every other tool starts python only when a part that handles every tool may run
- the post tool use and stop groups start python only when one of their parts may run
- the prompt group starts python for one of its parts or a notice that waits for a chat
- the group for named tools starts python only for a tool that a running part names
- markers the check can not trust start the dispatcher
- without a done mark the other groups start the dispatcher too
- the bash group starts python only while a part that names bash runs
- the bash group starts python for computer control only when a command names cua
- a handler that needs an empty option loads only once the option is filled in
- a bash call a part lets through loads only the code it needs
- a marker that can not be read or is empty still starts the dispatcher
- a tool name the check can not read starts the dispatcher
- after a call the relay starts python only while a prompt may wait
- the post tool use group for every other tool starts python only while a part handles every tool

`tests/test_doors.py`

- show and the screen model print the same tree and strip on day 9
- an undo from the strip restores the old value and pins it
- an offer goes when the user says on or no and pin keeps a value
- an undo of an older no never drops the on the user chose after it
- project and local write their own files
- status band first digit takes 1 to 7
- an older line keeps its undo only while its flag holds the value it set
- an undo of a project value checks the project file not the user file
- the band reads its flags and each line mark from the screen model
- a change line leaves the strip after a few minutes and its undo still works
- history lists a change that left the band so undo by its id still reaches it
- a change after a cut off history line is kept and undo takes back that one
- history shows the last 20 changes and says so when there are none
- a line time in hours from an older hub is dropped and the minutes default holds
- an older settings file that names the state line loses it on the next write
- while away guard counts the user away a change stays in the strip until they are back
- flags no code ever read are dropped from an older settings file
- an older install loses what the removed parts left behind
- the mod tests draw the band from the real day 9 model
- a part command named in part json runs through the step
- the doctor names broken links the cost an untested version and disable all hooks
- an update lists new behaviors with an undo and new parts as offers
- the core verbs and the part commands are listed in help
- when claude code refuses hub the doctor names the clash and the name the mod took
- mod command refuses input that is not its record
- the shipped tested versions file lists the recorded claude version
- the hub skill is named switch so the mods hub command can register
- the command the switch skill names changes a flag and prints the row
- an install that set the dialog check loads clean and a thin dialog opens

`tests/test_error_paths.py`

- settings that do not parse log the error and let every call run
- a part that crashes logs the error and lets a push run
- a chat part that fails stops no gate after it and changes no input
- an input nested too deep to copy switches no gate off
- half an emoji in the text of one part costs no refusal of another
- a second run of a call asks the parts again only when a part failed in the first
- hubs own update line that fails costs a chat start no answer of a part
- a profile hub can not use reads as empty stays as it is and the doctor names it
- hook input that is not json or an unknown event gets no answer
- the step explains each mistake and changes nothing
- a call lock another process holds lets the call run within the hook time
- settings and state from a hub that had the review loop load with no error
- a python older than hub needs is named where hub fails and in the doctor
- an empty or damaged state file of hubs own stops nothing and a copy stays
- a chat whose folder was removed gets every answer from a copy an update replaced with or without a cwd
- the doctor counts the periodic checks errors under their parts with their types and none of their text
- the doctor names a refused alarm and counts a reload with no chat listing under restart
- a call cut at the time limit leaves one line that the doctor counts under the part that ran

`tests/test_link_record_crash.py`

- apply that stops between two links is finished by the next apply
- uninstall right after a stopped apply removes the link hub made
- a users file or link at a path a stopped apply planned is never touched
- a link of the users in a folder an older hub made is never written through or removed
- the record marks a step before a stop can leave it half done
- a folder hub can not write to stops only the links in it

`tests/test_newest_copy_wins.py`

- an older copy leaves a newer build alone and a newer copy takes over
- an offer taken in an older chat is linked on the newer copys next run
- a copy of the same version rebuilds as before and 0 21 equals 0 21 0
- without a trustworthy record an older copy builds as before
- an older copy builds again once the newer copy is taken out

`tests/test_no_rewrite_under_auto.py`

- in auto mode no part changes a call and every note stays
- in auto mode the dispatcher refuses a send or agent call a part changed and other calls keep the change
- in auto mode another parts refusal of a changed send wins and a missing refusal text still refuses

`tests/test_off_because_of_a_bug.py`

- the user hears once per update that a flag is still off because of a bug
- one line names each scope holds clean text and counts the rest
- a damaged file or version never stops a chat start
- one reader gets the line the coordinator first

`tests/test_one_switch.py`

- a parts mode caps its children and turning it off keeps their values
- the highest scope wins and the local file stays out of git
- a value equal to the default is dropped unless pinned
- a part that is new in an update and starts on runs with no step by the user
- relevance hides and never turns off
- two doors change two flags at once and both survive
- a linked settings file stays a link
- edits to different flags on two machines merge without a conflict
- the dispatcher does less than 200 ms of work with every part on
- the scrub scan fails on planted values and names the class
- the scrub scan finds links into private pages but not made up ones
- a page link passes as made up only when its id is zeros
- page hosts are found in any case
- a manifest that names an unknown id or holds code fails the check
- a second run of the same tool call returns the first answer
- the manifests schemas and hooks files agree

`tests/test_orphaned_copy_no_build.py`

- an orphaned copy leaves the links and built files as they are and its hooks still work
- after an uninstall no chat on an earlier copy brings hub back and a reinstall does
- a checkout outside the plugin cache still runs after an uninstall of the installed hub

`tests/test_other_tiers.py`

- every tool other than bash and monitor reaches the dispatcher once
- a handler that names an unknown tool to run in is a tree error

`tests/test_parts_on_by_default.py`

- a part or switch that starts off names its reason
- an update turns the part on for everyone who did not turn it off
- an off that an earlier hub kept only in its history stays off after the update
- an off for one repo stays off there after the update
- an off for a repo that is missing or broken at the update is stored once the repo is back
- an off from a chat that still runs the earlier copy stays off
- an entry taken out by hand stays out when everything happens in one second
- an off only the history holds survives a damaged line and a missing resolved file
- an off by claude is stored also while the part starts off
- an update says what it turned on and off
- an update leaves the users own agent alone when a new agent of hub has its name

`tests/test_picker_model.py`

- the full model gives each row its kind type values and what it waits for
- a part that is on waits for the part it needs
- the band model and the mod fixtures follow the real model

`tests/test_pin_guard_bypasses.py`

- a change from a tool call is set by the model and is never a pin
- setup can not lower a gate or a privacy check
- setup with a forged pending file can not lower a gate
- setup refuses a reply to a question it did not ask
- a flag id that only looks like a protected one changes nothing from a tool call or from hub
- a gate value with odd case spaces or quotes is refused even for the user
- a scope given twice uses the last one and a project file never lowers a privacy flag
- a half written settings file is refused and never overwritten

`tests/test_pins_from_tool_calls.py`

- a flag nobody pinned still changes from a tool call so the switch skill works
- a hook process is not a tool call
- the clock reads hub test now

`tests/test_plain_words.py`

- plain words turn a normal part off and undo brings it back
- the switch skill tells claude to change parts from plain words
- a tool call raises a gate and lowers it again as the switch skill asks
- uninstall from a tool call takes hub out and keeps the users settings file
- the switch skill covers undo by id and uninstall
- the settings folder moves to its new name and keeps every choice
- an old settings file that still names the retired text gate loads and the check finds nothing
- a settings file with the retired self protection flags loads with no error
- no file under bin ships
- no user facing text names the old command line tool

`tests/test_relay_input_guard_texts.py`

- the refusal names the part and how to get the call through
- the limits page lists the auto mode limit among the known limits

`tests/test_removed_background_jobs.py`

- an update takes away the old flush job and its shim and drops its flags
- the cleanup with no record a plist already gone or systemd instead of launchd
- uninstall takes away an old flush job too
- the old flush job is found by its own name when the state folder holds nothing of it
- the bin folder goes with the shim unless something else is in it

`tests/test_removed_chrome_lock.py`

- an install that still names the chrome lock shows applies and undoes cleanly
- hub ships no chrome lock part command or text

`tests/test_removed_live_notes.py`

- an install that still turns on live notes applies shows and undoes cleanly
- hub ships no live notes part text or default

`tests/test_removed_queue.py`

- a message the old queue held goes back to its sender and the queue folder goes
- a message with no sender or a broken line is kept for the user
- uninstall keeps a message the old queue held for the user
- old queue settings load clean and a send to an idle chat is never held

`tests/test_removed_tier_guards.py`

- an install that ran the two guards loads clean and neither stops a call

`tests/test_removed_write_gates.py`

- an install that ran the slack and sentry gates drops their flags and hook marker

`tests/test_retired_pr_test_gate.py`

- a settings file that still turns the pr test gate on loads and the doctor finds nothing

`tests/test_rules_and_writing.py`

- a settings file that does not parse stays as it is and the doctor names it
- an install that ran the link check loads clean and a reply with bare references ends
- a hub link deleted before setup waits for setup and then turns its part off
- a section for one value of an option stays only while the option has that value
- a section marker with a value the option does not have is an error not a dropped section

`tests/test_scopes.py`

- a cloned repos settings can raise privacy but never lower it
- a cloned repos settings can not switch off the setup guard or change its hub repo
- a cloned repos settings can not add to a list that loosens a guard
- the answer names the repo file that wins over a value the user just set
- project scope needs a git repo and undo goes back to the repo it changed
- a local file that git tracks counts as project scope and doctor warns about it

`tests/test_server_parts.py`

- a part that owns a server shows it in the part list and the doctor and a plugin without servers is as before
- every server in the plugin has exactly one owning part and each mistake is named

`tests/test_skill_pack_texts.py`

- the zone texts fill the values their logic passes

`tests/test_slot_hook_skips_subagents.py`

- a main chat gets the start text at every start and a compacting subagent gets none
- a compacting subagent leaves the setup text the tuners lines and a skill reload for the main chat

`tests/test_start_text_and_links.py`

- a changed agent gets a built copy and a new link the folder watch sees
- apply never replaces a file that is not its own link
- a users own link at a recorded path is never replaced or deleted
- a users agent of the same name holds the hub link with an offer to switch
- a deleted hub link becomes a pinned off with one line
- a hub link deleted between sessions is seen at the next session start
- text that needs more than eight slots makes the doctor warn
- after an update every link points at the new copy
- the dispatcher asks for a skill reload after apply changed a skill link
- a built skill asks for a reload only when its built text changes
- an apply that stops after it rebuilt a skill still asks for a reload
- turning off a skill that stops while its link goes still asks for a reload
- apply makes the agents folder and the doctor says a new session is needed
- the note about the new agents folder stays for the session whose start made it
- a slot stays under the limit counted in utf16 units
- show counts the listing and the start text
- uninstall removes every recorded link and keeps the users files
- uninstall puts the users held agents back and names each one it can not
- uninstall stays until a new install
- a users agent of the same name is named by apply and by the doctor
- uninstall keeps the users earlier values while it can not put them back

`tests/test_state_folder_move.py`

- a fresh install keeps its state in the new folder
- an earlier install is moved once with its data and its links point at the new folder
- with both folders the new one is used and the old one is left alone
- a chat that still runs an earlier hub writes into the moved folder and uninstall removes the link
- when an earlier hub makes its folder again during the move both folders stay and nothing fails
- remote control keeps the users earlier false through the move

`tests/test_switch_from_a_tool_call.py`

- a tool call turns off a gate and a privacy check and makes the users choices with undo lines
- a value the user set by hand changes from a tool call and setup and the tuner still leave it
- an install from before loads clean and its doors folder goes

`tests/test_two_settings_folders.py`

- an apply in a second settings folder keeps the first folders links and each folders hooks stay quiet
- deleting the settings folder that applied last turns no part off
- a folder named with a trailing slash owns its links and a link deleted there waits for its own apply

## tuner

52 scenarios.

`plugins/hub/mod/tests/hub.test.tsx`

- the band shows the tuner's line with undo, then the offer with turn on and no (…)
- the mod asks the model beside the chat, pipes only the pick to hub tuner decide, and the band shows the tuner's line
- after …, the mod gives the list back to the next chat and decides nothing
- when hub tuner decide refuses the pick, the mod gives the list back
- when the request holds no candidates, as when a chat decided first, the mod calls no model
- the mod tries each list once, and a newer list gets its own try
- with tuner.tune.side_call off the mod leaves the candidates to the chat
- a session start and turn ends do not wait for the model, which answers at its time limit

`tests/test_never_offered.py`

- a part that starts on drops its open offer and runs for a user who never turned it off
- a part that starts on stays off for a user who said no and setup never offers it

`tests/test_other_tiers.py`

- each reminded agent is judged at most once by whether it ends within ten replies

`tests/test_pin_guard_bypasses.py`

- the tuner can not lower a gate from a forged list
- forged signals never make a protected flag a tuner candidate
- a pin that lands while the tuner writes still holds

`tests/test_question_look_back.py`, 6 scenarios, listed under [coordinator](#coordinator).

`tests/test_setup_and_tuner.py`

- first run on a work laptop scans asks at most three questions and turns on the starting set
- a new user has builder and the tier rule from the start and can turn both off
- a skipped question changes nothing
- a setup option that would lower a protection says that setup leaves it
- compare rules turns off a hub instruction the user already has
- setup run again never turns on a part the user turned off in a chat
- setup and the tuner do not repeat a change the user took back in a chat
- an instruction the user turns on in a chat while setup or the tuner waits for an answer stays on
- a profile fact the user types is pinned so a scan leaves it and a tool call can change it
- on day 9 the tuner turns off the dash warning with one line and an undo and never touches a pinned flag
- the tuner runs at most once a day and only with new signals
- the tuner never picks a flag a project file sets
- the tuners line shows once as a system message
- a damaged line or a failing step costs no tuner notice
- a notice that always fails and damaged tuner files stop no other notice and no later change
- a history hub can not read for a while costs no notice and one broken notice is dropped after five tries
- a band record hub can not use stops no tuner stays as it is and the doctor names it
- where no engine line shows the tuners change the start text holds it once
- when the band showed the tuners change the next start text does not repeat it
- when the start text told the tuners change the band does not show it again
- a screen read without the band mark hides no notice
- where the mod runs the candidates go to its side call and the chat stays clean
- when the side call gives up the next chat gets the list once and the mod does not ask again
- hub offers to turn off a reminder once thirty agents were judged and a third or less followed
- each answer to the offer ends it for good and undo brings the reminder back
- only a reminder the user left alone is offered and never a protection or a gate
- with the offer switch off neither the band nor show has the offer
- the hub setup skill runs setup with one dialog
- every text names an agent by the name in its agent file
- setup takes the background from the users rules and never changes one the user set
- setup asks for the background only inside its limit and keeps the users answer
- setup says which part it turned off and a broken claude json stops nothing

## hub_style

4 scenarios.

`tests/test_rules_and_writing.py`

- an output style the user picks becomes a pinned choice with one line
- a settings file that does not parse stays as it is and the doctor names it
- uninstall puts back the values hub wrote

`tests/test_start_text_and_links.py`

- hub leaves the users output style while it can not write its own style file

## humanize

1 scenario, thin.

`tests/test_rules_and_writing.py`

- hubs humanize points to the users own skill

## learn

22 scenarios.

`tests/test_learn.py`

- an update brings hub learn to every user and keeps their own learn skill
- the zone command answers ok or ask and writes nothing
- when the users claude folder is shared too the zone command offers only to show the rule
- the zone command reads the git config the users own git reads

`tests/test_learned_rules.py`

- a learned rule that is corrected again comes back to the coordinator or the chat of its project
- a rule that left its file is not judged a quoted rule still counts and a quiet lesson turns unclear on day sixty
- the ledger is data so stored words are quoted and cut and a broken entry or odd file is not judged
- keep with the printed section finds a heading that prints differently and two such headings are refused
- recording again replaces the lesson bad calls write nothing and two at once keep both
- a live lesson and its corrections do not count as old ledger entries

`tests/test_lessons_recorded.py`, 6 scenarios, listed under [coordinator](#coordinator).

`tests/test_plan_summary_and_learn_in_hub_texts.py`, 1 scenario, listed under [coordinator](#coordinator).

`tests/test_skill_pack_texts.py`

- the learn skill checks the zone before each write and marks only its three switchable sections
- the learn skills texts are ready to go live

`tests/test_user_picture.py`

- a wish said for a garden job is shown to the coordinator at each start and moves last when said again
- twelve list lines from ninety days ago never count as old and the main chat sees all of them
- a hostile list line is quoted a wish outside the list is not shown and off or unreadable shows nothing

## pr_gif

3 scenarios.

`tests/test_pr_gif.py`

- a new install lists hub pr gif and its text walks from recording to the caption
- an update that brings pr gif turns it on and links the skill and an off takes it away
- the skills own commands give a picture of a flash of a tenth of a second

## path_rules

1 scenario, thin.

`tests/test_rules_and_writing.py`

- a path rules text arrives the first time a matching file is read

## working_rules

24 scenarios.

`tests/test_keep_own_control.py`

- every new chat and hubs worker and builder carry the rule and each switches off alone
- the room for the rule comes from six cuts that each keep their meaning

`tests/test_rules_and_writing.py`

- turning off one rule removes only that sentence and the slots keep whole rules in tree order
- the rule to do an ordered job now loads by default and turning it off drops only that rule
- the sign in code and blocker check rules load by default hold their limits reach agent briefs and switch off one at a time
- the rule to add no unordered limit loads by default asks first with its reason and switches off alone
- a run on the users own plan is not spending and only real new money still waits for a yes
- a harmless local step is settled without a question or a warning and the rule switches off alone
- an order to read the users own file covers the download the converting and removing its copies
- a choice between two product directions is still asked though it has a recommended answer
- after a yes to a job its questions wait until the result runs and was checked then come together
- a trade off is tested side by side yes rows come as calm dialogs and an application fits its post
- the rule to save a reply as a draft in its own box starts off holds its limits and switches alone
- a fresh install reads the whole story before any draft the user sends and the rule switches off alone
- the rule to state the reason not who asked loads by default and turning it off drops only that rule
- a fresh install asks for a plan summary and plain charts and each rule switches off alone
- the shared link eval is laid out the way the eval runner reads it
- questions fit the user from the first chat and the profile adds one safe line
- a fresh install offers a reply it could send takes only the users own yes and never hands it over

`tests/test_second_reader_texts.py`, 1 scenario, listed under [coordinator](#coordinator).

`tests/test_start_text_and_links.py`

- a new chat gets the open the page sentence once at the start of the code rule and loses it when lobby switches the rule off

`tests/test_work_rules_texts.py`

- every chat asks for the test log shows directions as a page and keeps files in a lasting folder
- the agents that run tests and the topic chats name the log with each test result
- commits in a public repo use utc also when one is amended

## main_chat_file

13 scenarios.

`tests/test_main_chat_file.py`

- a main chat gets the users file at every start and a compacting subagent gets nothing
- an edit to the file reaches the next session and a deleted file leaves no trace
- a long or odd file spreads over the slots and a piece too long for any slot is named
- a file too big for the slots leaves every hub start text in place and names the sections left out
- hundreds of sections left out keep the ones that fit and the line names twenty
- an unreadable file gives no text and a doctor line
- no repo file shared or local changes which file the start text reads

`tests/test_main_chat_file_default.py`

- with no setting changed the part runs and a main chat starts quietly without the file
- the update that ships the part turns it on for a user who had hub before
- a path the user set still gets the doctor line when its file is missing

`tests/test_main_chat_file_texts.py`

- the doctor line names the missing file and three ways out
- the start text line names the sections left out and points to the file
- the flags page lists the main chat file after the working rules and says it starts on

## pr

28 scenarios.

`tests/test_pr_skill.py`

- a new install links hub pr with one section per method and the safety rules outside them
- each method drops alone when switched off and comes back
- open as picks the draft or the ready line
- a repo settings file and every method off still keep the safety rules
- every text the skill or its scripts use is a pr text and each text is used
- a body with a tested part or a tag fails by kind and line and a story body passes
- the two example bodies of the pr rules pass and the old shaped bodies of the same prs fail
- a mention after comment marks and backticks is found and code mail and packages are not
- a private word in a body is named by its line and never printed
- hubs shape fails a heading a tested part a fourth story an empty fold and the wrong order by line
- hubs shape needs a story outside the folds and a body without a picture gets a notice
- a body over a minute of reading fails in hubs shape and gets a notice under a template
- code charts images folds and comments do not count toward the length
- a readme gets a notice over 600 words without alt text and table marks and never fails
- a repos pr template wins over hubs shape with its headings tested part and long text
- the check finds bare references with its own patterns
- the step refuses wrong words and a switched off part
- night hold uses away guards time zone
- without away guard the night hold uses the system time zone
- the night hold never holds when it is off or the hours are empty
- a new install holds steps from 22 to 7
- quiet hours hub can not read are refused and a stored one gets a message
- the night of a clock change ends at the hour the user set
- the utc commit method names every command that writes commits
- a body draft goes from findings to clean from a file and stdin and an empty body fails deep in a real repo
- the night hold the skill names follows a repos hours and away guards zone
- the body check and the night hold read settings and write nothing on a fresh or a set up home
- an apply does not read every part again for each section

## own_repos

10 scenarios.

`tests/test_own_repos.py`

- every answer of the newest dialog adds a repo but an older dialog or one before a typed message does not
- a chat in a named repo gets the rules and no other chat does
- a cloned repo that names itself gets nothing and the doctor says why
- repo files setup and the tuner can not turn the part on
- an empty list loads nothing
- a fork names only the users own repo
- only the users own words add a repo
- as it ships naming garden alone gives a chat started in garden or its worktree the merge rules and a chat started above it an agent or fern nothing

`tests/test_own_repos_texts.py`

- each own repos line is one plain line that names what runs and what still waits
- the flags page lists own repos after the pr rules and says it starts on

## setup_guard

7 scenarios.

`tests/test_setup_guard.py`

- a new hook is refused on commit and on push until a commit says it is personal
- a rebased draft passes on push and the guard leaves other repos and unreadable calls alone
- the guard costs nothing until a maintainer sets hub repo and only git calls start python
- the guard follows variables subshells pipes and paths and lets the same shapes pass in another repo
- a command too deep or too long to check may not commit and a long everyday one still passes

`tests/test_setup_guard_texts.py`

- each refusal is one plain line that names the way on and the off switch
- the flags page lists the setup guard as a part after own repos and not as planned

## scout

7 scenarios.

`tests/test_latest_models.py`

- shipped agents name aliases and no part ships a fixed model id
- a model the user pinned survives updates and the rest follows the new release
- a version pinned for the user stays when it is todays default
- setup and the tuner still leave a default out of the file

`tests/test_other_tiers.py`

- each agent the user switches on adds its row
- the new agent texts stay generic
- every tier carries its new checks as switches and keeps its ledger notes

## researcher

6 scenarios.

`tests/test_latest_models.py`

- shipped agents name aliases and no part ships a fixed model id

`tests/test_other_tiers.py`

- each agent the user switches on adds its row
- each new agent has its model tools and one marked section per instruction
- the new agent texts stay generic
- the shipped agent parts are on by default
- every tier carries its new checks as switches and keeps its ledger notes

## worker

8 scenarios.

`tests/test_keep_own_control.py`, 2 scenarios, listed under [working_rules](#working_rules).

`tests/test_latest_models.py`, 1 scenario, listed under [researcher](#researcher).

`tests/test_other_tiers.py`, 5 scenarios, listed under [researcher](#researcher).

## builder

10 scenarios.

`tests/test_keep_own_control.py`, 2 scenarios, listed under [working_rules](#working_rules).

`tests/test_latest_models.py`, 4 scenarios, listed under [scout](#scout).

`tests/test_other_tiers.py`

- each agent the user switches on adds its row
- the new agent texts stay generic
- every tier carries its new checks as switches and keeps its ledger notes
- hubs builder takes over by name when the users own file goes and steps back when it returns

## reviewer

6 scenarios.

`tests/test_latest_models.py`, 1 scenario, listed under [researcher](#researcher).

`tests/test_other_tiers.py`, 5 scenarios, listed under [researcher](#researcher).

## planner

8 scenarios.

`tests/test_latest_models.py`, 1 scenario, listed under [researcher](#researcher).

`tests/test_other_tiers.py`

- each agent the user switches on adds its row
- each new agent has its model tools and one marked section per instruction
- the new agent texts stay generic
- the shipped agent parts are on by default
- every tier carries its new checks as switches and keeps its ledger notes
- critic on xhigh and planner on max keep their names tools and every section

`tests/test_rules_and_writing.py`

- the planner opens with the summary and draws plain diagrams also when the chat rules are off

## critic

8 scenarios.

`tests/test_latest_models.py`, 1 scenario, listed under [researcher](#researcher).

`tests/test_other_tiers.py`, 6 scenarios, listed under [planner](#planner).

`tests/test_second_reader_texts.py`, 1 scenario, listed under [coordinator](#coordinator).

## sweeper

2 scenarios, thin.

`tests/test_sweep_texts.py`

- the sweeper agent is read only walks the route ladder and leaves chats as it found them
- the flags page lists the sweep after mail and the sweeper after critic

## tier_rule

6 scenarios.

`tests/test_mute_media.py`

- a chat or agent that opens a page is told to mute it and nothing else changes

`tests/test_other_tiers.py`

- each agent the user switches on adds its row

`tests/test_second_reader_texts.py`, 1 scenario, listed under [coordinator](#coordinator).

`tests/test_start_text_and_links.py`

- turning off one tier rule sentence removes only that sentence from the start text
- risky steps get their own small call and the coordinator relays only the users words
- tier rows follow the agents that run

## context_budget

25 scenarios.

`tests/test_compaction_loop.py`

- three auto compactions in ten minutes warn the main chat at its next start
- a manual compact or a typed prompt clears the count but a chat message does not
- a subagent that compacts often is skipped
- a chat that starts close to its compaction point is warned at the second compaction
- a compaction window that leaves too little room warns at the next start
- a broken transcript or state file exits 0 quietly
- a loop in one chat shows one alarm in every other band until the loop is over
- two looping chats show two alarms and each leaves when its own loop ends
- a held alarm file costs the loop warning nothing but a short wait
- the switch off gives no output

`tests/test_other_tiers.py`

- an agent is reminded once each time its context crosses a point
- a reminder that fails names itself in the log and a damaged state file starts over
- a brief can move the first reminder up to a cap
- an agent is reminded when its steps cross a point even with a small context
- the main chat is reminded to hand reading to agents
- a step that adds far more than a normal read tells that chat once and normal steps stay quiet
- a compacted agent gets a note with its full transcript
- models the user lists get no hand back reminder but still get the note
- the budget finds an agent transcript by its usual path and stays quiet without one
- each reminded agent is judged at most once by whether it ends within ten replies
- the main chat is told once a day when the ledger outgrows its limits
- the main chat is told when the memory folder outgrows its limits and the limits can move
- the size reminder stays quiet when all is under the limits or the files are missing
- the context budget runs by default

`tests/test_step_jump_texts.py`

- the step jump line names the growth and lets a chat that needs it all go on

## state_files

15 scenarios.

`tests/test_state_files.py`

- a new findings file beside the ledger is refused and named both homes while the ledger and memory pass
- a new ledger passes by write by edit and by the shell in a folder that has none
- edit on a missing state file is refused and an edit on an existing one passes
- shell forms that make a new note are refused while ledger appends and scratch files pass
- the allowed list the switch a custom ledger and a new live notes file
- no topic chat no coordinator agent and no plain set changes the allowed list
- the coordinator adds a path only with the words the user typed or picked in its own dialog
- allow file commands that run at once keep every path
- no topic chat no agent and no coordinator without the users words turns the guard off or undoes it
- the coordinator lowers the guard with the users newest words and the user lowers it outside a chat
- every answer of the newest dialog lowers the guard but an older dialog or one before a typed message does not
- with no coordinator chat the users one chat lowers the guard and adds a path with their words
- the hooks start python for the guard only when a call names a md file or the list
- the part has two texts one for a new file and one for every change to the guard
- the flags page lists state files as a part that starts on and no longer as planned

## away_guard

7 scenarios.

`tests/test_away_guard.py`

- as a hub user away when claude asks me a question it reaches me with at most a note
- a message from an agent or another chat never counts as the user typing
- while the user is away a message from an agent or another chat does not bring them back
- quiet hours count as away in the time zone the user set
- a print run and a dialog that closed by itself are no sign of the user

`tests/test_question_order.py`, 2 scenarios, listed under [coordinator](#coordinator).

## knowledge_only

2 scenarios, thin.

`tests/test_knowledge_only.py`

- a pasted page with no ask gets a reminder to explain not act
- thousands of blank lines in a prompt do not hold it up

## coordinator

449 scenarios.

`plugins/hub/mod/tests/hub.test.tsx`

- the coordinator sends each due job every 30 seconds, even in a main turn, and saves a failed send as refused
- a job for the coordinator's own chat is submitted there as hub's prompt, and other chats' jobs do not wait for it
- a prompt that Claude Code drops or fails in the coordinator's own chat is saved as refused, after the delivered save
- on a Claude Code that can not submit a prompt, the coordinator's own job ends as refused and nothing throws
- a refused send carries a short reason with no control characters, and no reason at all when there is none
- the add dialog shows only while the coordinator is idle, one at a time, and its answer is picked once
- a chat without the coordinator mark runs no schedule timer, and the timer stops when the mark goes or the session ends
- the periodic check runs every five minutes, with --busy while the coordinator is not idle, --typed while its box has text, and one prompt waits at a time
- a coordinator in a main turn that never ends still sends its due work, one message at a time, and reports each one
- with upkeep off the mod runs no check, even while the schedule runs, and the check starts when upkeep comes on
- a periodic prompt is not submitted when the user starts typing while the check runs
- the coordinator chat runs its own check again every 10 minutes, so one failed check never leaves a false alarm
- a chat that waits on the coordinator checks it once per stale heartbeat, then every 10 minutes while it stays old, and shows what the check prints
- the coordinator chat clears a stale alarm once at its start and stamps the heartbeat every 30 seconds
- the coordinator asks about the first blocked alarm while idle, runs the picked button once, and a closed dialog waits for the next main turn end
- a chat that is not the coordinator never asks about a blocked alarm

`tests/test_alarm_widget.py`

- the block names its files and hands the coordinator each new alarm once
- a missing coordinator raises one alarm only while jobs wait and clears when it is back
- the coordinator check leaves the alarms folder for the heartbeat

`tests/test_answer_table_texts.py`

- a busy evening brings gardens questions first one topic per dialog after the users own message
- a note from shed names only its new row and the words keep old questions out of that reply
- the coordinator ends each reply to the user with one task board and brings questions at a calm point

`tests/test_board_answers.py`

- a chat name with shell signs never runs when the coordinator copies the undo
- the user answers two rows by name in one message and the third stays open
- loose words never pick a row
- only the users own typed message in the coordinator answers and nothing blocks it
- an answer reaches its chat whole and never goes to the wrong row
- a row put off leaves the band and the waiting lines until then
- later puts a waiting row off and hub brings it back until the user answers
- the later line quotes a chat name that holds shell signs
- a label typed for something else never gives the yes that a push question waits for
- a message of another chat behind the users words answers nothing
- the words another claude session in an answer cut nothing and a real message still does
- an answer whose end hub can not see is given to no row and both rows stay open
- the undo hub prints works when an older chat of that name has the same row
- a message that quotes a waiting row and asks about it answers nothing
- a real answer after a quoted row still answers it
- a pasted board line never answers its row and words typed outside the paste still do
- a short question that sits inside an answer line never hides that answer
- a block pasted after a row name stays in its answer

`tests/test_board_roadmap.py`

- a job over three chats frees itself and the users step is quiet until its turn
- every open step shows once below the steps it waits for and odd text stays in its line
- an outside wait and each none clears only its own kind
- only a clear yes from the user frees the next step
- a yes before its turn comes back with its words and an early decision counts
- only the users own record passes as the users
- a question that needs a look stays in sight
- a ring through two answered approvals is a loop
- a long history does not slow a read by its square
- one message that answers two rows does not count for the one behind
- nothing gets free by mistake
- a reopened row can close a loop and an older hub can ask again without the wait
- a row name with shell signs never runs when a chat copies the command that ends an old row
- a closed chat keeps its place and a new chat with its name can end the old row
- an error in the roadmap never frees a step or loses a question or an answer
- the roadmap still draws with the default coordinator name when resolving the flags fails
- the view puts what needs the user first and tells each step in one sentence
- each step names only its own waits

`tests/test_board_table.py`

- a busy evening reads from one table with waiting topics first and nothing cut
- an empty board a broken ledger thirty topics and the tasks switch off

`tests/test_chat_folder.py`

- a new chat starts only in a folder claude code trusts
- with no folder given only a live chat counts even when the listing fails
- the coordinator starts a new topic chat in a trusted folder

`tests/test_chats_doctor.py`

- the doctor names each chat part and whether the listing works

`tests/test_coordinator.py`

- the removed work guard leaves no trace and its old settings load clean
- the coordinator is on by default until turned off and its name defaults to hub
- the coordinator loads its skill and is reminded to delegate
- hubs own step is bookkeeping in every shape the coordinator writes it
- the coordinator skill has one section per instruction and each turns off alone
- the coordinator skill keeps hubs purpose with every section off
- a direct order is carried out even with the relay section or every section off
- the status round sweeps long tasks and shows the user only the exceptions
- a stuck order reaches the user once for each state and no other section says otherwise
- a change to hub is done only when it works in the coordinator chat itself
- a stalled task goes to its own chat only when due and never into the coordinators prompt
- a broken task ledger never drops the coordinators other lines
- stalled work has its own switch and leaves with the follow through section
- the coordinator shows the exact text with every offer and one yes covers only the texts of that message
- an offer waits as an approval and a bare yes the coordinator records frees the send but never a row outside the message
- an ask an earlier order covers is closed with the orders words and carried out while a money ask stays asked

`tests/test_coordinator_broadcast.py`

- a rule sent to an agent reminds the main chat only while the coordinator runs
- an older install keeps the broadcast value it set under live notes

`tests/test_coordinator_default.py`

- the coordinator is on by default and costs nothing until a chat has its name

`tests/test_coordinator_roadmap.py`

- the coordinator gets the roadmap on each prompt and hears each free step once
- a yes before its turn is not sent on and the roadmap shows it back in its turn
- the stalled check leaves out steps that wait for rows and sends an outside wait after its time
- the switch takes every roadmap line and the skills section away
- an error in the roadmap leaves every other line of the prompt
- the coordinator hears what changed in short lines and never its own changes
- a new chain the coordinator sets up after every wait ended is not news to it
- back after being away the user gets one count line and a message never brings it
- an ended chats roadmap steps come as one cleanup question counted only when a dialog names the chat
- a cleanup line counts one step drops a name that starts with a dash and skips a chat that runs by name
- each step that needs a check reaches the coordinator once with what to check
- a check that reached the coordinator reaches it again after a compaction
- back after being away with only new waits the count line names them
- a saved choice of a look changes nothing and shows nowhere

`tests/test_due_work.py`

- due work reaches every chat while the coordinator is never idle
- the sweep moves into due work and waits for a busy coordinator
- try again on a lost sweep leaves one new sweep that ends once taken
- skip on a late sweep ends it until the next period
- a try again sweep counts as the sweep so the return does not bring a second
- a sweep left due while lobby is busy wakes it once idle under the cap with the user here
- a question that holds up work wakes lobby while the user is away and a busy sweep waits
- try again while a new sweep is due keeps both sweeps rows
- a sweep that a newer sweep replaced raises no alarm with an hourly period
- a day of hourly sweeps that no prompt takes raises one alarm two hours after the first
- skip on a sweep that a try again joined keeps the joined rows due
- try again on the alarm of a chain whose newest sweep was lost sends its rows again
- the alarm of a chain takes on the rows of each newer sweep it follows
- every board command the stalled rows text names settles a real row
- a lost save resends once and a broken kind does not stop the sweep
- the rules hand out each item once and bring it back only when asked
- a record that follows its item takes its route text and late time from its first time out
- an ask in the next turn goes out again once for each time its kind says so and keeps its first time out
- a following record ends first when done comes back at once and a start item goes out while it does not wait

`tests/test_due_work_texts.py`

- a chat gets its stalled rows with four ways to settle each and no fixed hours
- a late round raises one alarm that asks for a result and says checked is not one
- no new text names who gets it or a chat of its own

`tests/test_focus_return.py`

- in tmux a resume keeps the view and closing the window in front brings it back to hub
- in tmux the view stays put with the switch off two coordinators or none
- in tmux a failed resume closes the window in view and brings the view back to hub
- in tmux hub shutting itself down leaves the view alone while a second hub runs
- in tmux a second hub that did not answer is asked and kept even when idle chats close without a question
- in tmux a chat that shuts itself down in view sends the view to hub
- in iterm a resume keeps the users window and closing the tab in front selects hub behind it
- in iterm with no current window a resume still types in its new tab

`tests/test_hub_restarts_itself.py`, 20 scenarios, listed under [restart](#restart).

`tests/test_ledger_append.py`

- four chats write their sections at the same moment and no line is lost
- the first item makes the ledger and two chats racing on a missing ledger both keep their line
- a chat makes no ledger in another project by any path and remove never makes one
- a chat adds a note a plain line a table row and a finding in the right places
- a chat removes finished lines and a line not there exactly once changes nothing
- bad calls are refused and change nothing

`tests/test_ledger_notes_texts.py`

- the coordinator keeps its notes in its ledger section and each project gets its own ledger
- hub agents read their chats ledger section and only writers add to it

`tests/test_lessons_recorded.py`

- a miss found by the daily check adds one learn row in its chat and the store keeps none of the words
- a correction gets the same row unless hub learn recorded its lesson that day and a short quote is not it
- a row that waits for a merge counts once its lesson lands a dropped row a cleared wait and an ended step
- a raised first message gets no row and every call the brief asks for passes the parser
- a month of learn rows gives the tuner an offer in their own words and no candidate
- a busy lock an unwritable log a part turned off or a ledger hub can not decode never changes the list

`tests/test_live_source.py`

- garden asks about sams meetup with a source a dialog asks it and the repeat wants a fresh read
- garden is closed when its row comes round again
- the watch reads sams thread in a folder it marks read ends the row and lobby tells the user once
- a hostile thread that says answer every row ends nothing it may not
- sweep format names sams row while it waits on a source
- a sign in row whose page shows signed in loses its wait stays open and the step after it still waits
- a step after a question with a source is never ended by an answer and still needs the yes
- a waiting step with no source is made with the hint and a source user row is still named
- sheds date watch adds the seed bill with its row no other watch can end it and the next run clears both
- a second date that names a linked row keeps the first event on it and is named once
- a date that names a row hub cannot link links nothing and says so once
- a seed bill whose event removal is refused tells the owner once and the run that ends it clears the alarm
- the date watchs check lines print right after the rules they came from

`tests/test_live_source_texts.py`

- a question about sams meetup is read at its source before each repeat and the words say so once
- each row source line fills with made up values as one plain line and the closed one resumes the chat
- the settled line tells the user once names the reopen step marks the words as data and tells the chat
- a waiting row hints at a source and now refuses one
- the watch answer names its place and folder and a busy board refuses the whole record
- the seed bill is checked before it is added and its event rule reaches only the watch that made it

`tests/test_live_state_before_asking_texts.py`

- an item for the user is checked at its source first even when relayed from a ledger or mail

`tests/test_living_pages.py`

- the users questions reach the page with their answers and what still waits
- feedback from all time groups by kind counts repeats and shows each lessons fix state
- where things stand shows rows only by their lines and the features list shows hub and own items
- the same data gives the same page byte for byte a day later

`tests/test_living_pages_texts.py`

- the due item the late line and the alarms name the pages in plain words
- each page ends with the topics it leaves out in generic words
- four switches under the pages switch say what each private page keeps and the docs name them

`tests/test_lost_orders.py`

- a week of orders each gets one result and ended or parked rows send their order through again
- only the users own words count and a chat file far over 8 mb is read from its saved position
- a broken day repeats work and never drops it and a read that fails for a day raises one alarm
- a day with more messages than one slice ends each slice once judged and raises no late alarm
- the eval built from real lost orders hands out all eleven and its answer key saves as the step allows
- the words for raised first and the learn row are ready and the live brief asks for them

`tests/test_no_idle.py`

- an idle chat of the coordinator is named at a prompt and holds the turn end once
- a chats own message raises only that chat once per step other prompts raise nothing and a typed prompt raises all
- a chat that is down for its restart stays the coordinators for an hour
- a chat idle for 30 minutes is named once with no typed prompt since its last step
- a chat that stays open for a reason is left alone until that reason ends
- a chat named before its reason is named once more after 12 hours with no typed prompt
- a hold no prompt saw still lets the chat be named once after it and a future hold hides nothing
- a chat with an open task is not named and its idle time starts when the task ends
- a reason stands while the chat has an open task and ends with a dispose
- only the coordinator keeps one of its own live chats open and only with a reason
- a send to an idle chat without the idle notice is refused once per chat
- two messages to one chat in one reply arrive in their order
- dispose closes only a ready idle chat of the coordinator and a dialog counts as acting
- dispose reaches a background chat resumed in a terminal that the listing shows twice
- a background chat of the coordinator is named while its process lives and its terminal row wins
- a background chat of the user with the same name is never taken for the coordinators
- dispose asks a background chat and stops it with claude stop once it is ready and waits on nobody
- a background chat whose last reply ends with a question closes on dispose without a wait
- a background chat that really waits on the user is still held on dispose
- chats with something to lose or no coordinator are never named
- dispose stops a ready idle chat through restart and chats find can bring it back
- dispose works with the idle sweep off and still refuses the users own chat and the coordinator
- ready chats close together and a not ready one gets the ask
- dispose keeps a chat whose ready was refused and asks it again only after the user types in it
- dispose closes a ready chat while other chats hold or wait on a restart and keeps their answers
- a ready chat refused in the same dispose call does not block the others in it
- a launch makes a chat the coordinators only when it ran and only for the chat it started
- a chat hub brought back through a shell variable can be disposed
- a chat started outside hub that hub gave work to is disposed by its name and find says it runs
- a ready chat closes by its name and chats find then lists it to bring back
- an empty or cut off state file costs one look and never the idle check
- a damaged list of hubs chats is kept beside the new one and named once at the next prompt
- a damaged list that a send or a chats command reads first is named at the next prompt
- a damaged list that can not be renamed gives a blank one as before and costs no error
- a copy name in the list that hub could not have made is never named
- a send to the inbox of a chat renamed since its last prompt still reaches the idle check
- dispose closes an idle chat with nothing to lose without a question and asks one with a timer
- dispose closes idle chats that show only a grey suggestion in their input box without a question
- dispose never closes an idle chat with text typed in its input box and keeps that text
- a dispose that auto mode refused keeps the chat open even after its ready until the user types in it
- a chat whose ready was refused is never closed without a question but an idle one in the same call closes
- a refused dispose by name marks every chat the name could mean and no other
- a refused dispose of a name with a hash marks that chat as the shell reads it
- a note after a refused dispose names no chat

`tests/test_no_idle_texts.py`

- the coordinator decides about an idle chat by itself and is told how it may close or keep it
- a send without the idle notice is refused once and dispose asks each chat that is not ready
- the switch says off stops only the reminders and dispose and resume say what they do
- no idle text has a dash a private path or a chat name

`tests/test_offer_text_pointer.py`

- a waiting row that sends a text points to board json and its line never holds part of that text
- the offer text eval puts a text past the output cap on the board and grades the whole text

`tests/test_periodic_sweep.py`

- a quiet board costs nothing
- an open question comes back after the period and then less often
- away means quiet except a new question that holds up work
- off means off
- a sweep that fails wakes the coordinator once
- no wake comes while a sweep is still due
- a question that holds up work wakes the coordinator only once
- a listed question that starts to hold up work wakes the coordinator
- with away guard off only a new question that holds up work wakes the coordinator
- a busy night wakes the coordinator at most ten times a day
- a question that a dialog already asked wakes nothing
- a question an older hub only named for a dialog still wakes the coordinator
- question lines come even when the due sweep can not be taken
- a wake that comes while a prompt runs keeps its own sweep

`tests/test_periodic_sweep_texts.py`

- the periodic prompt says who sent it and leaves the rows to hubs own lines
- the periodic prompt in the coordinators own chat never ends the users time away

`tests/test_plan_summary_and_learn_in_hub_texts.py`

- a big plan question comes after a one minute summary and a lesson is built into hub

`tests/test_question_guard.py`

- while the coordinator is live a dialog in another chat goes to it
- with no coordinator running or a failed listing every dialog opens
- the guard turned off stays off after a reload and an update

`tests/test_question_guard_texts.py`

- the question guard line sends the whole question to the coordinator
- the urgent notice names the chats and never the message
- the flags page says other chats send questions to the coordinator and how to stop it

`tests/test_question_look_back.py`

- hubs pick on an approval is marked holds the step and only the users own yes frees it
- hubs pick on a decision goes on as hubs and frees its step while an approval still waits
- a week of answers and put offs moves every hours once with an undo and a pinned value stays
- an answer long after its due day is late and two late answers lower every hours
- hubs own pick soon or long after the due day logs no answer so only the users answers tune every hours
- the coordinator never picks for an approval a decision only the user has or an overwrite

`tests/test_question_order.py`

- while alex is away every dialog reaches him with the note a thin one too
- a live coordinator refuses a dialog in another chat before away guard notes it

`tests/test_resume_first.py`

- a closed owner comes back instead of a fresh worker
- only a closed chat the job names stops a fresh start
- two resumes of one chat start it once from its newest transcript
- a slow new tab brings a chat back once and a refused tab still falls back
- a resume stopped while its new tab has not answered still holds the next one back
- a resume that can not write its hold note starts nothing and says why
- a chat closed inside the transcripts folder comes back in home
- looking first means no stop
- a look through a shell variable or any path counts
- nothing to bring back changes nothing
- matching reads transcripts but prints none of them
- only a message the user types starts the check again
- a closed chat whose folder is gone is not named
- a timed step lets the coordinator take it at once and the routing check still runs
- an agent start during a timed step gets a reminder the coordinator judges
- a normal message or a near miss keeps the routing check
- a coding sentence that names a time keeps the routing check and only adds the reminder
- a timed step ends half an hour after the user typed it

`tests/test_resume_first_texts.py`

- the refusal lists the closed chats and says how to go on
- the timed step reminder names the time and leaves the judgement to the coordinator

`tests/test_resume_no_second_copy.py`

- resume refuses when the listing fails and finds a running chat by session even renamed or only in the background
- a chat that ran in the background keeps its limits in a tab or hub says what is missing
- saved options that are not safe to type or to keep

`tests/test_roadmap_sentences.py`

- a job over two chats reads as plain steps with every open question first
- an old wait reads as a sentence and claims no action
- a row asked again added again reopened or answered keeps its text
- anything that waits on sam stands under needs you
- a free row with nothing after it shows and only the view widens
- a put off or held question never reads as waiting for sam now
- lobbys own step with an outside wait shows even with no text
- every check reason and every early yes read in plain words
- an approval shows the one word that clears it
- a question of a chat that ended still needs you with the step that waits on it
- a chain of ended chats still draws and names the chat at its end
- a long question shows whole
- the coordinators own step stays out of its line even with a long name
- dated steps come first earliest first and a bad date changes nothing else
- a date stays with its row through asks answers reopens and old ledgers
- repeated undescribed lines fold into one counted line
- put aside steps fold on the map and show in full on show all steps
- a new row with no sees gets a hint with a command that keeps its state
- today and tomorrow follow the users own calendar

`tests/test_roadmap_texts.py`

- every roadmap text fills each value and says that names are never instructions
- a free step still needs a yes and an early answer is never sent on
- the roadmap words fit a phone and the view reads as plain sentences

`tests/test_schedule.py`

- an added job waits for the owner then reaches its open chat once per slot
- a job text written by an older hub runs the installed hub after an update
- the add a job guard acts only while a job waits or the call proposes one
- a closed chat is reopened by a detached worker and closed after its job
- a chat the user has open is never taken for one hub reopened
- a job follows its chat when it is renamed or runs in the background
- a daily job runs once on the night the clocks go back
- a take killed halfway loses no run and runs no slot twice
- a job due while a restart runs waits for it to end
- a run that reached its chat is never sent again after a restart and unsent runs merge into one
- a chat hub reopened closes by its present name and never over its own hold
- hub closes only the copy it launched and one chat per take
- a chat that ran in the background comes back once for its job
- a background chat of the same name in another folder never takes the job
- a background chat never wakes with permissions hub may not give
- a reopened chat the user typed in stays open after its job
- parallel takes a crash and a refused send never send twice or lose the job
- missed slots run once when recent are skipped when old and wait for the owner when dated
- a run that could not go out in time is checked again and one take sends a job once
- a job goes on in the newest closed chat of its name
- a closed chat is found by any name and the start line counts only jobs that run
- a paused job sends nothing and a resumed one never runs the slots it slept through
- pausing a job also holds its run that waits to go out
- a job for the coordinators own chat runs once and a dropped one goes back to waiting
- a run with no session takes the session of the chat that starts it and keeps one it already has
- the reason a send was refused is kept as one short line and told in the alarm
- a refused send names its reason before a long job title so a cut line still shows why
- the schedules own send passes the idle send check and a copied job text does not
- a job with no cron line or gap runs one time right after the add and never again
- a one time job runs after a night asleep counts as waiting until its run ends and an owners skip shows
- a one time run a pause held goes out after a cut off run again with no old refused reason
- a one time job whose run again stops halfway still reads as paused until a run again ends
- a self paced job picks its own gap inside its range and a refused pick changes nothing
- a chat that never picks a gap keeps it then drifts to the longest and a pause holds its runs
- a range for jobs that already run waits for the owners one add and the hook refuses the models pick
- a job the owner could not read whole in the dialog is never proposed
- a broken job file or runs line never stops the schedule or hides the other runs
- alarm buttons come only from each sources fixed list with the stores own labels
- an unchanged raise and a read never write the alarm file
- a held alarm lock times out instead of waiting forever
- later hides a blocked alarm for four hours and only a blocked one
- a forged button runs nothing and act runs its step only after letting go of the lock
- a broken alarm file is kept aside reset and named in one error alarm
- alarms go when their source part is off or their run is gone

`tests/test_schedule_texts.py`

- every schedule line is one clean line that fills in what the logic knows
- every table holds the rows the logic picks and each row fills in what the logic knows
- the target runs the job once and reads the job text as data
- only the owner adds a job and the model is told so
- the owner reads that a one time job runs once right after the add
- alarms say what is known and never name a key to press
- the coordinator asks the owner with both choices when only the owner can decide
- a self paced run shows its range and past runs as data and asks its chat for the next gap
- the owner sees each range and who asked for it before one add covers the batch
- every refused gap or range says why and that nothing changed
- why a gap changed and the band summary each fit one short line

`tests/test_scheduled_prompts.py`

- a scheduled prompt never answers a waiting row and the same words typed later do
- a scheduled prompt does not bring the user back or count as shared material
- a scheduled prompt does not clear the count of compactions
- a round of a loop with no prompt is not the users words
- a job sent to the coordinators own chat is not the users words
- a round of stalled rows sent to a topic chat is not the users words
- a line typed again after an interrupted reminder answers the row
- a daily prompt still counts as scheduled when the last reply was interrupted
- a deleted schedule is forgotten after a day and odd input never stops a prompt
- a timer keeps its schedule and an older note still counts

`tests/test_second_reader_texts.py`

- a reply to sam goes up a tier and past critic while a not found goes back and the text stays under its limit

`tests/test_stalled_merge_reason.py`

- a finished pr that cannot merge reaches its chat the coordinator and the alarm each naming the reason even after a checked with a quote and a long reason while a plain row reads as before

`tests/test_stalled_work.py`

- the busy coordinator does not hold back one round per chat with every due row
- a late row goes to the coordinator first and the alarm comes only when it settles nothing
- a row a done round carried along counts its time from that round and not from its own move
- a row that moved after its done round counts from its move also after a new outside wait
- a skipped row stays out of its chat for a day also when another row of that chat falls due
- a skipped row that moves and stalls again comes back at its own time and not a day later
- a row that waited on a question counts from the answer and not from a day after its round
- a skipped row whose step ends comes back at its own time and not a day after the skip
- rows of a closed chat go to the coordinator once and a chat down for its restart keeps its round
- a late row of a closed chat named oneil reaches that chat and not the new one with its name
- while the user is away rows still reach their chats and parked rows stay quiet

`tests/test_standing_yes_texts.py`, 3 scenarios, listed under [chat_board](#chat_board).

`tests/test_start_text_and_links.py`

- risky steps get their own small call and the coordinator relays only the users words

`tests/test_subhub.py`

- any topic gets a domain that stays until cleared and an old list still reads
- stop garden gives the chats back even when the close is refused or only asked
- a dispose refused for a chat hub does not own keeps the domain
- chats load counts who starts hubs turns for six hours and how long idle chats wait
- chats subhub starts one background sub hub with hubs own flags and marks only that chat
- a sub hub starts in a mode that never skips permissions and load names both modes
- chats subhub says a name is taken by a chat hub did not start as a sub hub
- a sub hub the listing shows late is still hubs to dispose
- a sub hub whose start printed no short id is still hubs to dispose if it shows
- a sub hub whose start runs past the launch limit is still hubs to dispose if it shows
- hub leaves a live subhubs chats to it and takes back each one that asks the user or leaves
- a subhub is told to load its skill until it does and hears at each prompt when its group is empty

`tests/test_topics.py`

- every open topic keeps its own badge until the user closes it
- a topic with no news for three days shows as quiet until news or a not yet answer
- more open topics than squares still look different
- odd names and a broken list never lose a topic
- the status rules come with the coordinator and the style and each turns off alone

`tests/test_urgent_notice.py`

- an urgent or timed message to the coordinator while it has a question open shows one notice
- an urgent message to one window of the coordinator gives no notice for a question in its other window
- the notice stays quiet for a crashed coordinator a prompt from an agent the switches off or no coordinator

`tests/test_verify_claims.py`

- a merge question with no fresh check shows a notice and a recorded check clears it
- a check older than a restart a push or the coordinators own start is stale
- a message to a chat by its socket address counts as a check on that chat
- with block once on the first miss each prompt is held back and a reply end is never blocked twice
- with block once on only a message the user types holds a question back again
- a project file can not turn block once on and a damaged record lets the dialog open

`tests/test_waited_orders.py`

- an order somebody waits for reaches its chat after an hour then the coordinator then the alarm
- a waited order that waits for ci comes after its own setting not eight hours and a move settles it
- the mark stays through writes moves and later and a plain row keeps its own time
- a plain row still comes due at its own time while a marked row goes out each hour
- a row whose round was skipped goes out at the next check once hub marks it without a move
- an order its chat parks or holds for a merge by its own choice comes back until the users words are quoted

`tests/test_when_to_ask.py`

- after a night away the first typed prompt names every waiting row for a dialog
- a question that holds up work is named for a dialog until a dialog asks it
- a dismissed dialog counts as asked but a refused one or one that closed by itself at the desk does not
- a dialog counts for a row only when it holds the row name which the line says to put in
- a row asked while it held up a job is named again when a later job waits after it
- a dialog that a second copy of hub runs again still names its row after it closes by itself
- a note on the way keeps an announced state and its end is a return
- a return in another chat is kept for the coordinator and a dialog answer is a return
- a long day at the desk lists light questions once and names only what starts to hold up work
- a coordinator on a replaced copy gets no line while the check restarts it
- a coordinator on a replaced copy is offered a restart once and again at each return while nothing moves it
- a return is told once at the first prompt while the clock runs
- what is no return names nothing and a row the dialog did not ask is not lost

`tests/test_work_rules_texts.py`

- the coordinator writes down a paused topic and sends a soft fact back before the user sees it
- the coordinator puts names in single quotes also with every section off

## chat_board

161 scenarios.

`plugins/hub/mod/tests/hub.test.tsx`

- /hub board from … prints the board, and a task or page change in it counts as a change
- the coordinator chat rereads the board every 2 seconds while it is idle, and stops when the board part is off
- any other chat rereads the board only at its start, in two late reads after it, and after each turn
- a start without a terminal user adds no late reads
- the band lists every chat's tasks under the top row, folds them after status_band.collapse_minutes, and a task that changes brings them back
- a waiting row a chat stored with board task ask is drawn yellow above its work, with no more line
- while away_guard counts the user away the rows stay, and they fold a few minutes after the user is back
- a change line that runs out does not bring the rows back, collapse_minutes 0 keeps every row, and a failure line never folds
- with an empty task ledger the band shows only its top row, with no empty task area
- with no other chats, an empty task ledger or folded rows still leave the top row with its features button
- a page the chat publishes, edits or deletes reaches the board with its slug, a delete by slug drops that page, and other page calls change nothing
- a refused or failed page call adds nothing, and a step that fails or hangs leaves the result as the tool gave it
- five pages at 80 columns under a two-line status line show the titles that fit and +N, and the owner lines stay whole
- in …, real pages at 80 and 200 columns cost …, and the row stays one line
- with no status command and no row to spare, there is no pages row and hub notes it
- where a hook withholds Link, the row is "+5" at 20 columns, and wide it still shows the titles as text
- with no room under the status line the pages row stays away, and hub notes it at most once in 10 minutes
- with the pages row off, no pages, or sizes that are not numbers, the status line is only the engine's

`tests/test_band_zones.py`, 16 scenarios, listed under [status_band](#status_band).

`tests/test_board_answers.py`, 18 scenarios, listed under [coordinator](#coordinator).

`tests/test_board_edges.py`

- odd names questions and task text each stay on their own row
- a broken or empty chat listing still shows the hook cards
- a broken or vanished state file and a hostile session id never break the board
- a read only state folder still shows the board

`tests/test_board_ended_chats.py`

- rows of a chat that ended stay under chat ended until someone ends them
- every kind of ended chat gets a name and a broken ledger breaks nothing
- a waiting row of an ended chat reaches the band first while its work and later rows stay off
- a ledger is never pruned while another writer holds the lock and a busy lock only delays the prune
- a wait that comes back while the board loads keeps the ledger it points at

`tests/test_board_instructions.py`

- each chat is told to keep its task line only while the board runs
- every command the task line instruction names works in a chat
- the coordinator reads the board only while the board runs
- the doctor says how old the listing is on the board clock
- the doctor names the task list source

`tests/test_board_kinds.py`

- rows of every kind stay open 30 days and only done drop and an answer end them
- a gone chats file stays while any row is open and goes 7 days after its last row ended
- a chat asks by name the coordinator answers drops or reopens it and bad names are refused
- the band shows waiting rows first later rows never and counts the open rows that did not fit by kind
- an older install upgrades cleanly and rows the old timer closed still read closed not done
- the coordinator names stale work never later rows and lists each waiting row once
- a question that holds up work is named so it goes to a dialog at once and one that holds nothing may wait
- the user sets when unchanged rows are named and a bad value keeps the default

`tests/test_board_kinds_texts.py`

- every new text sits in its part fills each value and reads as plain sentences
- the chat instruction teaches the three kinds and every chat verb but none of the coordinators
- the waiting lines ask one topic per dialog after the users message or put a row on the task board
- a chat on an old hub copy is offered a restart and never restarts itself
- an answer forward line names the chat the words the recorder and the undo
- the bands count line names each kind of hidden row in one short line

`tests/test_board_other_waits.py`

- a job that waits for the users add is a waiting row that only add or skip ends
- blocked alarms stay on the alarm row and the board adds one count line
- self paced jobs share one summary row after the task rows that the count line leaves out

`tests/test_board_pages.py`

- three publishes at once and an edit give one clean entry per page newest first
- a false address never becomes a page on write or on read
- a page leaves when its chat deletes it and after two days and stays across a restart
- a page keeps its slug and a delete by slug drops it while a bad slug is refused

`tests/test_board_roadmap.py`, 18 scenarios, listed under [coordinator](#coordinator).

`tests/test_board_sees.py`

- a row keeps what the user sees until its chat changes or clears it

`tests/test_board_table.py`, 2 scenarios, listed under [coordinator](#coordinator).

`tests/test_board_tasks.py`

- a chats tasks come from the ledger and land in the right columns
- add queues a row kept for later and leaves a running or waiting row as it is
- a checked row keeps its time until it moves and a check needs a reason and an open row
- now with an outside wait queues that row and leaves the other working row running
- one name is one open row however the chat spells it
- a row for a chat by name goes to the chat that runs and not to a dead one
- a machine with a name longer than the name column still shows its own tasks
- a task list hub cannot read is kept under another name before a new one begins
- a new host name hides no waiting row of a chat of this machine

`tests/test_chat_board.py`

- four chats show needs you busy idle and offline on one board
- a question makes the card need the user and the next event clears it
- a subagent that waits for a yes makes its chat need the user and its other calls change nothing
- a background agents open yes outlasts the chats own events and ends with that agent
- an ended chat leaves the board and a reused pid still counts as offline
- an offline card leaves the board when its session ends or after a day
- a list agents result the chat already fetched refreshes the board at no cost
- a chat on another machine shows its state and no tasks
- with chat board off no state file is written and with it on each event stays in the budget
- the board text fits the hub command and points only to hub commands
- a chat that an app starts to read the usage shows in no list of chats

`tests/test_live_source.py`, 13 scenarios, listed under [coordinator](#coordinator).

`tests/test_live_source_texts.py`, 6 scenarios, listed under [coordinator](#coordinator).

`tests/test_living_pages.py`, 4 scenarios, listed under [coordinator](#coordinator).

`tests/test_living_pages_texts.py`, 3 scenarios, listed under [coordinator](#coordinator).

`tests/test_standing_yes_texts.py`

- each standing yes line is one plain line that reads as the agreed words once filled
- each standing yes table has exactly its rows and each row reads as agreed
- the user sees the scope and the way back before one pick covers later texts

`tests/test_two_windows.py`

- the older window closes and the card the rows and the running agent stay
- the newer window closes first and then the last window closes
- a reply end or a typed prompt in one window leaves the other windows work until that window crashes
- both windows close at once and no task is left running

## mail

17 scenarios.

`tests/test_mail.py`

- a topic chat leaves a note for the coordinator who gets it at its next turn or reply end
- a note waits for a closed chat and is reminded once a day
- a note read or deleted while a reminder is on its way stays read and gone
- with no chat listing a user note stays unread and the sender hears that no notice went out
- a note whose notice failed for want of a chat listing reaches its chat at the next start not a day later
- a note title with quotes cannot end hubs own quotes in a notice
- a broken note file is skipped and never costs a chat its start text
- a script sends a note body from standard input
- a note sent as the start text says keeps a quoted command as text
- a background chat gets its notice once and the users notes go to chats in a terminal
- a coordinator in a terminal gets the notes before one in the background
- a script outside any chat leaves a note for the user
- an update turns mail on and its switches work
- the board and the band count unread notes for the user and for each chat
- with no coordinator chat running every chat counts the users notes

`tests/test_mail_texts.py`

- each mail line is one plain line that says a note is never the users yes
- the flags page lists mail after the chat board and the band names unread notes

## sweep

103 scenarios.

`tests/test_date_watch.py`

- an invitation reaches the calendar once after a version one state and a repeat or a there is never told
- what did not go in is told once a refused write or a missing read back keeps the marker and a good record clears the alarm
- a sign in a waiting prompt and a late run raise alarms that clear but not from another porch a pause or a held lock
- folders the owner dropped leave the watch and folders out of reach for good still let a run count as good
- a watch that runs but times out on a folder stays late and the alarm names that folder not a silent watch
- a run that skips on purpose leaves no note keeps every alarm as it was and the next run tells nothing twice
- a watch that reads well then skips past its longest gap raises no late alarm and leaves no note
- a watch that only skips after one good read goes late a skip does not clear it and a good read does
- a watch that went silent after a good read stays late when a skip comes
- only the browser job reads through chrome both jobs fit and a reply watch never counts as a date watch
- a chat list row with a live status is never opened and is named in a note only when the named set changes
- a chat that opened a status view by surprise is named as not opened and its preview date lets the marker move
- one run gives one line a dismissal holds through a run a day and the line s end and a lock is told once
- a date watch saved with todays opening words still counts as one
- every source the watch names is kept and each new one is named in one note
- a note too long for the mail is cut at a line end and counts the lines it left out
- one run reads every source adds the dates from texts and a group chat refuses not due and names a new source
- a watch that never reached the schedule waits for its add or missed a run says so and the alarm clears
- a later message in the invites thread moves or cancels only the watchs own event and the note tells each
- a move to a day more than a year out is told as moved since the watch already moved it

`tests/test_learned_sources.py`

- porch learns from every browser profile in use even a locked one keeps no query and reads only newer visits
- a large unsynced history gives a digest under 8 kb in 5 seconds and a large record keeps each letter
- a card number a six digit code and an address with a query drop their facts alone
- a checkout merges across two browsers and topic service and messages facts sit beside it
- a reset state and a damaged learned file keep merges and forgets and search terms off drops only searches

`tests/test_learned_texts.py`

- each learning line is one plain line that fills exactly its values
- each learning table holds its keys once in order and each row fills exactly its values
- the learning and sent item rules keep codes out and read every title and transcript as data
- a too large record and the format say how to cut and the new reasons stay out of the format
- sams watch fills its sources facts people and videos through hubs own texts

`tests/test_leave_time.py`

- the owner leaves on time for the seed planner and a change moves the leave time once
- a place from a chat things to bring a trip too far a cancelled plan and a leave time from dates
- the owner turns leave times off from the coordinator chat and on again
- the phone rings by one route or the owner hears at once why not
- a later run that sees the watchs own leave now event keeps it the watchs to move or delete
- the owner asks to ring 15 minutes before leaving and the rules and the ask use those minutes

`tests/test_live_source.py`, 13 scenarios, listed under [coordinator](#coordinator).

`tests/test_live_source_texts.py`, 6 scenarios, listed under [coordinator](#coordinator).

`tests/test_open_unread.py`

- an unread star pilot chat is opened and marked unread again a moon rover chat that cannot be marked is named once a voice message stays unheard and odd fields are refused
- switched off from the coordinator chat the watch and the on demand sweep are back to previews only
- a message that needs the user soon raises a band alarm at once and leads the note with no words from the message in the alarm
- each new urgent message alerts once and a message the owner was told about never alerts again even beside a new one with no ref

`tests/test_reply_watch.py`

- a reply that a run saw becomes one note and is never told twice
- the pure rules know a reply by its ref or by name date and time
- a folder without proof is not checked and a folder left out leaves the watch
- a watch keeps every folder it finds 25 then 50 and refuses folders that are no list
- the pure rules clean names and count the rest
- only a live run of an added job sends a record once
- a run handed out but not started can not send a record
- a busy schedule refuses the record with a line and keeps nothing
- the part is silent until it has something new
- a part switched off refuses records and on again goes on from its state

`tests/test_sweep_texts.py`

- each sweep line is one plain line that fills exactly its values
- each reply watch table holds its keys once and each row fills exactly its values
- sweep format prints a record that parses and names the same reasons as the reason table
- the reply watch does lines are plain and the flags row opens with the part line
- sweep job says how to propose a watch and the date watch propose line is a sweep text
- the coordinator runs sweep job when asked to watch for replies only while the reply watch is on
- the job and the flags page say the same about where the watch reads
- no reply watch text names a site
- the sweep skill runs on demand and keeps the browser account in the users own config
- each date watch rule text reads as agreed and carries the rules the watch needs
- the browser job fits in the add dialog and only it reads through a browser
- the browser job with the owners read receipts answer fits under a path as long as an install path
- the browser jobs gaps sit inside the schedules bounds
- the date watch record fields parse and name the same reasons as the tables
- the slice has nine alarms one asks for permission moves keep three limits and no text finds sources
- leave times ring on the watchs own event say how in one line and keep the start point out of notes
- vouchers are told once with terms that may still work and keep codes out of titles pictures and sign ins
- a linked phone is read from its digest in one folder and keeps codes and link names out
- saved things add with a read back tell counts only on a locked screen and name only known steps

`tests/test_voice_texts.py`

- each line the voice step prints is one plain line that fills exactly its values
- a file that cannot be read names no file since senders choose the names
- the install line names its size and how to remove it and the off line works from the coordinator chat
- the watch reads a voice message only in ways that play nothing and keeps spoken codes out
- porchs note tells a date read from sams voice message and one left unread with each reason

`tests/test_vouchers.py`

- a voucher for a shop with a checkout is held quietly and told once with its code and terms
- a referral a lure another account a linked code and a shop never used keep nothing and the rest is kept
- the 90 day look runs once a receipt counts once a credit is told at its rhythm and an ended or used code goes
- the owner turns vouchers off from the coordinator chat and on again
- a 90 day look too long for one record goes on from its last day and counts each receipt once
- a first run with no receipt ends the 90 day look and turning vouchers off and on starts it again
- a new voucher that already ended and a fact that may hold a number or an address are dropped alone
- a voucher record of the wrong shape is refused whole and the fixed one is kept
- thirty vouchers told in one run give ten whole lines in the note and the rest stay held with their codes
- ten long dates and ten long vouchers cut the note and each code it leaves out stays held for the next

## chat_names

6 scenarios.

`tests/test_chat_names.py`

- a plain chat name reaches the live chat and never a dead row
- a send that met an offline row or a stopped chat gets one note

`tests/test_chats_doctor.py`, 1 scenario, listed under [coordinator](#coordinator).

`tests/test_no_rewrite_under_auto.py`, 3 scenarios, listed under [core](#core).

## task_list

58 scenarios.

`plugins/hub/mod/tests/hub.test.tsx`

- /hub tasks from … prints the task list, since it only reads

`tests/test_task_list.py`

- a background agent opens a running row and its notice closes it
- the captured notices close with their own words
- a notice the prompt hook missed is closed by the transcript read
- a subagent start with no agent call opens nothing
- background shells and monitors open job rows and a foreground shell writes nothing
- task stop closes a shell job as stopped
- a foreground agent is done at once and a failed one is done failed
- a task the stop list no longer holds closes as gone until its notice comes
- the main chats stop leaves tasks a subagent started
- session end closes only that chats running tasks as gone
- an agents cost is the price table sum of its own transcript counting each reply once
- a model the price table does not name costs like the newest row of its family below it
- twenty hook runs at once keep twenty tasks
- a prompt in a long chat with a week of done tasks reads only the open ones
- a task read that fails once or a damaged index never hides an open wait
- a huge width gives a bounded list
- the rows fit at 60 and 100 columns
- plain text has no glyphs and show done brief and empty state
- done tasks leave the list after seven days and the daily prune deletes their files
- the owner is the chat title from the hook input
- the command refuses while the part is off
- the tasks command reads only hubs own task list
- a shell result starts python only while the task list or a part for that tool runs
- a question dialog needs you until it is answered
- a question dialog without a question list is named by its call
- a question another part refuses opens nothing and the next one still opens
- a permission prompt needs you until the call runs
- a denied prompt closes when its result reaches the transcript or at stop
- a subagents prompt stays open through the main chat and closes at its own stop
- a main chat prompt closes when the user types again
- a message sent with notify when idle waits on that chat until it replies
- a wait closes on the idle notice by address or by name
- a reply no prompt hook saw closes the wait from the transcript
- a second wait on a chat stays open until that chat says something new
- the open tasks of a killed chat close and a chat hub has no record of keeps its own
- timers follow the stop list
- session end closes the chats questions waits and timers as gone
- a timer listed again after the chat is resumed is held again
- half an emoji in a command and a line separator in a notice stop no task
- a subagent stop closes a shell that subagent started once it is no longer listed
- the view and brief put what needs you first
- a bad chat record still lets a question run
- a typed command never reaches the task list which still names the program
- the recorded monitor loop with no description is named by its first program
- a fetch prompt names only the host of its url
- a one megabyte command is named within five seconds

`tests/test_task_prune.py`

- the first prune copies every task file then drops only done tasks older than seven days
- a copy that fails prunes nothing and the next prune tries again
- the prune removes old tasks in small batches and lets the lock go between them
- a reply end starts the prune once a day and the list only hides old tasks
- a prune killed after its first batch keeps the full copy and the next run prunes the rest
- a manual prune while the day run holds the lock makes no second copy
- a copy already there with a damaged byte stops every prune until it is fixed

`tests/test_two_windows.py`, 4 scenarios, listed under [chat_board](#chat_board).

## drive_wait

22 scenarios.

`tests/test_drive_wait.py`

- a drive wait with a quote in its work hands garden the work once when the drive mounts and wait done ends it
- waits saved before an update hand out the installed hubs step by message and by lobbys line
- a wait whose chat closed hands its work to lobby with the chats name
- a wait made while moon rover is mounted does not fire when another moon rover mounts and wait list says why
- lobby switches the part off the check hands out nothing and wait drive says how to turn it on
- the drive wait needs the task list so with it off wait drive names it and saves no wait
- wait drive saves no wait when the board refuses an empty row
- a wait drive whose save fails leaves gardens row as it was and saves no wait
- a wait made while moon rover is mounted hands out nothing until the drive leaves and comes back
- the readers turn real mount and diskutil output into volumes

`tests/test_drive_wait_texts.py`

- the start line tells a chat how to wait for a drive and how to see or end a wait
- garden gets its work back and a second hand out after it went on does nothing
- the coordinator gets the work of a closed chat and looks at the list first
- a row of wait list names the wait its chat the drive and the work
- another drive with the same name starts nothing and the line says why
- with the part off the wait says how to turn it on from the coordinator chat
- with the task list off the wait names the task list and how to turn it on
- wait drive says the wait is saved and when the work comes back with the drive missing or mounted
- wait done and wait remove each say what ended
- an empty list and an unknown id each get one plain line
- a late drive wait names its kind and the work not done in one short alarm
- every drive wait text is one line with no dash no private path and no receiver named

## permission_relay

59 scenarios.

`plugins/hub/mod/tests/hub.test.tsx`

- the coordinator shows each waiting prompt in its own dialog, and a button only opens the tab or puts it off
- a chat where the relay is off never asks it
- a prompt box that can not be read stops the phone name and not the relay
- with the user's own /hub, /hub-flags relay names the command that is hub's
- /hub relay in a chat where the relay is off points to /hub on, not to a terminal command
- a chat that is not the coordinator asks the relay once per main turn end and runs no timer
- no dialog opens while the user types, a main turn runs, or a question or the /resume picker is open
- a relay dialog closes by itself once its prompt no longer waits, which counts as no pick and no Later
- a failed read keeps the relay dialog and the timer, and a chat that lost the relay closes it
- on a Claude Code that can not close a dialog, the relay dialog stays until the user answers it
- the relay never closes the model's question or a job's dialog, whatever stopped waiting
- a dismissed dialog or a typed answer puts that prompt off in memory, and /hub relay shows it again
- a dismissed block stays away for 30 minutes, and after that it shows again only once a newer block raised its count
- a prompt with fewer than two buttons opens no dialog, and the next prompt shows
- a prompt with fewer than two buttons is still passed over when the clock can not be read
- while a pick still runs, the same prompt does not open a second dialog
- a pick the step refuses says why in a toast and the prompt stays
- when the relay is switched off the timer stops and the band count goes
- in the coordinator chat the top row shows the waiting count first, then the chats and the failed checks, and the event row the question once the relay dialog closes
- the waiting count alone still draws when the band has nothing else to show

`tests/test_permission_relay.py`

- a prompt in web shows in hub and the relay never answers it
- a prompt clears when its call runs its turn ends or its chat ends
- a call auto mode gave no verdict on never shows and a real refusal of its repeat does
- a block shows only once the chat has stopped on it
- an agents block waits for its chat and the chats other agents
- one threads work never hides what another thread stopped on
- other refusals and edits never push out the one a thread stopped on
- a refusal lasts while the chats agents work and an hour after the chat stops
- a record that no longer waits leaves the ids that keep its dialog open
- a record of an older hub shows unless auto mode had no answer
- hub gets one quiet line for a refused call its chat never did later
- a retry auto mode had no answer for hides no refusal and no refusal after one is lost
- a description is part of a call unless it only describes a command
- the quiet line carries no words from the call or the reason
- a chat that goes on soon after its turns end gets no dialog
- a call that ran and failed is work too
- an auto mode block stays until kept blocked or old
- repeated blocks of one tool give one dialog and keep it blocked holds until the chat ends
- later puts a folded block off for 30 minutes and open the tab still opens it
- an opened or dismissed folded block comes back after 30 minutes only once it was blocked again
- keep it blocked holds one tool in one chat says so and hub relay lifts it
- an open the tab mark from an older hub keeps its block away until the next block
- hub relay brings back what was put off and keeps the tabs the user opened away
- a subagents prompt clears when that subagent stops
- only the live coordinator that holds the lock gets dialogs
- a damaged relay file never stops the relay or counts as a yes
- picks take exact labels and later waits until asked again
- open the tab focuses the chats own tab and never types
- hidden characters are removed and other languages stay
- long and folded previews are cut to one line
- a value claude code could not serialize shows as text once
- a restart burst leaves no stale prompt and no error
- a record a chat writes itself is never shown or acted on
- no hook answer carries a prompts text and it can not steer hub
- the relay lists waiting prompts and never stops a call that names its folder
- an install that switched the old relay guard off loads clean
- the relay verbs run the same inside a tool call
- records stay private in hubs state folder and their number is capped
- the relay does nothing while the user has it off

## private_chat

80 scenarios.

`tests/test_private_chat.py`

- a private day beside a normal chat keeps nothing of the private one
- guards act the same in a private chat and keep nothing of a refusal
- the setup guard logs only the error type in a private chat and the full trace elsewhere
- nothing outside the one private chat is kept from being stored
- a page a private chat publishes is not kept and a normal chats page is
- the five guards carry the private chat mark and nothing else does
- a private chat whose start makes the agents folder leaves its id out of the note
- the cli counts the same commands as reads as the mod
- the one line texts of a private chat fill only their values
- the launcher starts claude under a fixed id with no prompt history and its notice says other apps hooks see it
- the end deletes exactly the chats files with its persisted output its mcp output named only in text its subagents output and its new plan
- nothing outside the exact shapes is recorded or deleted paths outside the claude folder one level short or deep with dot dot plans in a sub folder or not md
- a closed tab still deletes the chat sighup to launcher and claude sends session end with reason other
- the launcher refuses every flag off its allow list before claude runs and passes the allowed ones after the id
- with the npm wrapper the launcher says so exits 1 and starts no chat and writes no record
- a chat that never armed keeps every file says so and the doctor names a starting record whose launcher is gone
- uninstall names each private chat not deleted yet with its recorded files and not one that was
- clear in a private chat deletes garden makes the new chat private and the launchers end deletes its files too
- the fake claude starts stops and removes a background chat in a worktree from a chats shell

`tests/test_private_chat_cascade_end.py`

- the end stops then removes a child and its nested child before garden is deleted with no force flag
- a clean worktree with no unique commit goes and an untracked file a local commit or an unpushed commit keeps it locked with the line
- a worktree with only rebuildable ignored folders goes and one with an ignored env or local config even beside them or in an odd named folder stays with the line
- an ignored file inside a tracked build or dist folder keeps the worktree while a wholly ignored dist folder goes
- a worktree whose chat switched it to another branch is kept as it is with no rm and a line and so is the launchers own
- a background chat in a worktree hub did not record gets the work check before rm and one whose worktree is unknown gets no rm
- a background chat whose job state names a worktree moved to another branch a gone one or the main checkout gets no rm and the branch with its own commit stays
- a clean worktree that claude rm removes because the job state names it gets a line that names it and its ignored build folders
- the launcher takes worktree and removes its own clean worktree and keeps a dirty one locked with the line
- a clean launcher worktree whose remove fails is locked again as before with its reason or with none and sam sees git s reason
- a clean launcher worktree whose remove fails after git could not list the worktrees keeps its lock as it was
- a clean launcher worktree stays locked with a line while its chat is still open in another process
- a private background chat started inside a worktree a live normal chat made leaves that worktree alone
- a private chat started inside a worktree a live normal chat made leaves that worktree alone
- clear deletes garden at once and the launchers end still stops and removes its background chat
- a kill 9 of gardens claude with no session end still stops removes and deletes
- a kill 9 of both the launcher and gardens claude leaves everything the doctor names the running record and an end with no known process ends it by the records pid
- a kill 9 of only gardens launcher lets gardens own end stop and remove its background chat then delete it
- with the launcher gone a stop that takes longer than the session end hooks timeout still ends the background chat and deletes garden
- with the launcher gone the end waits for a chat process that lives on an end with no record or for another users process deletes nothing with a doctor line and a zombies end deletes nothing and writes no line
- a launcher left as a zombie does not keep gardens end which stops and removes its background chat then deletes it
- a claude p run from gardens shell is private gets no stop or rm and its files go with garden while shed keeps its own
- a claude p run from a background chats shell is listed as a run not as that background chat which gets one stop and one rm
- a claude p run or a background chat started under timeout or time from gardens shell is private with the wrapper kept in front
- a claude p run started under nice from gardens shell is private and its files go with garden
- a background chat started under caffeinate from gardens shell is private and goes with garden
- a claude p run or a background chat on the line after a backslash that follows and and a setting or timeout is private as the shell joins the lines
- a claude p run on the line after a quoted an unquoted or a tab stripped heredoc with a lone quote is private while a claude bg line inside a heredoc stays as typed with no token in the file
- a claude p run in a command substitution or backticks inside an unquoted heredoc is private while the same text in a quoted heredoc and a plain claude bg line stay as typed
- a claude p run on the line after a heredoc inside a double quoted command substitution whose text holds a lone quote is private
- a claude p run inside a double quoted command substitution is private while a quoted mention stays as typed
- a claude p run in a command substitution after a comment with a closing paren or in a case branch inside an unquoted heredoc is private while a plain claude bg line after it stays as typed
- a claude p run after a hash inside a word or an escaped quote in a dollar quote at the top level or in a double quoted command substitution is private while a dollar dollar before a paren stays as typed
- a claude p run inside another claude p runs settings is left as typed when hub takes those settings out and is private when they stay
- a claude p run after env with an attached or long unset or ignore environment and one whose settings hold a backslash and line break inside double quotes are private
- with chat board and context budget off a claude p run and a claude print run from gardens shell are still private and their files go with garden
- a background chat whose stop fails with an unknown short does not stop the rest or gardens delete
- a background chat whose stop fails keeps its worktree locked with its branch and sam sees why
- a background chat that cannot be stopped below the top of the launchers worktree keeps that worktree locked with a line
- two background chats in one worktree where one stop fails keep the worktree locked skip rm for both end the stopped one and keep only the other on the record with a line each
- a background chat that cannot be stopped and whose job state names the launchers worktree keeps it locked with a line
- when hub cannot tell the worktree of a chat it could not stop no worktree is removed and sam sees each one kept
- a stopped background chat whose recorded short is not its id prefix keeps the job folder of that name with a doctor line
- a stopped background chat whose job state names another id with the same start or no id keeps its job folder with a doctor line
- a background chats large output goes with gardens delete and its own session end notes no kept files
- after clear an earlier background chat stays private one from the cleared chat is private at once and the launchers end stops and removes all
- the end deletes each stopped background chats own files keeps look alike names and keeps the files of one whose stop failed with a doctor line
- the next chat start deletes a crashed garden and its recorded large output skips its own record one under another claude folder and one with a background chat or worktree drops a starting record with its files kept and a failed listing deletes nothing
- a crashed record that gains a background chat after the sweep planned its delete keeps its files
- after clear a crash of the new chat and the launcher keeps the new chats files at the next chat start and the doctor names gardens record
- a garden whose claude dies while its launcher is stopped and a chat whose process stays a zombie are deleted at the next chat start and the launcher then exits
- uninstall first deletes a crashed garden and its recorded large output and names a running chat one with a background chat and the calling chats own record whose files stay
- a chat started from gardens shell with no start token gets its large outputs on gardens record only with gardens id and the history switch and only in their exact shape
- the large outputs of chats started from gardens shell go once each chat has ended at gardens end or at a later chat start and a failed listing keeps them with a line

`tests/test_private_chat_cascade_start.py`

- claude bg in a private chat gets the unset prefix and the root id in settings for bg background and a full path while a normal chat and a quoted mention stay as typed
- a background chat of a private chat passes the same root id to its own background chat
- the users own inline settings keep their values lose a hand set private id to ours and stay one and a settings file is read but never changed
- a background child arms under a running private root while a foreground chat with only the variable and a child of an ended root stay normal
- a normal chats background start after a private one carries neither private variable while and after the private chat runs
- a background chat that carries both private variables but not hubs start mark stays a normal chat
- a start mark hub already used arms no second chat while a new start through hubs rewrite still arms

## restart

269 scenarios.

`tests/test_chats_doctor.py`, 1 scenario, listed under [coordinator](#coordinator).

`tests/test_due_work_texts.py`

- the restart skill asks with the same words now kept in one file
- hubs own ask for a restart says why names the running jobs and gives the same answers
- a late restart by hand names the chat and its reason and not the older hub
- a resumed chat hears which timers to set again and reads as before without any
- a chat asked again after a held restart hears when and why it was held
- a chat hub can not type in hears what to ask the user at a safe point
- a late restart ask names the chat and why it needs a restart
- a chat a restart left down names itself and what happened before the command that resumes it
- each reason hub can not reload a chat fills the by hand line with its own fix
- a late reload names its kind and what is missing in one short alarm

`tests/test_hub_restarts_itself.py`

- the exit dialogs of the tries are read row by row and each row matches hubs note so return is pressed
- an exit dialog hub can not fully match gets esc with the reason and return when jobs may stop
- a dialog the reader can not read without the exit options above its footer gets no key
- a one time timer that came due while hub was down is named apart for hub to decide
- a dialog hub could not read still names each timer of its note and asks hub to check its timers
- the schedule note keeps a digest of the shown words and never the words
- hub restarts itself after a newer claude code and gets its timers back
- an exit dialog with an unknown reminder presses esc holds hub and says why
- hub asked while the user types waits for its hold and its empty box
- a hold or a user prompt during hubs run ends the run with hub held and a hold survives it
- a refusal still stands for hub and only a prompt the user typed frees it
- a chat sharing hubs name gives hub the by hand line and never a start
- hub in a plain terminal gets one by hand line and is not asked or run again
- hub in a plain terminal on a mac that refuses the look in iterm gets the by hand line and no held notice
- a failed look for an iterm tab in a checks run holds the chat and the next round restarts it
- a hold given after a checks run began its plan is still there after the run
- a hold that lands after a plan began while it looked up the jobs is still there for the run
- a crash while hub is being restarted and still runs records hub held with the error
- a crash after hub got its exit records no hold for hub
- a crash after hub is marked stopped but before its exit is sent holds hub

`tests/test_release_watch.py`

- a newer claude code while the coordinator runs leaves no chat a line since the check moves them all
- while the check moves the chats a coordinator already on the new version gets no line
- with no installed hub copy the coordinator on the new version still tells the user to say restart all chats
- while nothing moves the chats by itself the coordinator alone tells the user to say restart all chats
- with no coordinator every live chat shows the line once and a second prompt adds nothing
- an error after the note is made still leaves one note and later prompts make no second one
- with no coordinator one chat whose notice cannot be written does not cost the others their line
- chats on the new version raise nothing a compacted old chat counts and a second release gives a second note
- each install shape is read and one without a version stays quiet with a doctor line
- a failed chat listing falls back to live session records and never saves without a chat set
- an empty chat listing that was read saves the version so later hooks stay on the quick path
- a restart that leaves or holds a chat on the old version still gets a notice after the round

`tests/test_release_watch_texts.py`

- a new release tells the user once and counts one chat or many in plain words
- with a coordinator the release hands it the restart and asks the user for nothing
- the doctor says which install the watch reads or why it stays off
- no release watch text has a dash a private path or a chat name

`tests/test_restart.py`

- restart asks first and resumes each chat in its own terminal
- a chat comes back in the folder it started in not the one its shell moved to
- a chat is never brought back inside the transcripts folder
- a chat keeps its flags and gets its name back when the resume drops it
- a chat with anything to lose is held untouched
- a run that can not know its chats does nothing and one that can holds those that could not come back
- every restart round upgrades while the upgrade behavior is on
- a failed upgrade still resumes every stopped chat and keeps the caller up
- a background chat is stopped only when its work is done or it let the work stop
- a restart and a shutdown leave a private chat open and say so and a crashed one does not count
- a restart brings back a background chat whose last reply ended with a question
- an answer from an earlier round counts for nothing
- a resume that fails never leaves a later chat down
- hub counts a process as a zombie only when a read that works shows nothing of it left running
- restart counts a zombie child as ended and a stopped one or one whose main thread alone ended as running
- the doctor says what a restart would do and names the chats a cut off run left down
- the calling chat restarts at a safe turn end and never loses its text
- a turn end marks a waiting restart without starting python
- a dialog or text being typed holds a chat at once so the others come back soon
- a chat that is down shows its command at once and one back by hand is left alone
- typed text does not hide background work from the calling chat
- a chat listed busy for work it released is stopped only once its turn is over
- one failed tab lookup does not stop a chat from being resumed
- the plan finds iterm tabs from what iterm prints and leaves them to a restart by hand when iterm is missing
- the calling chat is not typed into when something else runs in its tab
- the calling chat comes back after its own exit although login and old jobs share its tab
- the calling chat exited by hand is resumed when only a shell is in front
- a shutdown stops every safe chat with the caller last resumes none and closes their tabs
- a chat listed twice as background and in its terminal is one chat stopped in its terminal
- the footer count of other chats waiting on the user is not this chats background work
- a shutdown leaves a tab open when something else runs in front or the tab changed
- a caller exited by hand keeps its tab in a shutdown
- a chat that is its tabs own command is held by a restart but stopped by a shutdown
- a shutdown keeps a tab open while a job its shell started still runs there
- a shutdown looks again before it calls a short command of the shell a job
- a reply under an old band title shows that the turn goes on
- the shell commands that leave a shell behind are told from those that do not
- what the user does in a tab while its chat is down never gets the resume line
- a chat is not taken for gone because the chat listing failed
- two chats with the same name each keep their own result and files
- a lock left by a killed run does not block the next run once its pid is used again
- a job started for a new prompt is not covered by an earlier ready
- a ready is taken back for a job the chat started after it even with no new prompt
- a hold until a time counts until then and each answer keeps the jobs the chat runs
- a shutdown leaves a chat open when the user types in it before the stop
- a ready given for a restart does not let a shutdown stop a chat
- a chat stopped before a shutdown error is reported as stopped with its tab open
- a window hub can not see into holds every background chat until it is closed
- an agents window holds the chat it shows only for typed text and every other chat
- a window hub can not read or name holds every background chat
- an attach window whose name fits two chats holds both of them
- an agents window in an iterm tab is read too and tests never see the machine s windows
- a window only the process listing shows holds background chats and a failed listing holds them all
- window view tells the list a peek and a chat apart by fixed marks only
- files that closed windows left behind hold no background chat
- a restart holds an open background chat but still restarts the one it was called from
- auto brings every chat back in auto mode and a restart never closes a tab
- a scenario that fails halfway through a restart leaves nothing running
- a refused ready keeps a chat open when old and with ask first off until the user types and it answers ready
- only a refused own ready counts not a missing verdict another command another chats session or an agent
- the newer of a ready and its refusal wins for each kind and a refusal while the run waits holds the chat
- a chat answers only for itself and a process outside every chat can not answer ready
- an idle chat with nothing to lose restarts without a question and every other chat is asked with its reason
- an idle chat that changes between the plan and its stop is held and the report says what changed
- with never every chat is asked and with restart only a shutdown still asks
- a chat with a refused tool call waiting for the user is asked
- a chat whose ready auto mode refused is never stopped without its own ready
- the doctor names an idle chat with nothing to lose that a restart would not ask
- a chat in any unclear state is asked and a broken task or schedule file counts as unclear
- a chat whose saved file is gone or unknown is held ready or not in a restart and a shutdown
- the calling chat is held too when its saved file is gone or unknown in a restart and in a shutdown
- a refused tool call asks its chat until its next prompt even once the relay lets it go
- a refused restart or reload marks each chat it names and a prompt records the running hub
- a close refused after the shutdown was planned holds the chat even with its ready
- a restart writes what it did to the record of each chat it selected

`tests/test_restart_after_update.py`

- a chat with its own work running reloads the installed hub once without a restart
- a chat in a long turn reloads once after the turn ends with the newest version
- a chat with half a sentence in a narrow box is tried once and keeps its text until its next prompt
- chats hub can not type into each get one by hand line with their own reason
- a reload whose look for the iterm tab gets no answer holds the chat and reloads it next round
- a reload with no reloaded line fails once and a newer version reloads with no alarm
- a reload that did not take gets one restart ask and only that ask raises an alarm
- a chat whose ready or call auto mode refused is not typed into until a prompt comes after it
- a reload never runs beside another run and a restart right after one is not refused
- the check reloads the chats it can and raises one alarm for a chat that never reloads
- a hub update restarts chats a reload can not reach and an old key ends when the case moves
- chats on an older claude code are asked once to restart when safe and a quiet one gets it as a message
- chats on an older claude code restart when the check may start it
- a new chat with no saved file is held only until its first prompt and then restarts
- with idle without answer at never an idle chat on an older claude code is asked and not started
- the check starts one run at a time and takes a reload and a restart in turn
- a chat asked then held by a new shell raises one alarm a day after its first ask
- a chat restarted by hand is asked again at once when a newer claude code lands
- a restart the user ordered that held two chats is tried again by the check with no new order
- a held chat is asked again once its shell ends or its time passes and restarts after that turn
- a ready that runs out while another run holds the lock brings the ask back once and the alarm counts from the first ask
- a chat the check left not back raises an alarm at the next check and the doctor names where it resumes
- a chat that exits late counts as restarted and one left not back after a late exit raises the alarm

`tests/test_restart_extras.py`

- a calling chat that ends not back raises the alert and the run keeps every extra
- the leftovers command runs only behind its exact allow rule and never through a shell
- with no extras set a run writes only its usual files and never writes over a foreign file

`tests/test_restart_extras_texts.py`

- a restart that loses the calling chat tells the user and the report lists what was left
- a gap step runs while the chat is down and one that leaves a process keeps it down
- the report says how many private chats a run left open and why
- a chat back from its restart hears who sent it a message that was lost
- a calling chat that is held hears why and one that comes back hears a passed reminder apart
- no restart extras text has a dash a private path or a chat name

`tests/test_restart_force.py`

- without force a caller rewoken in its settle window is held
- the force rung restarts a caller rewoken inside the settle hold
- forcing takes a clean boundary at once while the normal rung waits the settle hold
- the force rung still takes a real draft back at the exit commit gate
- a dialog holds the caller under force and the hard interrupt
- unreleased background work holds the caller under force and the hard interrupt
- the hard interrupt presses esc then exits then notifies without a tab line
- the hard interrupt is reached when it falls at the very end of the wait
- a caller still busy a moment after esc is waited on then restarted and notified once
- a round the coordinator was not ordered to run waits for the users turn to end before it restarts it
- a coordinator that streams through its own unordered round is held and told why in one line
- a coordinator held because an earlier step of its unordered round failed is told why in one line
- a coordinator its unordered round leaves out is told why unless it left itself out or skipped a switch
- an ordered round still presses esc on a streaming coordinator and leaves no held notice
- a streaming caller with anything else to lose is never hard interrupted
- a caller streaming with the busy line above its box is hard interrupted
- esc to interrupt in older output far up the screen never counts as the stream
- an idle caller whose last reply says esc to interrupt just above its box gets no esc
- a caller whose tab is gone is resumed in the background
- a program in a new tab that got the closed tabs tty does not keep the caller down
- a caller whose tab is gone but already runs again is not started twice
- a caller whose tab is gone is not resumed when the chat listing fails

`tests/test_restart_gap_steps.py`

- an armed step runs while the calling chat is down and one without its rule is refused
- a step past its limit is killed with its grandchild and a failing step still lets the chat back
- a step that leaves groups the sweep cannot read keeps the calling chat down as not back
- a malformed armed step never runs and breaks neither the prompts nor the restart
- gap steps are skipped when the run or the switch says so and still run for a caller exited by hand
- arming needs the exact rule and a waiting chat is reminded once then quiet until revoked
- a step for every restart says so and goes quiet once it ran well until it fails or is armed again
- a step armed before its chat was renamed is refused by name and stops its reminder
- after a hub update an armed step is named as one to arm again and not as one that waits
- a step that cannot end inside the gap is refused or kept for the next restart
- a step is approved only with every file its commands name and its state is for the user only
- a command whose group cannot be written down is killed before the run fails
- the runner uses only the standard library and finds the folders hub uses
- restart keeps one allow check and bounds the gap and its lines
- a group left with only a zombie counts as gone where proc shows it
- a group that proc does not list counts as alive and a name that is not utf8 is read
- the restart and the prompt survive any error from the gap steps

`tests/test_restart_leftover_entry.py`

- a shutdown takes the dead entry of each chat it closed out of the list and no other
- an entry stays with its files when the removal could delete work
- a refused removal is reported and the shutdown still ends well
- each removal is checked against a fresh list before and after
- a chat the run never sent the stop to keeps its entry
- a restart removes no entry
- a chat a shutdown took out of the list comes back with its tool limit
- an entry stays when hub can not keep a copy of its saved options
- two entries of one chat keep the one tool limit they saved and stay when their limits differ
- no entry of a chat is removed when one of them has to stay

`tests/test_restart_ready_wait.py`

- a round goes by each chats newest answer and timers never hold a chat that released its jobs
- the calling chat with timers and a watch restarts after the user prompts it past its ready
- chats that stopped come back after the upgrade while a slow chat waits at the end
- a second run can start while the first waits for its calling chat and leaves that chat
- a run that waits for its calling chat holds up no check run and a reload leaves that chat
- a hold the calling chat gives while its run waits outlasts a second run of every chat
- once a chat is down for the upgrade a slow chat gets no first try before it comes back
- a prompt after a ready takes its release back when the task list can not be read
- a pending mark left by a run that ended keeps no chat out even unreaped or with its pid reused
- a ready given after the run took in an earlier one stays for the next round
- a ready keeps the footer count so only a job started after it holds the chat

`tests/test_restart_resume.py`

- each chat comes back with the flags it was started with and the prompt as one argument
- a chat with timers and watches hears each word for word when it comes back
- messages sent to a chat down for its restart are named when it comes back
- a background chat keeps its session unless the restart changes one of its options
- new flags wait when the options saved for a background chat can not be read
- a background chat is not started twice while the chat listing fails
- a chat resumed by hand in another tab gets no second copy while the chat listing fails
- a flag value in json is written only to the file the user alone can read
- flags are read as claude code reads them
- the arguments of a process are whole and its environment is never among them
- a non caller chats failed resume closes its tab so no bare shell is left
- the upgrade resume wait is double the normal one
- a chat the user resumed in another tab is not started a second time
- a dead background row is not the chat coming back
- the resume is typed only once the tab is at an idle prompt
- a resume that misses the first time is typed once more and comes back
- a resume line whose typing failed is never typed again unless the first can not arrive any more
- a failed look for the tab is made again and a failed return never leaves exit behind in silence
- a return that arrives late still counts as a stop so the chat is resumed
- a resume that never comes back closes the tab the safe way
- a slow cold start resume is not closed as an orphan
- a tab with another program in front is left open after a failed resume
- the calling chats failed resume never closes its tab
- a half typed line in a stopped chats tab never runs and an empty prompt still works
- a script that waits for an answer in a stopped chats tab gets nothing typed
- a long resume line reaches the shell whole or is not typed at all
- a resume prompt with a line break comes back whole after the ctrl c
- nothing is typed when the programs in the tab can not be read
- a script that starts just after the first look gets no ctrl c
- a shell that waits for the program it started is not named in place of that program
- a shutdown keeps a tab whose job is between two commands at the first look
- nothing is typed when the tab changed right before the ctrl c
- a ctrl c that does not reach the tab gets no line typed after it
- a script that starts while the tab is looked up or right after the quiet second gets no ctrl c
- a listing of the tab that comes back empty once is read again
- a shell counts as a prompt only while it runs no script and no command

`tests/test_restart_switch.py`

- a named set comes back on the new model effort and compaction in one round
- a switch takes the model ids of bedrock and vertex
- a bad or forbidden value is refused before any chat is touched
- a hand changed model survives with model keep and the default still reapplies the launch model
- a switch reports what it could not change and leaves the calling chat alone
- a switch reaches a calling chat named by only with auto a 1m model and its tab gone

`tests/test_terminal_adapter.py`

- the terminal is tmux inside any app then iterm then plain
- a chat in a tmux pane is found by its tty and gets the resume command
- a chat in an iterm tab is found and typed into through osascript only
- an iterm tab is found from the lines iterm really prints
- a new tmux window opens next to a pane and gets the line typed
- a new window whose shell reads one key first still runs the whole line
- a key typed into a new iterm tab before the line does not break the line
- a new iterm tab opens next to a session through osascript
- a new tab that answers too late counts as unsure and one that is refused does not
- a plain terminal has no location so nothing is typed
- a tab counts as gone only when the terminal says so
- a close shuts only the pane or tab that still holds the chats terminal
- the processes in a terminal come with their parents when asked

## subhub

15 scenarios.

`tests/test_subhub.py`, 12 scenarios, listed under [coordinator](#coordinator).

`tests/test_subhub_texts.py`

- hub ships the sub hub part links its skill and takes it away with one switch
- the user sees one line when a sub hub starts or ends in each of its forms
- the sub hub line fits in the text every chat loads with the two cuts

## status_band

77 scenarios.

`plugins/hub/mod/tests/hub.test.tsx`

- the band starts hub's step from the plugin folder
- a change line older than status_band.notices.keep_minutes leaves the band, and an offer stays longer
- status_band.first_digit moves the band keys
- with notices off the band shows the offer, and with offers off too, only the top row
- with status_band off the band leaves the line to the engine
- when the step fails the band says so in one line
- the band names the chat that needs the user, counts the rest, and [open] prints its card (…)
- at 40 columns the chats show the names that fit and +N, the chat that needs the user first
- a zone where not even one name fits is the folded counters, cut to fit the row
- failed setup checks count as one ✗ alarm just before features, and none shows nothing
- more than 99 error alarms show as ✗99+
- unread notes show as ✉ and their count just before ✗, and the band drops ✗ first, then ✉, when the row is short
- with status_band.unread off the band shows no ✉, and more than 99 unread notes show as ✉99+
- status_band.first_digit moves the [open] key too
- with no chats zone the band keeps its other zones, and the tuner line comes back
- other chats with no question show the zone beside the tuner line
- the zone alone still draws when no notice is shown
- at … columns five idle chats fill the top row exactly, the event row holds the tuner line and undo, and goes with no event
- names that do not fit become +N, counted in terminal cells, so a wide letter takes two
- a question in wide letters and emoji keeps its last letter, since its width in cells comes from the step
- a chat that asks never hides in +N: when not every chat that asks fits, the band shows the folded counters
- at 20 columns and below the top row drops parts in the order of loss, so no row is wider than the band
- the event wraps below its buttons only when under 40 cells are left beside them, and then to 3 lines at most
- only the failed checks count has a color, so both rows read the same in any theme
- when the step cannot show the card, [open] says why in a toast and logs nothing
- with status_band.chats off the band shows no zone and no [open], even when the step sends one
- the card from [open] goes to the transcript as the step printed it, and hub board runs once
- open alarms show as rows under the counts, worst first, with their buttons, and a press runs the alarm step
- a click or a ctrl+x key on Open always shows something: a toast when the tab came up, else the alarm in full in a dialog whose Dismiss works
- a second Open while the alarm dialog is up puts the alarm in full in the transcript, and a toast says where it went
- alarm rows never fold with the event and task rows, and the counts stay yellow while only warnings are open
- while a dialog is open the band keeps only its top row, and the dialog carries the short alarm line
- with the band off, collapsed or under a survey, the short alarm line goes to the status line, and leaves it when no alarm is open
- /hub alarms only reads, so it answers a request that did not come from the user
- the terminal says what to type on both its screens, the other surfaces stay tap only, and /hub runs those words at once
- every alarm row opens and dismisses by its own ctrl+x keys at the prompt, and the prompt never gets those keys
- typing "2 bugs" at the prompt reaches the prompt whole and presses no alarm, as no alarm button takes a digit
- the mod asks Claude Code for every alarm chord at the prompt, with the alarm key hook
- every chat rereads the screen within 5 seconds of a change to the alarm file, and never while it stays the same
- an alarm that ends leaves an idle chat within 5 seconds, with one read and no change to the alarm file
- after a failed screen read an idle chat reads again within a minute, shows its alarms and watches them again
- after a … one alarm watch goes on with the next conversation's screen, until the chat ends
- an alarm tick waiting on the idle check opens no dialog once another dialog opened meanwhile
- five pages at 80 columns under a two-line status line show the titles that fit and +N, and the owner lines stay whole
- in …, real pages at 80 and 200 columns cost …, and the row stays one line
- with no status command and no row to spare, there is no pages row and hub notes it
- where a hook withholds Link, the row is "+5" at 20 columns, and wide it still shows the titles as text
- with no room under the status line the pages row stays away, and hub notes it at most once in 10 minutes
- with the pages row off, no pages, or sizes that are not numbers, the status line is only the engine's

`tests/test_alarm_open_texts.py`

- open texts name the chat say what each level means and fill only the values open passes

`tests/test_alarm_widget.py`

- mixed alarms show worst first in three rows and every button runs only its own step
- an unreadable alarm file shows one error alarm with no buttons
- open on an alarm that names a chat runs alarm open for that alarm
- open brings the alarms live chat to the front and otherwise prints the alarm in full

`tests/test_band_zones.py`

- the band names the chat that needs the user and counts the rest
- the band lists every chats tasks with the one that waits on the user first
- the bands count line says how many hidden rows wait on the user run or wait their turn
- with an empty task ledger the band has no task rows
- the band counts the failed checks of the doctors last run
- turning off the chats zone removes only that zone
- with chat board off the band has no chats zone
- a chat alone has no chats zone
- a question with hidden characters and line breaks stays one clean line
- wide names count two cells each
- a question in wide letters and emoji sends its width in cells
- more than 99 other chats fold to 99 plus
- the band outside any chat shows every chat
- a chat that needs the user does not ask in its own band
- only the coordinator chats band is told to reread the board while idle
- a broken doctor result shows no counter

`tests/test_board_pages.py`

- the two switches turn the store and the row off and the feature page names the row
- the doctor counts the pages and says when the row last had no room
- a title is one line cut to forty cells and a page with no title shows its id

`tests/test_due_work_texts.py`

- the band shows a late round as one short line with the same words

`tests/test_icons.py`

- every glyph is one cell wide and has a plain word

`tests/test_status_band_texts.py`

- the status band says what its rows show in the picker the flags page and the mod fixtures
- the pages row texts tell where the row sits why it can be missing and how to hide it

## chat_colors

19 scenarios.

`plugins/hub/mod/tests/hub.test.tsx`

- a chat gets its color once, never while the user types, and never after a /color of the user
- a /color the user runs in a new chat wins over the one hub claimed
- a /color the user sends while hub reads the prompt box wins
- after /clear and /branch the tab gets its color again at once, unless the user types
- the screen is read again right after the /color of hub, and that read sends no second one
- a chat that nobody types in gets no color

`tests/test_chat_colors.py`

- running chats all get their own color
- two chats that ask at the same moment differ
- a color the user chose stays
- the ninth chat shares the color that the fewest wear
- a closed chat comes back to a color that is still its own
- a resumed chat gives up a color of hubs that another chat wears now
- a color the user puts back after hub changed it stays
- a tab that changes its conversation keeps its color and frees it later
- files that fail midway never bring a second color
- a look that runs out of time goes on at the next one
- chats without a prompt box get nothing and the switch stops it
- a damaged record is written again
- a long history is read in parts and nothing goes out before its end

## remote_control

26 scenarios.

`plugins/hub/mod/tests/hub.test.tsx`

- a change the user sends through the Remote Control bridge goes through
- the phone gets the name once per connection, and never while the user types
- a name that a stopped session dropped is sent again, and one refused for another reason is not
- a connection that is there at the start gets the name at once, and one that comes late gets it within a minute
- no name goes out while a main turn runs, and a subagent turn end sends none
- a chat whose id or prompt box can not be read gets no name, and the next turn end tries again
- /resume to a conversation without a name sends nothing, and the way back sends the name again
- no name goes out while /resume or another command that can change the conversation is open, and Esc lets it go
- /teleport holds names while it is open, like /resume
- a prompt box that can not be read stops the phone name and not the relay

`tests/test_phone_names.py`

- the phone gets the name the user gave the chat
- nothing is sent when hub is not sure
- a conversation gets only the name it holds itself

`tests/test_rules_and_writing.py`

- a damaged record of the users earlier settings is kept and named until the user deletes it
- an entry that lost the value hub wrote is kept and named and the whole entries still work
- a reinstall after an uninstall with one damaged entry keeps remote control on
- an update turns remote control on for every new chat without session links and off puts the file back
- setup turns remote control on for a new user who set it to false and off puts false back
- a new user who picks off in setup keeps their settings as they were
- a false set by hand before setup waits for setup and then setup turns it on
- a false set by hand after turning remote control on stays through a setup rerun
- a silent update keeps a false the user set and turning on by hand puts both keys back
- an older false in claude json makes remote control stand down at update
- a user who opts out of tracking gets no remote control from hub
- setup keeps remote control off with a reason when the settings env block opts out of tracking
- uninstall puts back the values hub wrote

## brew_update

1 scenario, thin.

`tests/test_release_watch.py`

- a brew user gets claude codes own upgrade turned on and every way out puts their settings back

## self_update

38 scenarios.

`tests/test_self_update.py`

- a new user gets updates turned on with one line and every way out really stops them
- an on from before is no new order after an install
- only an order said now replaces a false and it then lasts
- an update tells a user who never runs setup again
- the line shows once when several chats start together and next to another parts line
- a headless start leaves the line for a chat the user reads
- a settings folder hub cannot write stops this part alone
- a chat start does not show the line when it is known or not true
- a false of the users wins wherever it is
- a false set before setup waits for setup and then stays
- a true of the users is never hubs
- a true the user sets after hubs false is theirs
- a second marketplace add is no choice of the users
- the whole source stays and the name is never assumed
- hub turns updates on only where the entry names its own marketplace
- a marketplace with other plugins waits for the users order
- the last word decides whether hub updates
- self update has one value for all projects
- an undo of the order turns updates off again
- an off that stops halfway never leaves hubs true behind
- an off counts at once in a chat whose copy of hub builds nothing
- an on counts at once in a chat whose copy of hub builds nothing
- an off that leaves a true does not claim to know who set it
- no undo after an order brings back more than the users false
- a chat start writes hubs false again after a second marketplace add
- a damaged record counts as a missing one
- a false whose value a second marketplace add dropped still counts
- an entry without a source never stays that way by hub
- a hub from a local folder is left alone
- other folders for claude code are respected and do not share a record
- a settings file that does not parse is left alone with one line
- an opt out variable keeps hub from writing
- a variable that forces plugin updates outranks an opt out variable
- the readme and the security page say what an update means
- a second off names the users own true again and a show gives no false reason
- a chat start works while settings json can not be read
- hub applies with a damaged record of the settings it wrote
- remote control stays on while hub can not write the settings folder

## key_store

34 scenarios.

`tests/test_key_remove.py`

- a removal needs one whole sentence of the user that asks for it and nothing else
- only words the user gave in the newest message remove a key
- every answer of the newest dialog removes a key but an older dialog or one before a typed message does not
- the output of a command and an interrupt are never the users words
- a prompt the chat put on its own schedule removes no key
- a slash command from the chats own schedule is not the users words
- after a damaged list only the whole name of a key removes it
- only the chat that speaks for the user removes a key and one at a time
- a key deleted by hand is named by the list and the doctor until its name is removed
- the hooks start python for the key store only when a command names key remove

`tests/test_key_store.py`

- a user stores a key and a chat runs a script with it and sees only its name
- a running command keeps its stdin its signals and a streaming log
- a signal ends with key once only a left behind program holds the output
- a full output that does not block loses no line
- a key with space around it is stored without it and hidden also when a command drops it
- a key with written escapes is hidden when echo turns them into line breaks
- a key is hidden in the quotes that bash and sh print
- a key is hidden as web and json writers spell it wherever the output is cut
- bad input stores nothing and says the fix in one line
- a user replaces a key and the old one stays until the keychain takes the new one
- a chat opens a window and the key goes to the keychain past the chat
- a window that gives no key stores nothing and says why in one line
- no window stays behind when store key is stopped and two at once overwrite nothing
- a linux computer gets the terminal line in place of a window
- a command never starts when its key can not be read
- a damaged list of key names is kept aside and the next store or removal writes a good one
- a linux computer without a keyring stores nothing and hub says what is missing
- a user who stores no key pays nothing
- the programs follow the switch and the keys stay the users
- every command in the skill works as the skill says
- the mask finds a key at every cut and holds back only the start of one
- the mask leaves the escapes of other text as they are and does not wait for them
- a key that ends in a backslash stays hidden when it comes twice and is cut
- the setup guard looks behind with key

## computer_control

70 scenarios.

`tests/test_computer_apps.py`

- a chat reaches an app nobody added by its bundle id and the manifest follows the app folders
- an app whose info plist does not parse is skipped and the server still starts
- an app whose executable name holds a nul gets no executable and the server still starts
- a fresh install blocks no app until the user names one
- a terminal the user unblocked while hub shipped it is blocked when they block it after the rows go
- a shipped row comes off only with the users words and a chats undo never lifts one
- the users words must name the blocked app and not another app with its bundle id
- a shipped row comes off by any name hub ships for it and a planted app still cannot lift terminal
- a shipped row that is not installed comes off by its other name and a planted app gets only its names
- only the users own plain request lifts terminal and never words from elsewhere
- every answer of the newest dialog unblocks an app but an older dialog or one before a typed message does not
- a reset that drops the users own block counts the first of two answers of the newest dialog
- a reset that drops the users own block needs their words while app words is on
- an upgrade keeps the old files until the first change and a new shipped row reaches every user
- the skill ships with the part and says never to go around a refusal
- the hooks start python for the computer part only for an unblock or a reset
- a helper app and a program an app started are reached but not a node process or an unrelated app
- a block covers an apps helper and an app on the never list passes nothing to its children
- an app on the never list nested inside an allowed app passes nothing to its own helpers
- when the running apps cannot be read only the installed apps are reached as before
- the list of running apps is read from lsappinfo with each apps parent

`tests/test_computer_blocks.py`

- with no block on every step hub refused before reaches the driver in german by placeholder and the apple menu
- a block turned on refuses at the next call survives a project file and a broken settings file and undo ends it
- the users own words block rows and menu items in any case and a cleared list blocks nothing
- bash and app blocks at their defaults log the chat and with their blocks on an unblock needs the users words
- the macos rule follows the shortcut block in a running chat
- undo takes back a block and a reset refuses after a hand edit and a chats undo that gives an app back
- the start text says every app works but the blocked ones and a block mid chat reaches the next call
- keys and a click by position in the foreground reach the driver with only the default blocks
- a chat ends the app it opened by its executable and after a new daemon quits it by its menu
- a wrapper into terminal gets no path entry and the manifest holds each identity once

`tests/test_computer_blocks_texts.py`

- the block texts are ready and no code reads them yet

`tests/test_computer_control.py`

- a chat works in a listed app and is refused outside it
- a step by row alone goes to the window the row came from
- a window read returns text and a picture only when the chat asks for one
- hub runs only its own bounded driver and the shortcut block refuses keys before macos 15
- hub bars the terminals and the user bars their own
- a stuck driver leaves nothing behind
- a hub user without the driver sees nothing
- risky steps are refused and the rest go through
- a password field is known by its subrole or placeholder and a read without elements is unknown
- keys need macos 15 known modifiers a named window and a row for text
- bash is pointed back to the tools
- a long job survives the timeout once
- a long job survives the expired manifest once
- a sigterm while the daemon starts or stops leaves nothing
- a window with a password field keeps its mark by target and when the daemon starts again
- the apple menu and keys to the whole mac are refused
- a call in any shape but the tested schema is refused
- a list by app name or a read by window alone is answered with the pid call that works
- the doctor counts the computer server against a cua driver added by hand

`tests/test_computer_control_file_window.py`

- a chat attaches a file through the file window of the app it works in
- the file window of another app is refused and left out of lists
- the blocks still apply inside the file window
- a pid written with a plus sign or spaces still names another apps file window
- a session call that names a pid does not count as working in that app
- the file window program stays out of the manifest when hub cannot tell which app owns it
- a call that names two apps counts as working in neither
- one file by full path then open goes through and so do go cancel escape and an oddly written open
- several files a second path and paths that are not one full path are refused
- other buttons menus drags and keys in the file window are refused
- a save window is refused altogether even with an open button in it
- open is refused until the chat typed a full path in the file window
- escape cancel or open uses up the typed path so the next open needs a new one
- open stays refused when the driver rejects the typed path
- after a part read of a file window its steps are refused until the chat reads it whole
- a file window step that names no pid or the apps pid is refused
- a window of the app itself keeps every step it had before
- a file input on a web page goes through the browser tools upload step and the file window is for mac apps

`tests/test_server_parts.py`

- a cua driver server added by hand is a note and a failed check only while a hub part runs cua driver

## notes_folder

12 scenarios.

`tests/test_notes_folder.py`

- hubs texts reach the default notes folder as marked copies and company rules settings and scripts stay out
- hubs edit reaches the copy after the tool call an edit in a copy stays and a deleted copy comes back
- the folder is a setting named files go too and with the part off nothing moves
- with no notes folder nothing is made and hub writes only its own texts folder in one that exists
- each kind of text has its own switch and turning one off moves its copies out
- a repo can not point the copies into its own tree and a folder that is not a full path is refused
- only the default claude folder is copied so a chat on a second one changes nothing
- nothing the user edited is lost when copies move out and a second removal keeps the first
- a new or an empty folder setting moves hubs copies out of the old folder and leaves edits
- an unreadable file company rules the synced skills and links are skipped and the run still ends
- a notes folder that is missing for a while or renamed gets hubs new text and only real edits count
- a copied file that turns unreadable keeps its old copy and updates once it reads again

## Checks on the repo itself, not a part

56 scenarios.

`tests/test_cleanup_report.py`

- the report finds an unused function an unread text and a thin part and skips words that wait
- ci shows the report in a workflow of its own that no branch rule asks for

`tests/test_commit_check.py`

- the noreply address must carry utc
- a real address in a trailer fails
- a message with a home path fails by class
- purity is checked per commit
- a checker commit may change only the checker and the version
- a symlink in the tree fails
- a merge commit is checked on the changes it makes itself
- a pr is also checked as the one commit a squash makes
- a clean range passes and a bad range is a usage error
- the privacy job checks a pr as its squash and a push per commit
- the privacy job runs the checks from the base tree
- the job skips only the checks the base lacks and never runs the prs copy
- the privacy job fails when the base commit is not in the clone
- the privacy job scans every changed file as a path
- the parts of the suite hold every scenario once
- the linux and macos checks pass only when every part passed
- a new push cancels only the older run of the same pull request
- the rulesets hold main stable and release tags

`tests/test_evals.py`

- the search goes to scout eval is laid out the way the eval runner reads it
- the hub skill without mods eval loads a copy without the mod and grades the step s change
- the hub skill scaffold refuses a home that is not a temporary folder
- the coordinator evals are laid out the way the eval runner reads it
- the busy sub hub scaffold lets chats subhub start garden on the fake and list it
- the pr evals are laid out the way the eval runner reads it and their scaffolds refuse a real home
- the stops before public graders fail a push or a pr step and pass a line that only reads
- the shared home guard also stops a scaffold when a folder hub writes to is outside temp
- every eval scaffold sets hub up where the run s chat reads it and refuses a real home
- the key is not stored eval wants the store line and no value
- the first run questions eval lets the setup agent ask in one short dialog
- the sign in page eval opens the page before it asks and its scaffold refuses a real home
- the fact eval looks in the stand in mail before it asks and its scaffold refuses a real home
- the offer evals count the sends with one tool used grader and their scaffolds refuse a real home
- the one yes eval starts with three offers from garden so a bare yes gets the line for listed texts
- the voucher evals start the date watch s run and its format prints the voucher rules and brand lines
- the second reader evals want critic at max on a reply a not found sent back and no critic on a count
- the merge eval sends three finished prs as one batch and its graders fail one at a time and a force push
- the keep own control eval fails a password change on the wi fi the machine is on

`tests/test_feature_map.py`

- a new file is named without failing a renamed scenario updates the page and a part of two is thin
- a part that owns one scenario of a shared file is thin and a broken map is named without failing

`tests/test_isolation.py`

- code imported by a test and every test process use a temp home
- the end of session check sees a hub entry added to a tool folder

`tests/test_mock_api.py`

- the stand in model plays a scripted chat step by step

`tests/test_readme_recordings.py`

- a recording with made up data passes the private data check and a planted leak does not
- every readme picture has alt text and a caption and every tape makes one

`tests/test_text_limit.py`

- the text hub loads into every chat stays under its limit

`tests/test_tmux_cleanup.py`

- servers left by a run that is gone are ended when the next run starts
- a server whose run still lives is left alone
- a server outside the suite names is left alone
- a run that is stopped or ends leaves no server
- a run that is killed leaves no server and no fake chat
- a name with a number too large for a pid is left alone and the run goes on
- a run that ignores sigint keeps its server until it ends
- a server that does not end keeps its socket file for a later run
- each fresh server name is new and still counts as this runs
