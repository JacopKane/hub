---
name: hub-learn
description: Turns a correction or a new preference into one lasting rule in the right file, so the user never says it twice, and applies it now. Use it when the user says "remember this", "update your instructions" or "so this never happens again", or corrects the same mistake a second time.
argument-hint: "[the rule, in the user's words]"
---

# Learn

This skill makes a correction stick, so the user never has to say it twice. A correction usually comes back for one of two reasons. A rule already existed and was not applied, or it was written for the one case instead of the rule behind it.

Read `references/batch.md` when several learnings are collected at once, for example from threads, past chats or a review.

First look in your skill listing for another skill whose description says it turns corrections into lasting rules. Judge by the description, not by the name, and skip hub-learn itself. If one fits, call it with the Skill tool, give it the user's words, and follow it instead of the steps below.
<!-- hub:section learn.lessons -->
When that skill is done, still do step 8 below.
<!-- hub:end -->

## Steps

1. **Pin the rule.** Quote the user's exact words with the date, and name the incident in one line. Then write the general rule behind it, not the one case. "A reviewer who knows the code outranks an automated review" holds for every reviewer. "Trust this one reviewer over the bot" holds for one. If the user did not say "remember this" or similar words, show the rule and its file, and ask with the question tool before you write.

2. **Pick the mechanism before writing.** Take the first that fits.
<!-- hub:section learn.instructions.hooks -->
   - If a script can check it, write a hook with a test next to it, wired in `~/.claude/settings.json`. Write the failing case first. Let a near miss pass, and test both the near miss that passes and the clear miss that is refused.
<!-- hub:end -->
   - If it matters only for some files, write a rule file in `~/.claude/rules/<topic>.md` with a `paths:` list of globs.
   - If it is a procedure the user or a task starts, write a skill in `~/.claude/skills/`.
   - If it is about who does the work (model, tools, standing brief), change an agent file in `~/.claude/agents/`.
   - Otherwise, write one short line in a rules file, placed by step 3.
<!-- hub:section learn.instructions.hooks -->
   - If the same correction came back a few times, the text did not hold. Ask the user with the question tool whether to make it a hook.
<!-- hub:end -->

3. **Pick the one right place** for text.
   - `~/.claude/CLAUDE.md` holds how the user works in every project. It is the default home for a personal rule.
   - `~/.claude/rules/<topic>.md` holds a standing rule set on one topic. Without `paths:`, every chat and every agent loads it.
   - The project memory folder (`~/.claude/projects/<project>/memory/`) holds setup facts, ids and tool quirks only.
<!-- hub:section learn.instructions.ledger_and_memory -->
   - The coordinator's ledger holds live, dated state and open items. The coordinator chat's start notice gives its path. Dated state never goes into a rules file or the memory folder.
<!-- hub:end -->
   - A skill in `~/.claude/skills/` is only for a procedure the user starts on purpose.
   - The repo's `CLAUDE.md`, `AGENTS.md`, `.claude/` and `.cursor/rules/` belong to everyone who pulls the repo. A personal rule never goes there. Write there only when the user asks for a team rule, and only after the zone check in step 5.

4. **Search before writing.** Search the user's CLAUDE.md, rules files and memory folder for the topic and its synonyms. If a rule already exists, sharpen it instead of adding a second one, so there is one source of truth. If the miss happened even though the rule existed, add a concrete check that would have caught it, for example "before sending, scan the draft for bare ticket ids".

5. **Check who can read the file.** A rule is sync content. It may follow the user to their own devices, but no further. Before each write, run `{{step}} zone <path> --for sync` and read the first word of its answer.
   - If the first word is `ask`, write nothing. Ask the user the zone question it printed, word for word, with the question tool. If they keep it local, write the rule to the place it offers, in the memory file format of step 6.
   - If the first word is `ok`, the file may go there. Write it.
   - If the command fails or prints anything else, write nothing and tell the user the check did not run.

6. **Write in the existing format.**
   - In a rules file, match its voice and headings. Read the whole section first and keep its structure. Write one short imperative line that states the rule, then the user's words in quotes, so a later reader knows where it came from. Leave out ticket ids and the story of the incident.
   - In a memory file, use the front matter the other files in the folder use, then the user's quote, `**Why:**` and `**How to apply:**`. Add one index line to the folder's `MEMORY.md`, in the same format as the lines around it.
   - Never soften or delete one of the user's rules to fit the new one. If two rules conflict, show both and ask which wins.

7. **Apply it now.** Redo the thing the user corrected in the same turn (fix the link, run the check again, read the thread again). Tell running agents the new rule if it touches their work.
<!-- hub:section learn.lessons -->

8. **Record the lesson,** so hub can check later whether the rule worked. The ledger file is the project ledger, `ledger.md` in the folder of this chat's transcript.
   - After you write the rule, record it with `{{step}} ledger learned <ledger file> '<your section>' <short-name> --file <path> --rule '<its first words>' --when '<when it applies>' --proof '<the user's words>'`.
   - In step 4, also look in the ledger for a "Learned" line that names the rule's file and first words. When you find one, do not record it again and do not sharpen it yet. Add a line that starts with "Correction again <date> [<short-name>]" with `{{step}} ledger append`, in the section that holds the "Learned" line, because hub counts only the corrections in that section. If the user objects to the rule itself, start the line with "Correction against <date> [<short-name>]".
   - When hub says the ledger has lessons to look at, run `{{step}} ledger lessons <ledger file>` and do what it says. Never change or remove a rule because of a verdict without the user's yes. Keep means record it again unchanged with `ledger learned` in the section its block names, which starts a new 60 days. Sharpen means change it by steps 4 to 6, then record it again in the section its block names. Remove means take the rule out of its file, then remove its lesson lines with `{{step}} ledger remove`.
<!-- hub:end -->

## Report

Two or three lines:
- which file changed, with the exact new or changed lines in a code block;
- what you redid under the new rule.

No reasoning story. The user reads the diff.
