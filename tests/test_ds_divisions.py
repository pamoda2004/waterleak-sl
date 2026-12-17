"""M5 - DS division lookup with an HDX-style boundary file (a small made-up file is used here)."""
import json
import sys
import zipfile
from pathlib import Path

import pytest

from app import geo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import prepare_ds_boundaries  # noqa: E402


def square(lat, lon, size=0.05):
    """A square polygon ring around a point, as [lon, lat] pairs like GeoJSON uses."""
    return [[lon - size, lat - size], [lon + size, lat - size], [lon + size, lat + size],
            [lon - size, lat + size], [lon - size, lat - size]]


HDX_STYLE = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "properties": {"ADM2_EN": "Colombo", "ADM3_EN": "Thimbirigasyaya"},
     "geometry": {"type": "Polygon", "coordinates": [square(6.90, 79.86)]}},
    {"type": "Feature", "properties": {"adm2_en": "Kandy District", "adm3_en": "Gangawata Korale"},
     "geometry": {"type": "MultiPolygon", "coordinates": [[square(7.29, 80.63)]]}},
]}


@pytest.fixture
def boundary_file(tmp_path, monkeypatch):
    path = tmp_path / "lka_ds_divisions.geojson"
    path.write_text(json.dumps(HDX_STYLE))
    monkeypatch.setattr(geo, "BOUNDARY_FILE", path)
    monkeypatch.setattr(geo, "_boundaries", None)
    yield path
    geo._boundaries = None


def test_point_inside_a_ds_division(boundary_file):
    assert geo.area_for(6.91, 79.87) == ("Colombo", "Thimbirigasyaya")
    # lower-case property names and " District" are handled too
    assert geo.area_for(7.30, 80.62) == ("Kandy", "Gangawata Korale")


def test_point_outside_every_area_uses_the_nearest_district(boundary_file):
    assert geo.area_for(6.05, 80.22) == ("Galle", "")


def test_without_the_file_only_the_district_is_known(monkeypatch, tmp_path):
    monkeypatch.setattr(geo, "BOUNDARY_FILE", tmp_path / "missing.geojson")
    monkeypatch.setattr(geo, "_boundaries", None)
    assert geo.area_for(6.91, 79.87) == ("Colombo", "")


def test_prepare_script_reads_an_hdx_zip(tmp_path, monkeypatch):
    download = tmp_path / "lka_admin_boundaries.zip"
    with zipfile.ZipFile(download, "w") as archive:
        archive.writestr("lka_admbnda_adm2.geojson", json.dumps({"type": "FeatureCollection", "features": []}))
        archive.writestr("lka_admbnda_adm3.geojson", json.dumps(HDX_STYLE))
    output = tmp_path / "out.geojson"
    monkeypatch.setattr(prepare_ds_boundaries, "OUTPUT", output)
    monkeypatch.setattr(sys, "argv", ["prepare_ds_boundaries.py", str(download)])

    prepare_ds_boundaries.main()

    features = json.loads(output.read_text())["features"]
    assert [f["properties"] for f in features] == [
        {"district": "Colombo", "ds_division": "Thimbirigasyaya"},
        {"district": "Kandy", "ds_division": "Gangawata Korale"}]
    assert features[0]["geometry"]["type"] == "MultiPolygon"


def test_coordinates_are_rounded_to_make_the_file_smaller():
    ring = [[79.123456789, 6.987654321], [79.123456781, 6.987654322], [79.2, 6.9]]
    assert prepare_ds_boundaries.round_ring(ring) == [[79.12346, 6.98765], [79.2, 6.9]]


def test_prepare_script_supports_current_hdx_admin3_naming(tmp_path, monkeypatch):
    hdx_current = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"adm2_name": "Colombo", "adm3_name": "Thimbirigasyaya"},
         "geometry": {"type": "MultiPolygon", "coordinates": [[square(6.90, 79.86)]]}}]}
    download = tmp_path / "lka_admin_boundaries.geojson.zip"
    with zipfile.ZipFile(download, "w") as archive:
        archive.writestr("lka_admin2.geojson", json.dumps({"type": "FeatureCollection", "features": []}))
        archive.writestr("lka_admin3.geojson", json.dumps(hdx_current))
    output = tmp_path / "out.geojson"
    monkeypatch.setattr(prepare_ds_boundaries, "OUTPUT", output)
    monkeypatch.setattr(sys, "argv", ["prepare_ds_boundaries.py", str(download)])

    prepare_ds_boundaries.main()

    monkeypatch.setattr(geo, "BOUNDARY_FILE", output)
    monkeypatch.setattr(geo, "_boundaries", None)
    assert geo.area_for(6.91, 79.87) == ("Colombo", "Thimbirigasyaya")
    geo._boundaries = None
