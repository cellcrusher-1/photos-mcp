import datetime as dt
from types import SimpleNamespace as NS
from photos_mcp import server, library as lib

TZ = dt.timezone(dt.timedelta(hours=-7))

def ph(uuid, when, lat=None, lon=None, **kw):
    d = dict(uuid=uuid, date=dt.datetime.fromisoformat(when).replace(tzinfo=TZ), ismovie=False, hidden=False,
             favorite=False, location=(lat, lon), place=NS(name="Sandy, OR") if lat else None,
             original_filename=uuid + ".HEIC", title=None, description=None, albums=["HTC"],
             persons=["Jill", "_UNKNOWN_"], keywords=[], width=4000, height=3000, path=None, path_derivatives=[])
    d.update(kw); return NS(**d)

PHOTOS = [
    ph("AAAAAAAA-1", "2026-08-28T13:00:00", 45.43, -122.284),   # on leg Sandy→Proctor
    ph("BBBBBBBB-2", "2026-08-28T14:00:00", 45.44, -122.33),    # near Proctor→Dee
    ph("CCCCCCCC-3", "2026-08-28T15:00:00", 47.42, -120.31, place=NS(name="Wenatchee, WA")),    # Wenatchee: off route
    ph("DDDDDDDD-4", "2026-08-28T16:00:00"),                    # no location
    ph("EEEEEEEE-5", "2026-07-01T10:00:00", 45.43, -122.284),   # outside dates
]

def setup_module():
    lib.visible_photos = lambda: PHOTOS

def test_search_dates_and_location():
    r = server.search_photos(from_date="2026-08-28", to_date="2026-08-28")
    assert r["total"] == 4 and r["with_location"] == 3 and r["by_day"] == {"2026-08-28": 4}
    assert r["photos"][0]["uuid"] == "DDDDDDDD-4"  # newest first
    assert server.search_photos(text="sandy jill", from_date="2026-08-01")["total"] == 2

def test_match_to_route():
    pts = [{"name": "Ex6", "lat": 45.405721, "lon": -122.276866},
           {"name": "Ex7", "lat": 45.453705, "lon": -122.290537},
           {"name": "Ex8", "lat": 45.43217, "lon": -122.375395}]
    r = server.match_to_route(pts, "2026-08-28", "2026-08-28")
    assert r["photos_considered"] == 3 and r["matched"] == 2 and r["off_route"] == 1
    assert [s["count"] for s in r["stops"]] == [1, 1]
    assert r["stops"][0]["name"] == "Ex6 → Ex7"

def test_export_rejects_bad_folder():
    import pytest
    with pytest.raises(ValueError):
        lib.export_preview(PHOTOS[0], "../etc", 800)

def test_folder_name_rules():
    import pytest
    for bad in ["abc\n", "..", " x", "a/b", "x" * 61]:
        with pytest.raises(ValueError):
            lib.export_preview(PHOTOS[0], bad, 800)

def test_people_counts_skip_hidden():
    hidden = ph("FFFFFFFF-6", "2026-08-28T17:00:00", persons=["Secret"], hidden=True)
    lib.visible_photos = lambda: PHOTOS  # hidden photo is not in the visible list
    r = server.list_people_and_keywords()
    assert "Secret" not in r["people"] and r["people"]["Jill"] == 5 and "_UNKNOWN_" not in r["people"]


def test_pick_photos_ranks_dedupes_and_spreads():
    fam = ["Jill", "Kid A", "Kid B"]
    pics = [
        ph("A1000000-1", "2026-03-01T10:00:00", 45.43, -122.284, persons=["Jill", "Kid A", "Kid B"]),
        ph("A1000000-2", "2026-03-01T10:00:30", persons=["Jill", "Kid A", "Kid B"]),   # near-identical
        ph("A1000000-3", "2026-03-01T13:00:00", persons=["Jill", "Kid A", "Kid B"], original_filename="A1000000-1.HEIC"),  # duplicate copy
        ph("A1000000-4", "2026-03-05T09:00:00", persons=["Kid B"], favorite=True),
        ph("A1000000-5", "2026-03-06T09:00:00", persons=["Stranger"]),                  # not family
        ph("A1000000-6", "2026-03-07T09:00:00", persons=["Jill"], original_filename="IMG_1.PNG"),  # screenshot
        ph("A1000000-7", "2026-03-08T09:00:00", persons=["Jill"], ismovie=True),        # video
    ]
    lib.visible_photos = lambda: pics
    try:
        r = server.pick_photos("2026-03-01", "2026-03-31", fam, count=15)
        ids = [x["uuid"] for x in r["photos"]]
        assert ids == ["A1000000-1", "A1000000-4"]            # date order, gap rule, dup dropped
        assert r["skipped"] == {"duplicate": 1, "screenshot": 1}
        assert r["photos"][0]["people"] == ["Jill", "Kid A", "Kid B"]
    finally:
        lib.visible_photos = lambda: PHOTOS


def test_add_to_album_add_only_and_skips(monkeypatch):
    import pytest
    got = {}
    in_album = ph("B2000000-1", "2026-03-01T10:00:00", albums=["01 Jan"])
    new = ph("B2000000-2", "2026-03-01T11:00:00", albums=[])
    monkeypatch.setattr(lib, "by_uuid", lambda u: {"B2000000-1": in_album, "B2000000-2": new}[u])
    monkeypatch.setattr(lib, "add_to_album", lambda ps, a, f: got.update(a=a, f=f, n=[p.uuid for p in ps]) or len(ps))
    r = server.add_to_album(["B2000000-1", "B2000000-2", "B2000000-2"], "01 Jan", "Calendar 2026")
    assert r == {"album": "Calendar 2026/01 Jan", "added": 1, "already_there": 1, "not_found": []}
    assert got == {"a": "01 Jan", "f": "Calendar 2026", "n": ["B2000000-2"]}
    for bad in ["../x", "a/b", "", "x" * 61]:
        with pytest.raises(ValueError):
            server.add_to_album(["B2000000-2"], bad)
