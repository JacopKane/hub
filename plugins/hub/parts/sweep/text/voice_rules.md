Voice message rules. Playing a voice message shows its sender a "played" mark, even where read receipts are off, so never play one the owner has not played. Read each voice message by the first of these steps that works.
- When the app shows its transcript without a tap, read that text.
- When the app saved its file by itself, run `{{step}} voice '<that file>'`, with any single quote in the path written as '\'', and read the text it prints.
- When it already shows as played, download its file, read it the same way, then delete only the copy you downloaded, by its exact path.
- When none of these works, leave it unplayed and name it in the record with the reason only_playing. Give unreadable instead when `voice` could not read its file, and no_engine when no transcriber is installed.
- A transcript counts as message text, so the date rules read it as they read a typed message.
- A one-time code spoken in a voice message never goes into the record, a note, an event or anything you write in this chat.
