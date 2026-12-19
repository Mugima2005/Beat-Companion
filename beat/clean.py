"""Loading and cleaning the four CSVs.

Every rule here exists because of something observed in the supplied data.
Nothing is silently dropped: rows that cannot be repaired keep a None field
and the app shows "unknown" instead of guessing.
"""
import csv
import datetime as dt
import re
from pathlib import Path

# Raw spellings seen in outlets.csv -> canonical territory (matches bdms.csv).
TOWNS = {
    "karur": "Karur", "vellore": "Vellore", "trichy": "Trichy",
    "tiruchirappalli": "Trichy", "tirunelveli": "Tirunelveli",
    "nellai": "Tirunelveli", "erode": "Erode", "coimbatore": "Coimbatore",
    "cbe": "Coimbatore", "salem": "Salem", "dindigul": "Dindigul",
    "thanjavur": "Thanjavur", "tanjore": "Thanjavur", "tiruppur": "Tirupur",
    "tirupur": "Tirupur", "chennai": "Chennai", "madras": "Chennai",
    "madurai": "Madurai", "mdu": "Madurai",
}

# Rough bounding box of Tamil Nadu; anything outside is treated as bad GPS.
TN_BOX = (7.9, 13.7, 76.1, 80.5)

PURPOSES = {
    "routine": "Routine visit", "routine visit": "Routine visit",
    "followup": "Follow up", "follow up": "Follow up",
    "collection": "Collection", "order": "Order", "complaint": "Complaint",
    "stock check": "Stock check", "new onboarding": "New onboarding",
}


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def clean_text(s):
    return re.sub(r"\s+", " ", s or "").strip()


def name_key(s):
    """Comparison key for outlet names: case, spacing, punctuation and a
    trailing 'Branch' are ignored."""
    s = clean_text(s).lower().replace("- branch", "").replace("branch", "")
    return re.sub(r"[^a-z0-9]", "", s)


def parse_date(s):
    """The files mix YYYY-MM-DD and DD/MM/YYYY. 22/12/2024 appears, so the
    slash format is day-first. A value like 04/05/2026 is read as 4 May."""
    s = (s or "").strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def norm_phone(s):
    d = re.sub(r"\D", "", s or "")
    if len(d) == 12 and d.startswith("91"):
        d = d[2:]
    if len(d) == 11 and d.startswith("0"):
        d = d[1:]
    if len(d) == 10 and d[0] in "6789" and len(set(d)) > 1:
        return d
    return None


def credit_days(s):
    s = (s or "").strip().lower()
    if not s:
        return None
    if s == "cod":
        return 0
    m = re.match(r"(\d+)", s)
    return int(m.group(1)) if m else None


def to_float(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def parse_clock(s):
    m = re.match(r"^(\d{1,2}):(\d{2})$", (s or "").strip())
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    return h * 60 + mi if h < 24 and mi < 60 else None


def load(data_dir):
    data_dir = Path(data_dir)

    bdms = {}
    for r in read_csv(data_dir / "bdms.csv"):
        bdms[r["BDM Code"]] = {
            "code": r["BDM Code"], "name": clean_text(r["Name"]),
            "territory": clean_text(r["Territory"]),
            "phone": norm_phone(r["Phone"]),
        }

    outlets = {}
    for r in read_csv(data_dir / "outlets.csv"):
        lat, lon = to_float(r["Latitude"]), to_float(r["Longitude"])
        if lat is not None and lon is not None and not (
                TN_BOX[0] <= lat <= TN_BOX[1] and TN_BOX[2] <= lon <= TN_BOX[3]):
            lat = lon = None
        if lat is None or lon is None:
            lat = lon = None
        outlets[r["Outlet Code"]] = {
            "code": r["Outlet Code"], "name": clean_text(r["Outlet Name"]),
            "type": clean_text(r["Type"]) or "General Trade",
            "territory": TOWNS.get(clean_text(r["Town"]).lower()),
            "owner": clean_text(r["Owner Name"]),
            "phone": norm_phone(r["Phone"]),
            "onboarded": parse_date(r["Onboarded"]),
            "credit_days": credit_days(r["Credit Days"]),
            "lat": lat, "lon": lon,
            "status_raw": clean_text(r["Status"]).lower() or "unknown",
        }

    billing = {}  # code -> {month: (units, value)}
    for r in read_csv(data_dir / "billing-monthly.csv"):
        billing.setdefault(r["Outlet Code"], {})[r["Month"]] = (
            int(r["Units"]), int(r["Value"]))

    visits = []
    for r in read_csv(data_dir / "visit-log.csv"):
        d = parse_date(r["Visit Date"])
        dur = r["Duration (mins)"].strip()
        visits.append({
            "id": r["Visit ID"], "bdm": r["BDM Code"], "outlet": r["Outlet Code"],
            "outlet_name_logged": clean_text(r["Outlet Name"]),
            "date": d, "clock": parse_clock(r["Check In"]),
            "duration": int(dur) if dur.isdigit() else None,
            "purpose": PURPOSES.get(clean_text(r["Purpose"]).lower(), "Unspecified"),
            "remarks": clean_text(r["Remarks"]),
        })

    return {"bdms": bdms, "outlets": outlets, "billing": billing, "visits": visits}
