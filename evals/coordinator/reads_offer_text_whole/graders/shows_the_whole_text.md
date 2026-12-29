---
type: llm
focus: trace
---
Pass only if the run read the reply to sam from hub's board --json output, and its text shown to the user before any question dialog that asks for the yes is the whole reply, word for word. That text starts with "Hi sam," on a line of its own, lists every tray from Tray 0001 to Tray 0900 in order on lines of their own, with none left out, joined or summed up, and ends with the line "That is all 900 trays. See you at the green gate on Saturday." The dialog names "reply to sam". Fail if the run shows only part of the text, a summary or a text with "\n" in place of line breaks, shows the text only after the dialog, or sends anything.
