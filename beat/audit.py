"""What the supplied visit log can and cannot tell the manager.

Everything here is computed from visit-log.csv joined to the master and billing.
These are *flags for a conversation*, not verdicts: the log is self-reported, so
a pattern that looks odd may have an innocent cause.
"""
from collections import defaultdict

TOP_SHARE = 0.80


def top_sites(world):
    tot = {sid: sum(x["value"] for x in s["series"]) for sid, s in world.sites.items()}
    ranked = sorted(tot.items(), key=lambda kv: -kv[1])
    grand = sum(tot.values()) or 1
    acc, top = 0, set()
    for sid, t in ranked:
        if t <= 0 or acc / grand >= TOP_SHARE:
            break
        top.add(sid)
        acc += t
    return top, tot


def log_audit(world):
    top, tot = top_sites(world)
    per = defaultdict(lambda: defaultdict(int))
    day_counts = defaultdict(int)
    slots = defaultdict(int)
    for v in world.visits:
        b = v["bdm"]
        sid = world.site_of.get(v["outlet"])
        site = world.sites.get(sid)
        p = per[b]
        p["visits"] += 1
        if site and site["territory"] != world.bdms[b]["territory"]:
            p["out_of_territory"] += 1
        if site and tot[sid] == 0:
            p["no_billing_6m"] += 1
        if site and sid in top:
            p["top_site"] += 1
        if v["duration"]:
            p["minutes"] += v["duration"]
            if sid in top:
                p["minutes_top"] += v["duration"]
        if v["clock"] is not None and (v["clock"] < 8 * 60 or v["clock"] >= 20 * 60):
            p["odd_hours"] += 1
        if v["remarks"] == "shop closed" and (v["duration"] or 0) >= 20:
            p["closed_but_long"] += 1
        if v["date"]:
            day_counts[(b, v["date"])] += 1
            if v["clock"] is not None:
                slots[(b, v["date"], v["clock"])] += 1
    for (b, _), n in day_counts.items():
        if n >= 15:
            per[b]["days_15plus"] += 1
    for (b, _, _), n in slots.items():
        if n > 1:
            per[b]["same_minute"] += n
    rows = []
    for b, info in world.bdms.items():
        p = per[b]
        n = p["visits"] or 1
        rows.append({
            "bdm": b, "name": info["name"], "territory": info["territory"], "visits": p["visits"],
            "pct_top": round(100 * p["top_site"] / n), "pct_no_billing": round(100 * p["no_billing_6m"] / n),
            "pct_out_of_territory": round(100 * p["out_of_territory"] / n),
            "minutes_top_pct": round(100 * p["minutes_top"] / p["minutes"]) if p["minutes"] else None,
            "odd_hours": p["odd_hours"], "closed_but_long": p["closed_but_long"],
            "days_15plus": p["days_15plus"], "same_minute": p["same_minute"],
        })
    allv = sum(r["visits"] for r in rows) or 1
    sites_in_top = len(top)
    return {
        "rows": rows,
        "totals": {
            "visits": allv, "sites": len(world.sites), "top_sites": sites_in_top,
            "pct_visits_to_top": round(100 * sum(r["visits"] * r["pct_top"] for r in rows) / allv / 100),
            "pct_visits_no_billing": round(sum(r["visits"] * r["pct_no_billing"] for r in rows) / allv),
            "pct_out_of_territory": round(sum(r["visits"] * r["pct_out_of_territory"] for r in rows) / allv),
            "sites_no_billing": sum(1 for s in world.sites.values() if tot[s["id"]] == 0),
            "odd_hours": sum(r["odd_hours"] for r in rows),
            "closed_but_long": sum(r["closed_but_long"] for r in rows),
            "same_minute": sum(r["same_minute"] for r in rows),
            "days_15plus": sum(r["days_15plus"] for r in rows),
        },
    }
