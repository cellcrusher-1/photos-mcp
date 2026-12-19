import datetime as dt, importlib.util, json, pathlib, random
from types import SimpleNamespace as NS

spec = importlib.util.spec_from_file_location("ks", pathlib.Path(__file__).parent.parent / "extras/kitchen_sync/kitchen_sync.py")
ks = importlib.util.module_from_spec(spec); spec.loader.exec_module(ks)

def ph(uuid, day=1, **kw):
    d = dict(uuid=uuid, date=dt.datetime(2026, 11, day), hidden=False, intrash=False, ismovie=False,
             isphoto=True, screenshot=False, shared=False, syndicated=False, shared_moment=False,
             burst=False, burst_key=False, burst_selected=False, uti="public.heic",
             width=4032, height=3024, labels=["Dog", "Outdoor"]); d.update(kw)
    return NS(**d)

def test_ids_are_hashes_not_uuids():
    i = ks.photo_id("abcd-1234")
    assert ks.ID_RE.fullmatch(i) and "abcd" not in i and i == ks.photo_id("ABCD-1234")

def test_filters_keep_paperwork_and_private_photos_off_the_wall():
    assert ks.why_not(ph("OK")) is None
    cases = {
        "hidden or deleted": [dict(hidden=True), dict(intrash=True)],
        "video": [dict(ismovie=True), dict(isphoto=False)],
        "screenshot": [dict(screenshot=True)],
        "shared with you in Messages": [dict(syndicated=True), dict(shared_moment=True)],
        "extra burst shot": [dict(burst=True)],
        "PNG or GIF": [dict(uti="public.png"), dict(uti="com.compuserve.gif")],
        "small image": [dict(width=640, height=480)],
        "document, receipt or text": [dict(labels=["Receipt"]), dict(labels=["Document", "Paper"]),
                                      dict(labels=["Text"]), dict(labels=["Credit Card"])],
    }
    for reason, kws in cases.items():
        for kw in kws:
            assert ks.why_not(ph("X", **kw)) == reason, (reason, kw)
    assert ks.why_not(ph("B", burst=True, burst_key=True)) is None
    assert ks.why_not(ph("SA", shared=True)) is None    # shared albums are a source now (Nov 28)
    assert ks.why_not(ph("S"), {"S"}) == "in an album you left out"

def test_labels_that_cant_be_read_dont_stop_the_photo():
    class NoLabels(NS):
        @property
        def labels(self):
            raise RuntimeError("no search info yet")
    d = vars(ph("L")); d.pop("labels")
    assert ks.why_not(NoLabels(**d)) is None

def test_pool_counts_reasons_and_skips_named_albums(monkeypatch):
    from photos_mcp import library as lib
    photos = [ph("A"), ph("B", screenshot=True), ph("C", labels=["Receipt"]), ph("D"), ph("E")]
    db = NS(album_info=[NS(title="Work", photos=[photos[3]])], photos=lambda intrash=False: photos)
    monkeypatch.setattr(lib, "db", lambda: db)
    pool, why, shared = ks.library_pool(["Work"])
    assert [p.uuid for p in pool] == ["A", "E"] and shared == set()
    assert why == {"screenshot": 1, "document, receipt or text": 1, "in an album you left out": 1}

def test_empty_pool_stops_before_anything_is_removed(monkeypatch):
    from photos_mcp import library as lib
    monkeypatch.setattr(lib, "db", lambda: NS(album_info=[], photos=lambda intrash=False: [ph("A", hidden=True)]))
    try:
        ks.library_pool(); assert False
    except SystemExit as e:
        assert "nothing was changed" in str(e)

def test_pick_puts_photos_not_up_last_night_first():
    pool = [ph(c) for c in "ABCDEF"]
    have = {ks.photo_id("A"), ks.photo_id("B")}
    order = [p.uuid for p in ks.pick(pool, have, random.Random(1))]
    assert set(order[:4]) == set("CDEF") and set(order[4:]) == set("AB")

