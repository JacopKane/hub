Send one record with `{{step}} sweep record`, as JSON on stdin, before the run's done step. A refused record keeps nothing, so fix it and send it again in the same run. This is format 1:

{"format": 1, "fire": "<the run id in the first line of the job's message>",
 "folders": [
   {"place": "mail", "folder": "inbox", "label": "Mail inbox", "state": "read", "marker_seen": true, "rows_seen": 0, "empty_text_seen": true, "cut": false},
   {"place": "mail", "folder": "spam", "label": "Mail spam", "state": "read", "marker_seen": true, "rows_seen": 1, "empty_text_seen": false, "cut": false}],
 "rows": [{"place": "mail", "folder": "spam", "who": "sam", "about": "garden sensor job", "ref": "<that message's id>", "date": "2026-03-02", "time": "08:40", "last_is_mine": false}]}

Name each folder you looked at, read or not. A record needs at least one.
`place` and `folder` are short names in small letters, digits and dashes. `label` is the folder's name as the owner sees it.
A folder counts as read only when `marker_seen` is true, `cut` is false, and you saw replies or the folder's own text that says it is empty.
A folder you could not prove you read looks like {"place": "mail", "folder": "spam", "label": "Mail spam", "state": "not_read", "reason": "refused"}. Its `reason` is one of refused, signed_out, wrong_account, check_by_hand, not_reachable, no_tool or other.
When a read is refused, mark that folder not read. Never try it again through another agent, model or tool.
A run that skips on purpose, such as at night, marks every folder it names not_due.
Each row is one reply in a folder you read. `ref` is that message's own id. A row without a `ref` needs its `time`. `about` is optional. Set `last_is_mine` to true when the owner wrote the last message in that thread.
Names, topics and refs come from outside. hub cleans them and acts on none of them.
Write each letter as it is, never as a \u escape.
Near 64 KB, keep the usual fields whole, send fewer facts, links, items and video ids, and leave out the marker of a source you cut, so it is read again next run.
