"""SQLite store for visits recorded in the app. One file, no server."""
import contextlib
import json
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS visit (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  client_id     TEXT UNIQUE,            -- lets a retried submit be idempotent
  bdm           TEXT NOT NULL,
  site_id       TEXT NOT NULL,
  outlet_code   TEXT NOT NULL,          -- code the order was booked against
  started_at    TEXT NOT NULL,          -- ISO, server clock
  ended_at      TEXT,
  visit_date    TEXT NOT NULL,          -- YYYY-MM-DD in the app's 'today'
  lat           REAL, lon REAL, accuracy REAL,
  verify_status TEXT NOT NULL,
  distance_m    INTEGER,
  outcome       TEXT,                   -- met | closed | owner_away | skipped
  answers       TEXT,                   -- JSON of checklist answers
  note          TEXT,
  next_visit    TEXT
);
CREATE INDEX IF NOT EXISTS ix_visit_bdm_date ON visit(bdm, visit_date);
CREATE INDEX IF NOT EXISTS ix_visit_site ON visit(site_id);
"""


class Store:
    def __init__(self, path):
        self.path = str(path)
        self.lock = threading.Lock()
        with self._conn() as c:
            c.executescript(SCHEMA)

    @contextlib.contextmanager
    def _conn(self):
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        try:
            with c:            # commit or roll back
                yield c
        finally:
            c.close()

    def add_visit(self, v):
        with self.lock, self._conn() as c:
            if v.get("client_id"):
                row = c.execute("SELECT id FROM visit WHERE client_id=?", (v["client_id"],)).fetchone()
                if row:
                    return row["id"]
            cur = c.execute(
                """INSERT INTO visit(client_id,bdm,site_id,outlet_code,started_at,ended_at,visit_date,
                   lat,lon,accuracy,verify_status,distance_m,outcome,answers,note,next_visit)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (v.get("client_id"), v["bdm"], v["site_id"], v["outlet_code"], v["started_at"],
                 v.get("ended_at"), v["visit_date"], v.get("lat"), v.get("lon"), v.get("accuracy"),
                 v["verify_status"], v.get("distance_m"), v.get("outcome"),
                 json.dumps(v.get("answers") or {}), v.get("note"), v.get("next_visit")))
            return cur.lastrowid

    def rows(self, where="1=1", args=()):
        with self._conn() as c:
            out = [dict(r) for r in c.execute(f"SELECT * FROM visit WHERE {where} ORDER BY id", args)]
        for r in out:
            r["answers"] = json.loads(r["answers"] or "{}")
        return out

    def last_visit_dates(self, bdm=None):
        q, a = "SELECT site_id, MAX(visit_date) d FROM visit WHERE outcome IN ('met','owner_away','closed')", ()
        if bdm:
            q, a = q + " AND bdm=?", (bdm,)
        with self._conn() as c:
            return {r["site_id"]: r["d"] for r in c.execute(q + " GROUP BY site_id", a)}

    def reset(self):
        with self.lock, self._conn() as c:
            c.execute("DELETE FROM visit")