def test_shared_albums_join_the_pool_once_and_can_be_left_out(monkeypatch):
    from photos_mcp import library as lib
    mine = [ph("A"), ph("B")]
    s1, s2, s3 = ph("S1", shared=True), ph("S2", shared=True), ph("S3", shared=True, screenshot=True)
    db = NS(album_info=[], photos=lambda intrash=False: mine + [s1],     # S1 also listed by photos()
            album_info_shared=[NS(title="Cousins", photos=[s1, s2, s3]), NS(title="Work trip", photos=[ph("W", shared=True)])])
    monkeypatch.setattr(lib, "db", lambda: db)
    pool, why, shared = ks.library_pool(["Work trip"])
    assert sorted(p.uuid for p in pool) == ["A", "B", "S1", "S2"]
    assert shared == {ks.photo_id("S1"), ks.photo_id("S2")}
    assert why == {"screenshot": 1, "in an album you left out": 1}

def test_no_shared_albums_listed_is_fine(monkeypatch):
    from photos_mcp import library as lib
    class DB(NS):
        @property
        def album_info_shared(self):
            raise RuntimeError("schema changed")
    monkeypatch.setattr(lib, "db", lambda: DB(album_info=[], photos=lambda intrash=False: [ph("A")]))
    pool, why, shared = ks.library_pool()
    assert [p.uuid for p in pool] == ["A"] and shared == set()

def test_pick_puts_up_to_shared_max_shared_photos_first_then_the_library():
    lib_ = [ph(f"L{i}") for i in range(10)]
    sh = [ph(f"S{i}", shared=True) for i in range(5)]
    shared = {ks.photo_id(p.uuid) for p in sh}
    order = [p.uuid for p in ks.pick(lib_ + sh, set(), random.Random(2), shared, shared_max=3)]
    assert all(u.startswith("S") for u in order[:3])
    assert all(u.startswith("L") for u in order[3:13]) and len(order) == 15
    # Few shared photos: the library fills the rest
    order = [p.uuid for p in ks.pick(lib_ + sh[:1], set(), random.Random(2), {ks.photo_id("S0")}, shared_max=3)]
    assert order[0] == "S0" and all(u.startswith("L") for u in order[1:])

def test_done_tells_the_page_how_many_came_from_shared_albums(monkeypatch):
    calls = _fake(monkeypatch, [ph("A"), ph("S", shared=True)], set())
    assert ks.sync(check=False) == 0
    done = json.loads([c for c in calls if c[1] == "/done"][0][2])
    assert done["shared"] == 1 and len(done["ids"]) == 2

def _fake(monkeypatch, photos, have, preview=lambda p: (b"\xff\xd8jpeg", None)):
    from photos_mcp import library as lib
    monkeypatch.setattr(lib, "db", lambda: NS(album_info=[], photos=lambda intrash=False: photos))
    monkeypatch.setattr(ks, "load_config", lambda: ("base.example.dev", "cid", "s" * 20, []))
    monkeypatch.setattr(ks, "preview_bytes", preview)
    monkeypatch.setattr(ks, "clean_work_folder", lambda: None)
    monkeypatch.setattr(ks, "keychain_report", lambda *a: None)  # tested on its own
    calls, posts = [], []
    class FakePage:
        def __init__(self, *a): pass
        def ids(self): return set(have)
        def call(self, m, path="", body=None, ctype=None):
            calls.append((m, path, body)); return 200, b"{}"
        def post_json(self, path, obj):
            posts.append((path, obj)); return 200
        def status(self, job, ok, note):
            return self.post_json("/status", {"job": job, "ok": ok, "note": note})
    monkeypatch.setattr(ks, "Page", FakePage)
    _fake.posts = posts
    return calls

