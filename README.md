# Beat Companion

A phone-first tool for a BDM on the road. It answers three questions, in this order:

1. **Which counters should I visit today?** A ranked beat of 8, ordered into a walkable route, each with a plain reason ("Billed ₹20.6L in Jun, nothing in Jul. Not visited in 21 days").
2. **Am I at the right counter?** One-tap check-in that says what it can and cannot prove.
3. **What do I cover once I'm inside?** A checklist of at most five items, different for each outlet type, that ends with the order.

The manager gets a second page (`/manager`) built from the same records. It is a by-product of the BDM using the tool, not a form the BDM fills in for the manager.

## Run it

```
py -3.13 run.py
```

Open http://localhost:8000. Python 3.9+, standard library only, nothing to install. Data is read from `data/`. In-app visits are saved to `beat.db` (SQLite, created on first run).

`python3 -m unittest discover -s tests` runs 17 tests (cleaning rules, GPS verification, beat logic, and a full API visit flow).

## Try it in two minutes

1. Pick a BDM, e.g. **Mohan Raj (Dindigul)**.
2. Tap **iStore Telecom**. It is one counter with two outlet codes (OA0305 and OA0817).
3. Turn on **Demo mode** (bottom of the beat screen) so you can pretend to be standing somewhere. Choose *At a different shop* to see the wrong-shop warning with a "Switch" offer, then *At this shop*.
4. Go through the five items, save, and open **Manager view**.

## What I found in the data (and what it changed)

| Finding | What I did about it |
|---|---|
| 820 outlet codes, but 20 pairs share identical GPS, owner and name (one has "- Branch" or a trailing space). Billing and visits for each pair are split between the two codes. | Merged each pair into one *counter*. 800 counters. Orders are booked on the code with more billing. |
| The "shared wall" problem, once twins are merged, is small: only 9 distinct counters in the whole file are within 150 m of another, the closest at 45 m. | Check-in says "area confirmed" rather than "confirmed" when another counter is within 100 m (the verification radius). |
| `Status` is not reliable. 421 outlets are labelled active, only 145 billed in July. One "Inactive" outlet billed all six months. | Ignored it. Priority comes from billing. |
| About 40% of logged visits go to counters with no billing in six months. Only 16% go to the 131 counters that make 80% of billing. | Shown to the manager. The beat ranks by money at stake. |
| 183 visits say "shop closed" and still log 20+ minutes. 30 visits share a BDM, date and minute with another visit. 31 check in before 8am or after 8pm. | Shown as questions for a conversation, not accusations. The log is self-reported. |
| Mixed date formats, 40 spellings of 12 towns (Nellai, Mdu, CBE, Madras…), phones like `0` and `917204082411`, 108 outlets with no GPS, 77 outlets with no status. | Cleaned in `beat/clean.py`. Unrepairable values stay empty and the app shows less, it does not guess. |

## How the beat is chosen

For each counter: `score = usual monthly billing × urgency × recency`.

- **Urgency**: stopped billing (0.45–1.0, higher the more recent), billing under 70% of its usual (0.5–1.0), steady (0.2), never billed (0, left off the beat).
- **Recency**: a counter visited yesterday counts about 25%; 21+ days since the last visit counts 100%. Visits recorded in the app count immediately.
- Top 8 not already done today, then ordered nearest-neighbour so the day is a route, not a list.

The weights are my judgement. I have not tested them with a BDM, and they are the first thing I would change after a week of real use.

## What the check-in does and does not prove

It proves the phone was within 100 m of the counter's pin. It does **not** prove a conversation happened. The better evidence is what the BDM records inside (what was holding them back, units agreed, money collected) and whether billing moves afterwards. The statuses are: *confirmed*, *area* (a neighbour is close), *far* (with a "you look to be at X, switch?" offer), *weak GPS*, *no GPS*, and *no pin* (counter has no location; a clean first check-in saves one).

## What I assumed

- Dates with slashes are day-first (`22/12/2024` appears, so month-first is impossible).
- The data ends 31 Jul 2026, so the app treats "today" as 1 Aug 2026 so the demo is coherent.
- One BDM per territory (12 towns, 12 BDMs). A counter belongs to its town's BDM.
- A counter is "dropping" if this month is under 70% of the average of its earlier billed months.
- Checklist content (blockers, help options, per-type wording) is my guess at what a distributor asks. It lives in `beat/checklist.py` so the business can replace it. Credit customers get a "collect" item; COD customers get a type-specific shelf or display item instead.
- There is no outstanding-balance data, so collection is an amount the BDM enters, not a target.

## What I left out, and why

- **Offline mode.** The real next step (BDMs lose signal), but a service worker and sync queue is a day of work on its own. Submissions are idempotent (`client_id`) so retrying is already safe.
- **Login.** You pick your name. Fine for a demo, not for production.
- **Never-billed counters (312).** They are left off the beat. Winning them over is a different job from running a beat.
- **Editing the outlet master, fixing wrong GPS pins from the field.**
- **Manager targets and alerts.** The manager page only reports. I would not add controls before knowing which numbers BDMs accept as fair.

## What I would do next

1. Make it work offline and install to the home screen.
2. Sit with two BDMs for a day. Cut or reword checklist items that get skipped.
3. Load real outstanding balances so "collect" has a number to chase.
4. Add a one-tap "wrong pin, move it here" so the map gets better as people use it.
5. After a month, check whether visits that ended in an order actually lifted billing, and tune the ranking weights against that.

## Layout

```
run.py              start the server
beat/clean.py       reading and cleaning the four CSVs
beat/model.py       counters, billing state, ranking, route
beat/geo.py         distances and check-in verification
beat/checklist.py   the five-item checklists by outlet type
beat/audit.py       what the existing visit log says
beat/store.py       SQLite for visits saved in the app
beat/server.py      HTTP API and static files
static/             index.html (BDM), manager.html
tests/              17 tests
```
