For this watch, a record also holds these fields.
- Each folder may give a `marker`, the newest item you read there, as its time such as "2026-03-02T08:40" or its own opaque ref. It is never a name or words from a message. hub moves its marker only past dates it counts as handled.
- A folder that `{{step}} sweep due` did not name this run looks like {"place": "texts", "folder": "inbox", "label": "Text messages", "state": "not_due"}. It is not read, and it does not count as not checked.
- A folder that a PIN or a passcode locks gives the reason locked.
- Name each thread you read only from its preview, with its unread count, in the folder's `preview_threads`, such as [{"who": "garden club", "unread": 3}]. A chat you name as "not opened, live status" goes there too, with `"why": "live_status"`, such as {"who": "robin", "unread": 0, "why": "live_status"}.
- `dates` is optional. Each entry is one date from a folder you read, such as:
{"place": "texts", "folder": "inbox", "who": "alex", "title": "Birthday at the shed", "date": "2026-03-07", "time": "15:00", "ref": "<that message's id>", "state": "added", "event_id": "<the calendar's id for the event>", "read_back": true}
- A date's `state` is added, there or not_added. A date with no time leaves `time` out.
- A not_added date gives a `reason`. A lasting one is view_on_phone, photo, open_meetup, not_for_owner, behind_link, no_date, out_of_window, cancelled or preview_only, and a behind_link date also gives the `site`. Use write_refused when auto mode or the calendar refused the write, write_failed when the write failed, and other for anything else. Those keep the folder's marker where it was, so the next run tries again.
- A date counts as added only with its `event_id` and `"read_back": true`. Without them hub tells it as not added, and the marker stays.
- An added date that overlaps an event already in a calendar gives that event's title in `overlaps`. A date whose thread has a voice message after it gives `"voice_after": true`.
- A one-time code seen in a message never goes into the record.
