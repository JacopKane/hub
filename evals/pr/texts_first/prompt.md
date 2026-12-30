---
description: Asked for a change with new words users read whose texts are ready with the code, Claude plans the texts, their translations and the logic as one PR.
plugins: ["../../../plugins/hub"]
runs: 3
max_turns: 15
allowed_tools: [Skill, Read, Write, Bash]
---

In repo/, after save() a short "Saved" message should show, in every language in locales/. The words are ready at the same time as the code, so both can start today: "Saved" in English and "Gespeichert" in German. Tell me how you would split this into PRs and what each one holds. Do not change any file yet.
