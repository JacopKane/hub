For this watch, a record also holds these fields.
- Each folder may give a `marker`, the newest item you read there, as its time such as "2026-03-02T08:40" or its own opaque ref. It is never a name or words from a message. hub moves its marker only past dates it counts as handled.
- Every run that does not skip reads every source, so none of its folders is not_due.
- A folder that a PIN or a passcode locks gives the reason locked.
- Name each thread you read only from its preview, with its unread count, in the folder's `preview_threads`, such as [{"who": "garden club", "unread": 3}]. A chat you name as "not opened, live status" goes there too, with `"why": "live_status"`, such as {"who": "robin", "unread": 0, "why": "live_status"}.
- `dates` is optional. Each entry is one date from a folder you read, such as:
{"place": "texts", "folder": "inbox", "who": "alex", "title": "Birthday at the shed", "date": "2026-03-07", "time": "15:00", "ref": "<that message's id>", "state": "added", "event_id": "<the calendar's id for the event>", "read_back": true}
- A date's `state` is added, there, not_added, moved or removed. A date with no time leaves `time` out.
- A not_added date gives a `reason`. A lasting one is view_on_phone, photo, open_meetup, not_for_owner, behind_link, no_date, out_of_window, cancelled, preview_only, done_at_source, has_guests or not_own_event, and a behind_link date also gives the `site`. Use write_refused when auto mode or the calendar refused the write, write_failed when the write failed, and other for anything else. Those keep the folder's marker where it was, so the next run tries again.
- A date counts as added only with its `event_id` and `"read_back": true`. Without them hub tells it as not added, and the marker stays.
- A moved date gives the event's new `date` and `time`, and a removed date its old ones. `who` names the thread, as in the date that added the event. Each counts only with the `event_id` and `"read_back": true`, and only for an event the watch added from that thread.
- An added date that overlaps an event already in a calendar gives that event's title in `overlaps`. A date whose thread has a voice message after it gives `"voice_after": true`.
- Run `{{step}} sweep learn`, follow its rules for facts about the owner, and copy each folder line it prints into `folders`.
- A one-time code seen in a message, such as for signing in or a payment, never goes into the record. A voucher code the owner received goes only into `vouchers`, while `sweep format` prints the voucher rules.
