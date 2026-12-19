"""HTTP server. Standard library only, so setup is `python3 run.py`."""
import datetime as dt
import json
import mimetypes
import os
import re
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import audit, checklist
from .clean import load
from .geo import NEIGHBOUR_M, haversine_m, verify
from .model import World, inr
from .store import Store

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
OUTCOMES = {"met", "closed", "owner_away", "skipped"}


class App:
    def __init__(self, data_dir=None, db_path=None):
        self.world = World(load(data_dir or ROOT / "data"))
        self.store = Store(db_path or ROOT / "beat.db")
        self.today = self.world.as_of   # see README: the data ends 31 Jul 2026

    # ------------------------------------------------------------- helpers
    def app_last(self, bdm=None):
        return {k: dt.date.fromisoformat(v) for k, v in self.store.last_visit_dates(bdm).items() if v}

    def done_today(self, bdm):
        rows = self.store.rows("bdm=? AND visit_date=?", (bdm, self.today.isoformat()))
        return {r["site_id"] for r in rows}

    def card(self, s):
        return {"id": s["id"], "name": s["name"], "type": s["type"], "owner": s["owner"],
                "state": s["state"], "reasons": s["reasons"], "leg_km": s.get("leg_km"),
                "has_gps": s["lat"] is not None, "twins": len(s["codes"]) > 1,
                "at_stake": round(s["at_stake"]), "at_stake_text": inr(s["at_stake"]) if s["at_stake"] else None}

    # ---------------------------------------------------------------- API
    def bdm_list(self):
        return [{"code": b["code"], "name": b["name"], "territory": b["territory"]}
                for b in self.world.bdms.values()]

    def beat(self, bdm, start=None):
        b = self.world.bdms.get(bdm)
        if not b:
            return None
        route, done = self.world.beat(b["territory"], self.app_last(bdm), self.done_today(bdm), start=start)
        # for done-today list we want the cards with outcome
        done_rows = {r["site_id"]: r for r in self.store.rows("bdm=? AND visit_date=?", (bdm, self.today.isoformat()))}
        done_cards = []
        for sid, r in done_rows.items():
            s = self.world.sites[sid]
            done_cards.append({"id": sid, "name": s["name"], "outcome": r["outcome"],
                               "verify_status": r["verify_status"], "type": s["type"]})
        sites_here = [s for s in self.world.sites.values() if s["territory"] == b["territory"]]
        return {
            "bdm": {"code": b["code"], "name": b["name"], "territory": b["territory"]},
            "today": self.today.isoformat(),
            "beat": [self.card(s) for s in route],
            "done": done_cards,
            "territory_summary": {
                "sites": len(sites_here),
                "lapsed": sum(1 for s in sites_here if s["state"] == "lapsed"),
                "dropping": sum(1 for s in sites_here if s["state"] == "dropping"),
                "at_stake_text": inr(sum(s["at_stake"] for s in sites_here)),
            },
        }

    def site(self, sid, bdm):
        s = self.world.sites.get(sid)
        if not s:
            return None
        ser = s["series"]
        lv = self.world.last_visit(sid, [d for k, d in self.app_last().items() if k == sid])
        s = {**s, "reasons": self.world.reasons(s, max((self.today - lv).days, 0) if lv else None)}
        snap = {
            "series": [{"month": x["month"], "units": x["units"], "value": x["value"]} for x in ser],
            "this_month": ser[-1], "last_month": ser[-2], "baseline": round(s["baseline"]),
            "state": s["state"], "reasons": s["reasons"],
        }
        o = self.world.outlets[s["order_code"]]
        credit = max((self.world.outlets[c]["credit_days"] or 0) for c in s["codes"])
        history = [{"date": v["date"].isoformat() if v["date"] else None, "purpose": v["purpose"],
                    "remarks": v["remarks"], "bdm": v["bdm"]}
                   for v in reversed(self.world.log_by_site.get(sid, [])[-5:])]
        for r in reversed(self.store.rows("site_id=?", (sid,))[-3:]):
            history.insert(0, {"date": r["visit_date"], "purpose": "In-app visit", "remarks": r["note"] or r["outcome"] or "",
                               "bdm": r["bdm"]})
        neighbours = [n for n in self._neighbours(s)]
        # phone: first valid among twins
        phone = next((self.world.outlets[c]["phone"] for c in s["codes"] if self.world.outlets[c]["phone"]), None)
        return {
            "id": sid, "name": s["name"], "type": s["type"], "owner": s["owner"], "phone": phone,
            "credit_days": credit, "has_gps": s["lat"] is not None,
            "codes": s["codes"], "order_code": s["order_code"],
            "twins": len(s["codes"]) > 1, "neighbours": neighbours,
            "snapshot": snap, "checklist": checklist.build(s["type"], credit, snap),
            "history": history[:6], "demo": self._demo_points(s),
        }

    def _demo_points(self, s):
        """Simulated phone positions so the check-in can be demonstrated away
        from the shop. Only used when the UI's demo switch is on."""
        mates = [o for o in self.world.sites.values()
                 if o["territory"] == s["territory"] and o["id"] != s["id"] and o["lat"] is not None]
        pin = (s["lat"], s["lon"]) if s["lat"] is not None else \
            ((mates[0]["lat"], mates[0]["lon"]) if mates else None)
        if not pin:
            return None
        far = [o for o in mates if s["lat"] is None or haversine_m(s["lat"], s["lon"], o["lat"], o["lon"]) > 150]
        if s["lat"] is not None:
            far.sort(key=lambda o: haversine_m(s["lat"], s["lon"], o["lat"], o["lon"]))
        other = far[0] if far else None
        return {"at_shop": {"lat": pin[0], "lon": pin[1], "accuracy": 12},
                "elsewhere": ({"lat": other["lat"], "lon": other["lon"], "accuracy": 12,
                               "label": other["name"]} if other else None)}

    def _neighbours(self, s):
        if s["lat"] is None:
            return []
        out = []
        for o in self.world.sites.values():
            if o["id"] != s["id"] and o["lat"] is not None and o["territory"] == s["territory"]:
                d = haversine_m(s["lat"], s["lon"], o["lat"], o["lon"])
                if d <= NEIGHBOUR_M:
                    out.append({"id": o["id"], "name": o["name"], "distance_m": round(d)})
        return out

    def checkin(self, body):
        s = self.world.sites.get(body.get("site_id"))
        if not s:
            return None
        others = [{"id": o["id"], "name": o["name"], "lat": o["lat"], "lon": o["lon"]}
                  for o in self.world.sites.values()
                  if o["territory"] == s["territory"] and o["id"] != s["id"]]
        return verify(body.get("lat"), body.get("lon"), body.get("accuracy"),
                      {"name": s["name"], "lat": s["lat"], "lon": s["lon"]}, others)

    def save_visit(self, body):
        bdm, sid = body.get("bdm"), body.get("site_id")
        s = self.world.sites.get(sid)
        if bdm not in self.world.bdms or not s:
            return None, "unknown bdm or site"
        outcome = body.get("outcome")
        if outcome not in OUTCOMES:
            return None, "outcome must be one of " + ", ".join(sorted(OUTCOMES))
        ver = self.checkin(body) if body.get("lat") is not None else \
            {"status": "no_gps", "distance_m": None}
        # a shop without a pin gets one from a trusted first check-in
        if ver["status"] == "no_pin" and body.get("accuracy", 999) <= 50:
            s["lat"], s["lon"] = body["lat"], body["lon"]
        now = dt.datetime.now().isoformat(timespec="seconds")
        rid = self.store.add_visit({
            "client_id": body.get("client_id") or uuid.uuid4().hex, "bdm": bdm, "site_id": sid,
            "outlet_code": s["order_code"], "started_at": body.get("started_at") or now, "ended_at": now,
            "visit_date": self.today.isoformat(), "lat": body.get("lat"), "lon": body.get("lon"),
            "accuracy": body.get("accuracy"), "verify_status": ver["status"], "distance_m": ver.get("distance_m"),
            "outcome": outcome, "answers": body.get("answers"), "note": (body.get("note") or "")[:500],
            "next_visit": body.get("next_visit")})
        return {"id": rid, "verify_status": ver["status"]}, None

    def manager(self):
        a = audit.log_audit(self.world)
        rows = self.store.rows()
        by = {}
        for r in rows:
            d = by.setdefault(r["bdm"], {"visits": 0, "met": 0, "verified": 0, "area": 0, "orders": 0, "collected": 0})
            d["visits"] += 1
            d["met"] += r["outcome"] == "met"
            d["verified"] += r["verify_status"] == "verified"
            d["area"] += r["verify_status"] == "verified_area"
            d["orders"] += int(r["answers"].get("order") or 0)
            d["collected"] += int(r["answers"].get("collect") or 0)
        live = [{"bdm": b, "name": self.world.bdms[b]["name"], **d} for b, d in by.items()]
        return {"audit": a, "live": live, "live_total": len(rows), "as_of": self.today.isoformat()}


