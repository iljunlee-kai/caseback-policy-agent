# Saved policy pages (not in the public repo)

The marketplaces' terms do not allow automated collection, so each page is
saved by hand. Only this README is committed; `*.md` here is gitignored.

One file per page, named like `ebay-money-back-guarantee.md`:

```
---
title: eBay Money Back Guarantee policy
marketplace: ebay            # ebay | amazon
policy_type: general         # inr | snad | returns | seller_protection | a_to_z | general
source_url: https://www.ebay.com/help/policies/ebay-money-back-guarantee-policy/ebay-money-back-guarantee-policy?id=4210
checked_on: 2026-12-15       # the day you copied it
---
(paste the page text here; keep the headings as lines starting with #)
```

Then run `python -m caseback_agent.ingest`.
