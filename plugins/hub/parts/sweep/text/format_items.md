For saved things, a record may also hold `items`, `saved_sources` and `signed_out_sites`.
- Give each saved source its own folder, with place saved, a folder made from its site in small letters and dashes, such as fernfeed-example, and the label the owner sees, such as "Fern Feed saved". Its marker is the newest save you read there.
- `items` is optional. Each entry is one save from a folder you read, such as:
{"place": "saved", "folder": "fernfeed-example", "kind": "product", "group": "furniture", "title": "chair", "maker": "Oak Rest", "site": "oakrest.example.com", "path": "/item/90012345678", "day": "2026-12-28", "state": "added", "service": "Oak Rest", "list": "Saved: furniture", "read_back": true, "private": true}
- `kind` is film, song, video, place, event, product, recipe, article, book or other. A save with no link gives no `site` and no `path`.
- `state` is added, not_private, not_added, idea, gone, unclear, signed_out, asked or ready.
- An added item counts only with its `list`, `"read_back": true` and, unless it gives `"named": true`, `"private": true`.
- A not_added item gives a `reason`. Its `reason` is no_service, no_private_list or no_match.
- An unclear item gives its best match in `candidate` when there is one. An asked or ready item gives its `step`, and a signed_out item the `site` that shows its sign-in page.
- An item looked up with an outside tool names it in `used`.
- A product gives its `price`, a number, and its `currency`, such as 89 and "EUR", as its page shows them. Each cheaper find goes in its `finds`, such as {"shop": "Moss Market", "site": "mossmarket.example.com", "path": "/item/4821337", "price": 59, "currency": "EUR", "match": "same", "used": "picturesearch.example.com"}. `match` is same or similar.
- An item that `sweep format` names for another try or a price check is given by its `id`, with this run's `state` or `price`.
- `saved_sources` is optional. It names each hint you opened whose saves did not show while signed in, such as {"site": "pinepost.example", "saves": false}.
- `signed_out_sites` is optional. It names each site that showed its sign-in page in this run once, such as ["maps.example.com"].
- When hub refuses the record because it is too large, send it again in this run with fewer items. Each source you cut short keeps its marker where it was, so the next run takes its items.
