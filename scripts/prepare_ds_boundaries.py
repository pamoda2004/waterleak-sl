"""Prepare the Sri Lanka DS division (Divisional Secretariat) boundary file for the app.

Without this file the app only knows the nearest DISTRICT. With it, every report also gets
its exact DS DIVISION (e.g. "Colombo" -> "Thimbirigasyaya").

1. Download "Sri Lanka - Subnational Administrative Boundaries" from HDX:
       https://data.humdata.org/dataset/cod-ab-lka
   Take the GeoJSON or the Shapefile (SHP) zip.  (Shapefile needs:  pip install pyshp)
2. Run (from the project folder):
       python scripts/prepare_ds_boundaries.py  "C:\\Users\\you\\Downloads\\lka_admbnda_..._SHP.zip"
   Add  --update-incidents  to also fill the DS division of reports that are already saved.
3. Restart the server. It prints "[geo] DS division boundaries loaded: ... areas".

The result is written to data/lka_ds_divisions.geojson (the data folder is not put into Git,
so every team member runs this script once on their own computer).
"""
import json
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

OUTPUT = ROOT / "data" / "lka_ds_divisions.geojson"


def find_level3_file(folder):
    """In an unzipped HDX download, find the admin level 3 (DS division) file."""
    candidates = []
    for path in Path(folder).rglob("*"):
        name = path.name.lower()
        if path.suffix.lower() in (".geojson", ".json", ".shp") and ("adm3" in name or "admin3" in name):
            candidates.append(path)
    if not candidates:
        sys.exit("Could not find an 'adm3' GeoJSON or .shp file inside the zip.")
    candidates.sort(key=lambda p: 0 if p.suffix.lower() != ".shp" else 1)   # GeoJSON first
    return candidates[0]


def read_features(path):
    """Read GeoJSON features from a .geojson / .json file or a .shp shapefile."""
    if path.suffix.lower() == ".shp":
        try:
            import shapefile   # pip install pyshp
        except ImportError:
            sys.exit("Reading a Shapefile needs pyshp:  pip install pyshp")
        reader = shapefile.Reader(str(path))
        features = []
        for shape_record in reader.shapeRecords():
            features.append({"type": "Feature",
                             "properties": shape_record.record.as_dict(),
                             "geometry": shape_record.shape.__geo_interface__})
        return features
    return json.loads(path.read_text(encoding="utf-8"))["features"]


def round_ring(ring):
    """Round to 5 decimals (about 1 m) and drop repeated points - makes the file much smaller."""
    result = []
    for point in ring:
        rounded = [round(point[0], 5), round(point[1], 5)]
        if not result or result[-1] != rounded:
            result.append(rounded)
    return result


def simplify(feature):
    from app.geo import property_value
    geometry = feature["geometry"]
    if geometry["type"] == "Polygon":
        coordinates = [[round_ring(ring) for ring in geometry["coordinates"]]]
    else:
        coordinates = [[round_ring(ring) for ring in polygon] for polygon in geometry["coordinates"]]
    properties = feature.get("properties") or {}
    return {"type": "Feature",
            "properties": {"district": property_value(properties, "ADM2_EN", "adm2_name").replace(" District", ""),
                           "ds_division": property_value(properties, "ADM3_EN", "adm3_name")},
            "geometry": {"type": "MultiPolygon", "coordinates": coordinates}}


def update_saved_incidents():
    """Fill district + DS division again for incidents that are already in the database."""
    from app import geo
    from app.database import DB, init_schema
    geo._boundaries = None   # read the new file
    init_schema()            # makes sure the tables exist
    with DB() as db:
        incidents = db.all("SELECT id, lat, lon FROM incidents")
        for incident in incidents:
            district, ds_division = geo.area_for(incident["lat"], incident["lon"])
            db.run("UPDATE incidents SET district = ?, ds_division = ? WHERE id = ?",
                   (district, ds_division, incident["id"]))
    print(f"Updated {len(incidents)} saved incident(s).")


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    source = Path(sys.argv[1])
    if not source.exists():
        sys.exit(f"File not found: {source}")

    with tempfile.TemporaryDirectory() as folder:
        if source.suffix.lower() == ".zip":
            zipfile.ZipFile(source).extractall(folder)
            source = find_level3_file(folder)
        features = read_features(source)

    kept = []
    for feature in features:
        if feature.get("geometry") and feature["geometry"]["type"] in ("Polygon", "MultiPolygon"):
            kept.append(simplify(feature))
    if not kept:
        sys.exit("No polygons found - is this the admin level 3 (DS division) file?")

    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(json.dumps({"type": "FeatureCollection", "features": kept}), encoding="utf-8")
    size_mb = OUTPUT.stat().st_size / 1_000_000
    print(f"Saved {len(kept)} DS divisions to {OUTPUT} ({size_mb:.1f} MB)")
    print("Example:", kept[0]["properties"])

    if "--update-incidents" in sys.argv:
        update_saved_incidents()
    print("Restart the server to use the new file.")


if __name__ == "__main__":
    main()