def test_sync_replaces_last_nights_set_with_a_fresh_one(monkeypatch):
    photos = [ph(f"P{i}") for i in range(10)]
    old = {ks.photo_id("P0"), ks.photo_id("P1"), "f" * 32}
    monkeypatch.setattr(ks, "NIGHTLY", 3)
    calls = _fake(monkeypatch, photos, old)
    assert ks.sync(check=True) == 0 and calls == []
    assert ks.sync(check=False) == 0
    puts = [c[1][1:] for c in calls if c[0] == "PUT"]
    dels = {c[1][1:] for c in calls if c[0] == "DELETE"}
    done = json.loads(calls[-1][2])
    assert len(puts) == 3 and not (set(puts) & old)
    assert dels == old and set(done["ids"]) == set(puts) and calls[-1][1] == "/done"

def test_small_library_keeps_whats_up_and_failed_previews_are_replaced(monkeypatch):
    photos = [ph("A"), ph("B"), ph("C")]
    have = {ks.photo_id("A")}
    monkeypatch.setattr(ks, "NIGHTLY", 3)
    bad = lambda p: (None, "iCloud only") if p.uuid == "B" else (b"\xff\xd8jpeg", None)
    calls = _fake(monkeypatch, photos, have, bad)
    assert ks.sync(check=False) == 0
    done = json.loads(calls[-1][2])
    assert set(done["ids"]) == {ks.photo_id("A"), ks.photo_id("C")} and done["skipped"] == 1
    assert not [c for c in calls if c[0] == "DELETE"]

def test_nothing_sendable_leaves_last_nights_photos_up(monkeypatch):
    calls = _fake(monkeypatch, [ph("A"), ph("B")], {"f" * 32}, lambda p: (None, "iCloud only"))
    assert ks.sync(check=False) == 1
    assert [c for c in calls if c[0] in ("DELETE", "POST")] == []

def test_setup_rejects_bad_codes(monkeypatch, tmp_path):
    monkeypatch.setattr(ks, "CONFIG", tmp_path / "k.json")
    for code in ["nope", "kitchen-sync:!!!", "kitchen-sync:" + __import__("base64").b64encode(b'{"host":"evil/x","client_id":"a","client_secret":"bbbbbbbbbbbbbbbbbb"}').decode()]:
        monkeypatch.setattr(ks.getpass, "getpass", lambda *_: code)
        assert ks.setup() == 1
    assert not (tmp_path / "k.json").exists()

def test_nothing_sendable_is_reported_for_the_morning_brief(monkeypatch):
    _fake(monkeypatch, [ph("A")], {"f" * 32}, lambda p: (None, "iCloud only"))
    ks.sync(check=False)
    (path, body), = _fake.posts
    assert path == "/status" and body["job"] == "photos" and body["ok"] is False

def test_town_and_date_go_up_after_the_photos_and_no_description(monkeypatch):
    calls = _fake(monkeypatch, [ph("A", place=NS(names=NS(city=["Leavenworth"]), name="x")),
                                ph("B", date=None)], set())
    assert ks.sync(check=False) == 0
    (path, body), = _fake.posts
    assert calls[-1][1] == "/done"
    assert path == "/captions" and body == {"captions": {ks.photo_id("A"): {"p": "Leavenworth · Nov 1, 2026"}}}

def test_line_trouble_never_undoes_the_photo_copy(monkeypatch):
    calls = _fake(monkeypatch, [ph("A")], set())
    def boom(*a, **k): raise RuntimeError("network down")
    monkeypatch.setattr(ks, "page_captions", boom)
    assert ks.sync(check=False) == 0
    assert calls[-1][1] == "/done" and not [c for c in calls if c[0] == "DELETE"]

def test_nothing_here_calls_an_ai_service():
    src = pathlib.Path(ks.__file__).read_text().lower()
    assert "api.anthropic.com" not in src and "openai" not in src

