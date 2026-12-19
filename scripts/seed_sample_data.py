"""Adds SAMPLE (made-up) leak reports around Colombo so the dashboard, heatmap and hotspots have
something to show in a demo.   Run from the project folder:   python scripts/seed_sample_data.py
The reports go through the real API, so duplicates, priority and the ML suggestion all work as normal.
"""
import io
import os
import random
import sys

os.environ.setdefault("WATERLEAK_OFFLINE", "1")  # no OpenStreetMap calls for fake data
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from app.main import app  # noqa: E402

PLACES = [  # (lat, lon, type, severity, road, nearby)
    (6.9147, 79.8530, "burst pipe", 90, "main", "hospital"),    # near Colombo National Hospital
    (6.9149, 79.8532, "burst pipe", 90, "main", "hospital"),    # same leak, ~25 m away -> merged
    (6.9149, 79.8540, "small leak", 55, "main", "hospital"),
    (6.9022, 79.8612, "small leak", 25, "side", "school"),
    (6.8925, 79.8565, "overflow", 55, "main", "none"),
    (6.9271, 79.8612, "small leak", 55, "main", "none"),
    (6.9350, 79.8500, "stagnant water", 25, "side", "none"),
    (6.8790, 79.8650, "burst pipe", 90, "side", "school"),
    (6.9400, 79.8780, "small leak", 25, "side", "none"),
    (6.8700, 79.8800, "overflow", 55, "side", "none"),
    (6.9105, 79.8790, "small leak", 55, "main", "school"),
    (6.9108, 79.8795, "stagnant water", 25, "side", "school"),
]


def photo(seed):
    rnd = random.Random(seed)
    img = Image.new("RGB", (320, 240), (rnd.randint(80, 200),) * 3)
    d = ImageDraw.Draw(img)
    for _ in range(6):
        x, y = rnd.randint(0, 300), rnd.randint(0, 220)
        d.ellipse([x, y, x + rnd.randint(20, 90), y + rnd.randint(20, 60)], fill=(30, 90, rnd.randint(120, 220)))
    out = io.BytesIO()
    img.save(out, "JPEG")
    return out.getvalue()


def main():
    client = TestClient(app)
    for n, (lat, lon, kind, sev, road, near) in enumerate(PLACES):
        r = client.post("/api/reports", files={"photo": ("sample.jpg", photo(n), "image/jpeg")},
                        data={"lat": lat, "lon": lon, "accuracy_m": 12, "leak_type": kind, "severity": sev,
                              "road_type": road, "sensitive": near, "description": "SAMPLE DATA - demo report",
                              "contact": "demo@example.com" if n % 3 == 0 else ""})
        d = r.json()
        print(d.get("tracking_id"), "merged" if d.get("merged") else "new", kind)
    print("Sample data added.")


if __name__ == "__main__":
    main()
