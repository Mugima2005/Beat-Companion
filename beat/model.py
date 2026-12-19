"""Sites, billing state, and the ranked beat.

A *site* is one physical counter. Outlet codes that share identical GPS, the same
owner and the same name (ignoring case, spacing and a trailing "Branch") are
treated as one site, because in the supplied data billing and visits for those
twins are split between two codes and neither alone tells the story.
"""
import datetime as dt

from .geo import haversine_m

DROP_THRESHOLD = 0.70      # this month below 70% of usual = "dropping"
BEAT_SIZE = 8
FULL_RECENCY_DAYS = 21     # visited this long ago (or more) = full priority again


def month_end(m):
    y, mo = int(m[:4]), int(m[5:7])
    return dt.date(y + (mo == 12), mo % 12 + 1, 1) - dt.timedelta(days=1)


class World:
    """Everything read-only the app needs, built once at start-up."""

    def __init__(self, data):
        from .clean import name_key
        self.bdms = data["bdms"]
        self.outlets = data["outlets"]
        self.visits = data["visits"]
        months = sorted({m for b in data["billing"].values() for m in b})
        self.months = months
        self.this_month, self.last_month = months[-1], months[-2]

        # "as of" = the day after the last thing in the data, so the demo is
        # coherent whatever the real calendar says.
        last_visit = max(v["date"] for v in self.visits if v["date"])
        self.as_of = max(last_visit, month_end(self.this_month)) + dt.timedelta(days=1)

        # --- twin detection -> sites
        groups = {}
        for o in self.outlets.values():
            if o["lat"] is None:
                key = ("solo", o["code"])
            else:
                key = (round(o["lat"], 6), round(o["lon"], 6),
                       name_key(o["name"]), o["owner"].lower())
            groups.setdefault(key, []).append(o["code"])
        self.site_of, self.sites = {}, {}
        for codes in groups.values():
            codes.sort()
            sid = codes[0]
            for c in codes:
                self.site_of[c] = sid
            first = self.outlets[sid]
            self.sites[sid] = {"id": sid, "codes": codes, "name": first["name"],
                               "type": first["type"], "territory": first["territory"],
                               "owner": first["owner"], "lat": first["lat"],
                               "lon": first["lon"]}
        # --- billing per site (sum over twins) and per code
        self.billing = data["billing"]
        for s in self.sites.values():
            s["series"] = []
            for m in months:
                u = v = 0
                for c in s["codes"]:
                    cu, cv = self.billing.get(c, {}).get(m, (0, 0))
                    u, v = u + cu, v + cv
                s["series"].append({"month": m, "units": u, "value": v})
            s["bill_total_by_code"] = {c: sum(x[1] for x in self.billing.get(c, {}).values())
                                       for c in s["codes"]}
            s["order_code"] = max(s["codes"], key=lambda c: (s["bill_total_by_code"][c], -s["codes"].index(c)))
            s.update(self._state(s["series"]))
        # --- visit history per site from the supplied log
        self.log_by_site = {}
        for v in sorted(self.visits, key=lambda v: (v["date"] or dt.date.min, v["clock"] or 0)):
            sid = self.site_of.get(v["outlet"])
            if sid:
                self.log_by_site.setdefault(sid, []).append(v)

    # ------------------------------------------------------------------ state
    @staticmethod
    def _state(series):
        vals = [x["value"] for x in series]
        last, prev = vals[-1], vals[-2]
        earlier = [v for v in vals[:-1] if v > 0]
        baseline = sum(earlier) / len(earlier) if earlier else 0
        if not any(vals):
            return dict(state="never", baseline=0, last_value=0, prev_value=prev,
                        months_silent=len(vals), drop_pct=None, at_stake=0)
        if last == 0:
            silent = 0
            for v in reversed(vals):
                if v == 0:
                    silent += 1
                else:
                    break
            return dict(state="lapsed", baseline=baseline, last_value=0, prev_value=prev,
                        months_silent=silent, drop_pct=1.0, at_stake=baseline)
        if earlier and last < DROP_THRESHOLD * baseline:
            return dict(state="dropping", baseline=baseline, last_value=last, prev_value=prev,
                        months_silent=0, drop_pct=1 - last / baseline, at_stake=baseline - last)
        return dict(state="steady", baseline=baseline or last, last_value=last, prev_value=prev,
                    months_silent=0, drop_pct=None, at_stake=0)

    # ---------------------------------------------------------------- scoring
    @staticmethod
    def urgency(s):
        st = s["state"]
        if st == "lapsed":
            return {1: 1.0, 2: 0.85, 3: 0.65}.get(s["months_silent"], 0.45)
        if st == "dropping":
            return 0.5 + 0.5 * min(1.0, s["drop_pct"])
        if st == "steady":
            return 0.2
        return 0.0

    def last_visit(self, sid, app_visits=()):
        dates = [v["date"] for v in self.log_by_site.get(sid, []) if v["date"]]
        dates += [d for d in app_visits]
        return max(dates) if dates else None

    def rank(self, territory, app_last=None, done_today=frozenset()):
        """All sites in a territory with a score, best first."""
        app_last = app_last or {}
        out = []
        for s in self.sites.values():
            if s["territory"] != territory:
                continue
            lv = self.last_visit(s["id"], [app_last[s["id"]]] if s["id"] in app_last else [])
            days = (self.as_of - lv).days if lv else None
            days = max(days, 0) if days is not None else None
            # Visited yesterday -> ~25% of full priority; 21+ days ago (or never) -> 100%.
            rec = 1.0 if days is None else min(1.0, 0.25 + 0.75 * days / FULL_RECENCY_DAYS)
            score = s["baseline"] * self.urgency(s) * rec
            out.append({**s, "days_since_visit": days, "score": score,
                        "done_today": s["id"] in done_today,
                        "reasons": self.reasons(s, days)})
        out.sort(key=lambda x: -x["score"])
        return out

    def reasons(self, s, days):
        r = []
        mm = lambda m: dt.date(int(m[:4]), int(m[5:7]), 1).strftime("%b")
        if s["state"] == "lapsed":
            if s["months_silent"] == 1:
                r.append(f"Billed {inr(s['prev_value'])} in {mm(self.last_month)}, nothing in {mm(self.this_month)}")
            else:
                r.append(f"No billing for {s['months_silent']} months (used to bill ~{inr(s['baseline'])}/mo)")
        elif s["state"] == "dropping":
            r.append(f"Down {round(s['drop_pct']*100)}% vs usual ({inr(s['last_value'])} vs ~{inr(s['baseline'])})")
        elif s["state"] == "steady":
            r.append(f"Steady at ~{inr(s['last_value'])}/mo")
        else:
            r.append("No billing in 6 months")
        if days is None:
            r.append("Never visited in the 3-month log")
        elif days >= 14:
            r.append(f"Not visited in {days} days")
        else:
            r.append(f"Visited {days} day{'s' if days != 1 else ''} ago")
        return r

    def beat(self, territory, app_last=None, done_today=frozenset(), n=BEAT_SIZE, start=None):
        """Top-n by score that are not done today, then ordered into a walkable
        route (nearest neighbour). Sites with no GPS go last."""
        ranked = [s for s in self.rank(territory, app_last, done_today) if s["score"] > 0]
        pick = [s for s in ranked if not s["done_today"]][:n]
        with_gps = [s for s in pick if s["lat"] is not None]
        without = [s for s in pick if s["lat"] is None]
        route, cur = [], None
        if with_gps:
            if start:
                cur = min(with_gps, key=lambda s: haversine_m(start[0], start[1], s["lat"], s["lon"]))
            else:
                cur = with_gps[0]
            todo = [s for s in with_gps if s is not cur]
            route.append({**cur, "leg_km": None})
            while todo:
                nxt = min(todo, key=lambda s: haversine_m(cur["lat"], cur["lon"], s["lat"], s["lon"]))
                km = haversine_m(cur["lat"], cur["lon"], nxt["lat"], nxt["lon"]) / 1000
                route.append({**nxt, "leg_km": round(km, 1)})
                todo.remove(nxt)
                cur = nxt
        route += [{**s, "leg_km": None} for s in without]
        done = [s for s in ranked if s["done_today"]][:n]
        return route, done


def inr(v):
    """Indian digit grouping shorthand: 6.8L, 1.4Cr, 45K."""
    v = float(v)
    if v >= 1e7:
        return f"₹{v/1e7:.1f}Cr"
    if v >= 1e5:
        return f"₹{v/1e5:.1f}L"
    if v >= 1e3:
        return f"₹{v/1e3:.0f}K"
    return f"₹{v:.0f}"