def test_place_line_is_town_and_date_only():
    d = dt.datetime(2019, 7, 4, 15, 30)
    assert ks.place_line(NS(date=d, place=NS(names=NS(city=["Leavenworth"]), name="1 Main St, Leavenworth"))) == "Leavenworth · Jul 4, 2019"
    # No town: the place name could be a street address, so only the date shows
    assert ks.place_line(NS(date=d, place=NS(names=NS(city=[]), name="1234 Elm St, Wenatchee, WA"))) == "Jul 4, 2019"
    assert ks.place_line(NS(date=d, place=None)) == "Jul 4, 2019"
    assert ks.place_line(NS(date=None, place=NS(names=NS(city=["Paris"]), name="x"))) == "Paris"
    assert ks.place_line(NS(date=None, place=None)) == ""
    assert ks.place_line(NS(date=d, place=NS(names=NS(city=["<b>Town</b>"]), name=""))) == "bTownb · Jul 4, 2019"
    long = ks.place_line(NS(date=dt.datetime(2019, 9, 30), place=NS(names=NS(city=["Llanfairpwllgwyngyllgogerychwyrndrobwll"]), name="")))
    assert len(long) <= 50 and long.endswith("Sep 30, 2019")


def test_keepers_go_up_first_and_add_fills_the_album(monkeypatch):
    from photos_mcp import library as lib
    photos = [ph(f"P{i}") for i in range(10)] + [ph("K1", day=2), ph("K2", day=3, width=500, height=400), ph("GONE", day=4)]
    album = NS(title=ks.KEEPERS_ALBUM, photos=[photos[10], photos[12]])
    added = []
    monkeypatch.setattr(ks, "NIGHTLY", 3)
    have = {ks.photo_id("K1"), ks.photo_id("P0")}
    calls = _fake(monkeypatch, photos, have)
    monkeypatch.setattr(lib, "db", lambda: NS(album_info=[album], photos=lambda intrash=False: photos))
    monkeypatch.setattr(lib, "add_to_album", lambda ps, name, folder: added.append((name, [p.uuid for p in ps])) or len(ps))
    real = ks.Page
    class P(real):
        def ids(self):
            self.kept_ids = {ks.photo_id("K2")}           # Add on the kitchen (a small image is fine for a keeper)
            self.removed_ids = {ks.photo_id("GONE")}       # removed on the kitchen: stays off even in the album
            return set(have)
    monkeypatch.setattr(ks, "Page", P)
    assert ks.sync(check=False) == 0
    assert added == [(ks.KEEPERS_ALBUM, ["K2"])]
    puts = [c[1][1:] for c in calls if c[0] == "PUT"]
    done = json.loads(calls[-1][2])
    k1, k2 = ks.photo_id("K1"), ks.photo_id("K2")
    assert puts[0] == k2 and k1 not in puts                # K1 is up already: not sent again
    assert set(done["ids"][:2]) == {k1, k2} and set(done["keepers"]) == {k1, k2}
    assert done["added"] == [k2]
    assert len(done["ids"]) == 5 and ks.photo_id("GONE") not in done["ids"]

def test_keepers_take_turns_and_the_rest_of_the_album_stays_out_of_the_random_set(monkeypatch):
    from photos_mcp import library as lib
    keep = [ph(f"K{i:02}") for i in range(10)]
    lib_ = [ph(f"L{i}") for i in range(10)]
    monkeypatch.setattr(ks, "NIGHTLY", 4)
    monkeypatch.setattr(ks, "KEPT_NIGHTLY", 3)
    have = {ks.photo_id(f"K0{i}") for i in range(3)}       # last night's keepers
    calls = _fake(monkeypatch, keep + lib_, have)
    monkeypatch.setattr(lib, "db", lambda: NS(album_info=[NS(title=ks.KEEPERS_ALBUM, photos=keep)], photos=lambda intrash=False: keep + lib_))
    assert ks.sync(check=False) == 0
    done = json.loads(calls[-1][2])
    tonight_k = set(done["keepers"])
    assert len(tonight_k) == 3 and not (tonight_k & have)  # a fresh three from the album
    rest = [i for i in done["ids"] if i not in tonight_k]
    assert len(rest) == 4 and all(i in {ks.photo_id(p.uuid) for p in lib_} for i in rest)

