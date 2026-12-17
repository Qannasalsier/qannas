# Gaming price collector (Amazon.sa + La3eb)
Run: `python3 collector.py` -> products.json + report.json
No AI at runtime. 4s delay between requests, browser UA, curl fetch,
503/429 retry with backoff, stops Amazon on empty/blocked page.
Amazon blocks after ~7 search pages from one IP: run categories in
separate scheduled runs (e.g. 2 categories/hour) or fewer pages.
Filters: Amazon rating <3.8 or missing excluded; price <40% of same-model
median excluded. Matching: same brand + shared model code or >=2 distinctive
name words, score>=0.65, model-number and price-ratio conflicts rejected, Hz/inch conflict rejected.
Targeted matching: `python3 targeted.py` searches the other store by
brand+distinctive name/model for unmatched products, same strict rules.
Amazon delay 5s, stops at first empty/blocked page; La3eb delay 4s.
Results accumulate in products.json/report.json (targeted_runs).
Note: Amazon blocked after 1 and 6 targeted searches in two runs;
La3eb targeted searches (260 total) yielded 5 new matches, all in
the first 100. Remaining catalog overlap appears genuinely low.
