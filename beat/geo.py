"""Distance maths and check-in verification."""
import math

VERIFY_RADIUS_M = 100      # BDM must be within this of the shop's pin
WEAK_SIGNAL_M = 150        # GPS accuracy worse than this is not trusted
NEIGHBOUR_M = 100         # another shop this close can not be told apart from the target


def haversine_m(lat1, lon1, lat2, lon2):
    p = math.pi / 180
    a = (math.sin((lat2 - lat1) * p / 2) ** 2
         + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2)
    return 2 * 6371000 * math.asin(math.sqrt(a))


def verify(lat, lon, accuracy, target, others):
    """Judge a check-in.

    target: dict(name, lat, lon, source) of the site being visited. lat/lon None
            means the shop has no pin yet.
    others: list of dict(id, name, lat, lon) for every other site in the territory.

    Returns dict(status, distance_m, message, alternatives, neighbours).
    status is one of:
      verified       close to the shop and nothing else is next to it
      verified_area  close, but another shop is within NEIGHBOUR_M, so GPS cannot
                     say which door. Recorded honestly as area-level proof.
      far            not near the shop. alternatives lists shops that ARE nearby.
      weak_signal    GPS too imprecise to judge
      no_pin         shop has no coordinates; this position becomes its pin
      no_gps         phone gave no location
    """
    if lat is None or lon is None:
        return {"status": "no_gps", "distance_m": None, "alternatives": [], "neighbours": [],
                "message": "No location from the phone. Visit is saved as unverified."}
    if target["lat"] is None:
        return {"status": "no_pin", "distance_m": None, "alternatives": [], "neighbours": [],
                "message": "This shop has no location on file. Your position now will be saved as its pin."}
    accuracy = accuracy if accuracy is not None else 0
    d = haversine_m(lat, lon, target["lat"], target["lon"])
    if accuracy > WEAK_SIGNAL_M:
        return {"status": "weak_signal", "distance_m": round(d), "alternatives": [], "neighbours": [],
                "message": f"GPS is only accurate to {round(accuracy)} m. Step outside and try again, or continue unverified."}
    neighbours = [o for o in others if o["lat"] is not None and
                  haversine_m(target["lat"], target["lon"], o["lat"], o["lon"]) <= NEIGHBOUR_M]
    if d <= VERIFY_RADIUS_M:
        if neighbours:
            names = ", ".join(n["name"] for n in neighbours[:3])
            return {"status": "verified_area", "distance_m": round(d), "alternatives": [],
                    "neighbours": [n["id"] for n in neighbours],
                    "message": f"You are at the right spot, but {names} is right next door, so GPS cannot tell the doors apart."}
        return {"status": "verified", "distance_m": round(d), "alternatives": [], "neighbours": [],
                "message": f"Location confirmed ({round(d)} m from the shop)."}
    alts = sorted(
        ({"id": o["id"], "name": o["name"], "distance_m": round(haversine_m(lat, lon, o["lat"], o["lon"]))}
         for o in others if o["lat"] is not None
         and haversine_m(lat, lon, o["lat"], o["lon"]) <= VERIFY_RADIUS_M),
        key=lambda x: x["distance_m"])[:3]
    far_txt = f"{d/1000:.1f} km" if d >= 1000 else f"{round(d)} m"
    return {"status": "far", "distance_m": round(d), "alternatives": alts, "neighbours": [],
            "message": f"You are {far_txt} from this shop."
                       + (" You look to be at a different shop. Switch?" if alts else "")}