def test_pick_keepers_puts_waiting_adds_first_then_ones_not_up():
    ps = [ph(f"K{i}") for i in range(6)]
    have = {ks.photo_id("K0"), ks.photo_id("K1"), ks.photo_id("K2")}
    out = ks.pick_keepers(ps, have, {ks.photo_id("K1")}, random.Random(1), 3)
    assert out[0].uuid == "K1" and {p.uuid for p in out[1:]} <= {"K3", "K4", "K5"}

def test_keepers_check_adds_nothing_and_album_trouble_never_stops_the_night(monkeypatch):
    from photos_mcp import library as lib
    photos = [ph("A"), ph("K")]
    calls = _fake(monkeypatch, photos, set())
    def boom(*a): raise RuntimeError("Photos said no")
    monkeypatch.setattr(lib, "add_to_album", boom)
    real = ks.Page
    class P(real):
        def ids(self):
            self.kept_ids = {ks.photo_id("K")}
            return set()
    monkeypatch.setattr(ks, "Page", P)
    assert ks.sync(check=True) == 0 and calls == []
    assert ks.sync(check=False) == 0
    done = json.loads(calls[-1][2])
    assert done["ids"][0] == ks.photo_id("K") and len(done["ids"]) == 2 and done["added"] == []
    assert any(p[0] == "/status" and "couldn't add 1" in p[1]["note"] for p in _fake.posts)

def test_keepers_skip_hidden_and_videos(monkeypatch):
    from photos_mcp import library as lib
    ps = [ph(f"K{i:03}") for i in range(5)] + [ph("H", hidden=True), ph("V", ismovie=True)]
    monkeypatch.setattr(lib, "db", lambda: NS(album_info=[NS(title=ks.KEEPERS_ALBUM, photos=ps)], photos=lambda intrash=False: ps))
    out, added, note = ks.keepers()
    assert len(out) == 5 and note == "" and added == set()


def test_a_shared_kitchen_keepers_album_counts_as_keepers(monkeypatch):
    """Jill adds from her phone to a shared album named Kitchen keepers (Dec 12, 2026)."""
    from photos_mcp import library as lib
    mine, hers, other = ph("M1"), ph("J1", shared=True), ph("C1", shared=True)
    added = []
    monkeypatch.setattr(lib, "add_to_album", lambda ps, *a: added.extend(ps), raising=False)
    monkeypatch.setattr(lib, "db", lambda: NS(
        album_info=[NS(title=ks.KEEPERS_ALBUM, photos=[mine])], photos=lambda intrash=False: [mine],
        album_info_shared=[NS(title=ks.KEEPERS_ALBUM, photos=[hers]), NS(title="Cousins", photos=[other])]))
    ps, got, note = ks.keepers({ks.photo_id("J1")})
    assert {p.uuid for p in ps} == {"M1", "J1"}          # the cousins album stays random-only
    assert got == {ks.photo_id("J1")} and not added and note == ""   # Add on a shared keeper: already in, nothing to add


def test_keychain_check_names_whats_missing_and_reports_it():
    assert ks.keychain_missing(["a", "b", "c"], has=lambda s: s != "b") == ["b"]
    sent = []
    page = NS(status=lambda job, ok, note: sent.append((job, ok, note)))
    orig = ks.keychain_missing
    try:
        ks.keychain_missing = lambda names: [n for n in names if n == "gmail-app-password"]
        ks.keychain_report(page, False, ["gmail-app-password", "", ks.KEYCHAIN_SERVICE])
        assert sent[-1][:2] == ("keychain", False) and sent[-1][2].startswith("missing: gmail-app-password")
        ks.keychain_missing = lambda names: []
        ks.keychain_report(page, False, ["x"])
        assert sent[-1] == ("keychain", True, "2 saved keys there")
        ks.keychain_report(page, True, ["x"])
        assert len(sent) == 2, "a --check run reports nothing"
    finally:
        ks.keychain_missing = orig
