import datetime as dt
import json
import os
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer

from beat import checklist, clean
from beat.geo import haversine_m, verify
from beat.model import World
from beat.server import App, Handler


class Cleaning(unittest.TestCase):
    def test_dates_are_day_first(self):
        self.assertEqual(clean.parse_date("22/12/2024"), dt.date(2024, 12, 22))
        self.assertEqual(clean.parse_date("2026-05-04"), dt.date(2026, 5, 4))
        self.assertIsNone(clean.parse_date(""))

    def test_phones(self):
        self.assertEqual(clean.norm_phone("+91 62606 11554"), "6260611554")
        self.assertEqual(clean.norm_phone("917204082411"), "7204082411")
        self.assertEqual(clean.norm_phone("62215-26210"), "6221526210")
        self.assertIsNone(clean.norm_phone("0"))
        self.assertIsNone(clean.norm_phone(""))

    def test_credit_days(self):
        self.assertEqual(clean.credit_days("COD"), 0)
        self.assertEqual(clean.credit_days("30 days"), 30)
        self.assertEqual(clean.credit_days("45"), 45)
        self.assertIsNone(clean.credit_days(""))

    def test_town_variants_all_map(self):
        rows = clean.read_csv("data/outlets.csv")
        bad = {r["Town"] for r in rows if r["Town"].strip().lower() not in clean.TOWNS}
        self.assertEqual(bad, set())


class Geo(unittest.TestCase):
    T = {"name": "A", "lat": 9.9, "lon": 78.1}

    def test_verified(self):
        r = verify(9.9, 78.1, 10, self.T, [])
        self.assertEqual(r["status"], "verified")

    def test_shared_wall_is_not_claimed_as_verified(self):
        nb = {"id": "X", "name": "Next Door", "lat": 9.90001, "lon": 78.1}
        r = verify(9.9, 78.1, 10, self.T, [nb])
        self.assertEqual(r["status"], "verified_area")
        self.assertEqual(r["neighbours"], ["X"])

    def test_far_offers_nearby_shop(self):
        other = {"id": "Y", "name": "Other", "lat": 9.95, "lon": 78.1}
        r = verify(9.95, 78.1, 10, self.T, [other])
        self.assertEqual(r["status"], "far")
        self.assertEqual(r["alternatives"][0]["id"], "Y")

    def test_weak_and_missing(self):
        self.assertEqual(verify(9.9, 78.1, 500, self.T, [])["status"], "weak_signal")
        self.assertEqual(verify(None, None, None, self.T, [])["status"], "no_gps")
        self.assertEqual(verify(9.9, 78.1, 10, {"name": "n", "lat": None, "lon": None}, [])["status"], "no_pin")

    def test_haversine_sanity(self):
        self.assertAlmostEqual(haversine_m(0, 0, 0, 1) / 1000, 111.19, delta=0.5)


class Model(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = World(clean.load("data"))

    def test_twins_merge_and_sum(self):
        self.assertEqual(len(self.w.outlets), 820)
        self.assertEqual(len(self.w.sites), 800)
        self.assertEqual(self.w.site_of["OA0817"], "OA0305")
        s = self.w.sites["OA0305"]
        # billing for twins is added together
        raw = self.w.billing["OA0305"]
        self.assertEqual(sum(x["value"] for x in s["series"]), sum(v for _, v in raw.values()))

    def test_every_bdm_has_a_beat_of_at_most_eight_and_no_repeats(self):
        for b in self.w.bdms.values():
            route, _ = self.w.beat(b["territory"])
            self.assertLessEqual(len(route), 8)
            self.assertEqual(len({s["id"] for s in route}), len(route))
            self.assertTrue(all(s["territory"] == b["territory"] for s in route))

    def test_state_logic(self):
        st = World._state
        self.assertEqual(st([{"value": v} for v in (100, 100, 100, 100, 100, 0)])["state"], "lapsed")
        self.assertEqual(st([{"value": v} for v in (100, 100, 100, 100, 100, 50)])["state"], "dropping")
        self.assertEqual(st([{"value": v} for v in (100, 100, 100, 100, 100, 95)])["state"], "steady")
        self.assertEqual(st([{"value": 0}] * 6)["state"], "never")

    def test_visiting_moves_a_counter_down_the_list(self):
        b = self.w.bdms["BDM001"]["territory"]
        first = self.w.beat(b)[0][0]["id"]
        after = [s["id"] for s in self.w.beat(b, {first: self.w.as_of})[0]]
        self.assertNotIn(first, after[:1])

    def test_done_today_leaves_the_beat(self):
        b = self.w.bdms["BDM001"]["territory"]
        first = self.w.beat(b)[0][0]["id"]
        self.assertNotIn(first, [s["id"] for s in self.w.beat(b, done_today={first})[0]])

    def test_checklists_never_exceed_five(self):
        for t in ("General Trade", "Mobile Specialist", "Premium Reseller", "Multi-Yard", "Unknown"):
            for credit in (0, 30, None):
                self.assertLessEqual(len(checklist.build(t, credit, {})), 5)


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = tempfile.mktemp(suffix=".db")
        Handler.app = App(db_path=cls.db)
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        os.path.exists(cls.db) and os.remove(cls.db)

    def get(self, p):
        return json.load(urllib.request.urlopen(self.base + p))

    def post(self, p, b):
        req = urllib.request.Request(self.base + p, json.dumps(b).encode(), {"Content-Type": "application/json"})
        try:
            return json.load(urllib.request.urlopen(req))
        except urllib.error.HTTPError as e:
            return json.load(e)

    def test_full_flow(self):
        self.post("/api/reset", {})
        beat = self.get("/api/beat?bdm=BDM002")
        sid = beat["beat"][0]["id"]
        site = self.get(f"/api/site/{sid}?bdm=BDM002")
        self.assertLessEqual(len(site["checklist"]), 5)
        pos = site["demo"]["at_shop"]
        ci = self.post("/api/checkin", {"site_id": sid, **pos})
        self.assertIn(ci["status"], ("verified", "verified_area", "no_pin"))
        r = self.post("/api/visit", {"client_id": "abc", "bdm": "BDM002", "site_id": sid, "outcome": "met",
                                     "answers": {"order": 3}, **pos})
        self.assertIn("id", r)
        again = self.post("/api/visit", {"client_id": "abc", "bdm": "BDM002", "site_id": sid, "outcome": "met", **pos})
        self.assertEqual(r["id"], again["id"], "retried submit must not double-record")
        beat2 = self.get("/api/beat?bdm=BDM002")
        self.assertNotIn(sid, [c["id"] for c in beat2["beat"]])
        self.assertEqual([d["id"] for d in beat2["done"]], [sid])
        m = self.get("/api/manager")
        self.assertEqual(m["live_total"], 1)

    def test_bad_input(self):
        self.assertIn("error", self.post("/api/visit", {"bdm": "NOPE", "site_id": "OA0001", "outcome": "met"}))
        self.assertIn("error", self.post("/api/visit", {"bdm": "BDM001", "site_id": "OA0001", "outcome": "bogus"}))
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.get("/api/site/OA9999")
        self.assertEqual(e.exception.code, 404)
        with self.assertRaises(urllib.error.HTTPError):
            self.get("/../run.py")


if __name__ == "__main__":
    unittest.main()
