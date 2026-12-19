# AI usage

## Tools

Claude (Anthropic), in one long working session. No other AI tools.

## What I had it do

- **Profile the four CSVs.** Run pandas checks for duplicates, date formats, town spellings, GPS gaps, join keys, billing concentration and visit patterns, and report what it found.
- **Draft the code.** Cleaning rules, beat ranking, GPS verification, the SQLite store, the HTTP server, both web pages and the test suite.
- **Draft the checklist wording** for the four outlet types.
- **Drive the finished app in a headless browser** and take screenshots, so I could look at it on a phone-sized screen.
- **Draft this README and the video outline.**

## What I decided myself

- Build for the BDM first and let the manager view fall out of it.
- Stop at one flow (beat, check-in, checklist) and leave offline, login and the never-billed counters out.
- Say plainly that GPS cannot prove a conversation happened.
- Which of the data findings go in front of the manager, and framing them as questions rather than accusations.

## Where the AI was wrong, and how it was caught

**The "next door" distance was inconsistent with the check-in radius.**

The first version of the check-in code flagged another counter as "next door" only if it was within 50 m, but accepted a check-in as verified within 100 m. That means a BDM standing in the wrong shop 80 m from the right one would see a clean green "Location confirmed" with no warning, which is the exact failure the brief describes.

I caught it by not trusting the threshold and measuring the data instead: after merging twin outlet codes, I computed the distance between every pair of distinct counters in the same town. Only 9 pairs are within 150 m, the closest 45 m. Looking at that against the 100 m verify radius made the mismatch obvious. The rule is now: if any other counter is within the verification radius, the result is "area confirmed", not "confirmed". There is a unit test for it (`test_shared_wall_is_not_claimed_as_verified`).

**Smaller one, caught by a test.** The first version of the counter detail endpoint read a `reasons` field that only exists on ranked results, so opening a counter crashed the request with a `KeyError` and dropped the connection. The full-flow API test caught it on its first run. I also added a catch-all so a future bug returns a JSON 500 instead of a dropped connection.

**An assumption the data corrected.** The brief says three outlets "share a wall" in Madurai, and I first read that as a GPS-neighbour problem. The data shows the real version is mostly duplicate outlet codes at identical coordinates (20 pairs across nine towns, two of them in Madurai), and only 9 distinct counters in the whole file sit within 150 m of another. So I handled it by merging the twins rather than building more GPS logic.

## What I checked myself

- Headline figures on the manager page against an independent pandas calculation done before the app existed: 16% of visits to the counters making 80% of billing (15% by outlet code, 16% after merging twins), about 40% of visits to no-billing counters (41% / 40%), about 5% out of territory (4.8% / 5%).
- The iStore Telecom row (OA0305 + OA0817) by hand against the raw CSVs: billing of ₹39.75L on one code and zero on the other, 17 visits split 7 and 10.
- The five-item cap by test, for every outlet type with and without credit.
