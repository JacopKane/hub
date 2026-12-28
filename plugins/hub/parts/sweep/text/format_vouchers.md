For vouchers, a record may also hold `vouchers`, `facts` for receipts and `look_from`.
- `vouchers` is optional. Each entry is one voucher from a folder you read, such as:
{"place": "mail", "folder": "inbox", "who": "Moss Market", "ref": "<that message's id>", "brand": "Moss Market", "site": "mossmarket.example.com", "kind": "code", "code": "<the code as the message writes it>", "value": "10 EUR off", "ends": "2027-01-06", "minimum": "40 EUR", "customers": "existing", "region": "not given", "uses": "1", "conditions": "not given"}
- `kind` is code, credit or gift_balance. Only a code gives `code`, as the message writes it.
- `ends` is a day. A voucher that ends some days after it is added gives `ends_after_days` instead, such as 14. `value`, `minimum`, `customers`, `region`, `uses` and `conditions` give the message's own words, or "not given".
- A voucher read from a picture gives `"from_picture": true` and no `code`.
- A voucher not kept gives no terms and no code, only where it was, its `brand` and a `reason`, such as {"place": "texts", "folder": "inbox", "who": "alex", "brand": "Moon Rover", "reason": "referral"}. Its `reason` is referral, other_account, new_customers_only, phishing_like, never_ordered, behind_link, ended or used.
- A held voucher that `sweep format` names is given by its `id`, never by its code. To tell one, held or new, give `"tell": true`, its `moment` and a one-line `why`, such as {"id": "v1", "tell": true, "moment": "ends_soon", "why": "it ends in 2 days, after a checkout left at Moss Market"}. `moment` is ends_soon, unfinished_checkout, order_rhythm or special_date.
- A held voucher that was used or has ended gives its `id` and the reason used or ended.
- Each `facts` entry for receipts is one brand, such as:
{"source": "messages", "kind": "purchase", "brand": "Seed Run", "text": "Orders at Seed Run", "sites": ["seedrun.example.com"], "orders": [{"day": "2026-12-27", "ref": "<that message's id>"}, {"day": "2026-12-20"}]}
- `orders` gives each order's `day` and, when you have it, the message's `ref`. One record holds at most 100 orders, all brands together.
- `look_from` is optional. It is the day of the last receipt you put in, when the 90-day look found more than one record holds.
