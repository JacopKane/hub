For leave times, a record may also hold `leaves`. Each entry is one trip, such as:
{"event_id": "<the trip's event id>", "title": "Seed Planner", "date": "2026-03-07", "time": "16:00", "place": "the seed shop", "place_from": "chat", "who": "sam", "label": "Text messages", "start": "stop", "minutes": 35, "estimate": true, "leave_at": "15:15", "route": "leave_event", "leave_event_id": "<the Leave now event's id>", "reminders_read_back": [10, 0], "push": "none", "bring": "seed trays"}
- `minutes` is how long the way takes. `estimate` is false only when a route lookup gave it.
- `start` is stop, before or missing. A trip whose start is missing gives no `leave_at`, and its `route` and `push` are none.
- `place_from` is event or chat. A place from a chat gives that thread's `who` and `label`. `place` is a public name, such as a venue or a station. A home is "a private place", never its address.
- `route` is leave_event when the "Leave now" event was made and read back, none when it was not, and set_elsewhere when the trip already had a leave time. A leave_event trip gives `leave_event_id` and `reminders_read_back`, the reminder minutes the read-back shows, or [] when it shows none.
- `push` is sent or not_sent, as the push notification answered, or none when you sent none.
- `bring` is optional, and names in a few words what the thread says to bring or prepare.
- `clash` is optional, such as {"with": "Seed swap", "kind": "too_far", "gap": 15}. Its `kind` is overlap or too_far. A too_far clash gives the minutes between the end of the other event and this one in `gap`.
- A trip whose plan was cancelled, or whose event is gone, gives `"gone": true` once its "Leave now" event is deleted and read back as gone.