class Handler(BaseHTTPRequestHandler):
    app: App = None
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, payload, ctype="application/json"):
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 100_000:
            return None
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return None

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        a = self.app
        try:
            if u.path == "/api/bdms":
                return self._send(200, a.bdm_list())
            if u.path == "/api/beat":
                start = (float(q["lat"]), float(q["lon"])) if "lat" in q and "lon" in q else None
                r = a.beat(q.get("bdm", ""), start)
                return self._send(200 if r else 404, r or {"error": "unknown bdm"})
            m = re.fullmatch(r"/api/site/(OA\d+)", u.path)
            if m:
                r = a.site(m.group(1), q.get("bdm"))
                return self._send(200 if r else 404, r or {"error": "unknown site"})
            if u.path == "/api/manager":
                return self._send(200, a.manager())
            return self._static(u.path)
        except ValueError:
            return self._send(400, {"error": "bad request"})
        except Exception as e:  # never drop the connection on a bug
            return self._send(500, {"error": f"server error: {type(e).__name__}"})

    def do_POST(self):
        try:
            return self._post()
        except Exception as e:
            return self._send(500, {"error": f"server error: {type(e).__name__}"})

    def _post(self):
        body = self._json_body()
        if body is None:
            return self._send(400, {"error": "invalid JSON"})
        if self.path == "/api/checkin":
            r = self.app.checkin(body)
            return self._send(200 if r else 404, r or {"error": "unknown site"})
        if self.path == "/api/visit":
            r, err = self.app.save_visit(body)
            return self._send(200 if r else 400, r or {"error": err})
        if self.path == "/api/reset":
            self.app.store.reset()
            return self._send(200, {"ok": True})
        return self._send(404, {"error": "not found"})

    def _static(self, path):
        if path in ("/", ""):
            path = "/index.html"
        elif path == "/manager":
            path = "/manager.html"
        f = (STATIC / path.lstrip("/")).resolve()
        if STATIC.resolve() not in f.parents or not f.is_file():
            return self._send(404, {"error": "not found"})
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        return self._send(200, f.read_bytes(), ctype)


def serve(port=8000, host=None):
    host = host or os.environ.get("HOST", "127.0.0.1")
    Handler.app = App()
    srv = ThreadingHTTPServer((host, port), Handler)
    print(f"Beat Companion running: http://localhost:{port}  (manager view: /manager)")
    srv.serve_forever()
