"""Put a fresh random set of library photos on the family page's kitchen screen, once a night.

This is NOT part of the photos connector. The connector itself still makes no
network connections; this separate script reuses its read-only library code
(photos_mcp.library) and is the only thing here that talks to the internet,
and only to the family page's /sync/kitchen route.

  kitchen_sync.py --setup   save the setup code from the family page (once)
  kitchen_sync.py --check   say what a sync would do, change nothing
  kitchen_sync.py           sync now (launchd runs this each night)

Which photos: Christopher chose "Whole library" (Nov 28, 2026), so each night
it picks NIGHTLY photos at random from the whole library, preferring ones that
weren't up the night before. Shared albums are a source too (his ask, Nov 28,
2026: "add all shared albums as a source"): every shared album, his own and the
ones he joined, gives up to SHARED_MAX of each night's photos, and the library
fills the rest. It never picks videos, screenshots, hidden or deleted photos,
photos sent in Messages ("Shared with You") or shared moments, photos Photos
tags as documents, receipts, text or the like, PNG or GIF images, small images
(saved from the web or messages), or the extra shots of a burst. Leave a whole
album out, shared or not, by adding its exact name to "skip_albums" in
~/.photos-mcp/kitchen-sync.json, for example "skip_albums": ["Work", "Receipts"].

What it sends: a JPEG preview (longest side 2048 px) of each photo, named by
a one-way hash of the photo's id, never its file name. The family page strips
GPS, camera, dates and captions from every photo on arrival.

The line under each photo (his ask, Nov 28, 2026: "add a date and location
if known"): the town and date from the photo's own Photos details, on this
Mac, like "Leavenworth · Jun 14, 2019", sent to the family page as text. No
description ("I don't need a description of the photos. I can clearly see
it."), so nothing here calls an AI service.

Keepers (his ask, Dec 12, 2026: "add a button as add so the current photo can
be added to the persistent album", and "I also want new photos to download as
well nightly"; his pick "1": all the Nixplay frame's photos in the album, 200 up
each night in turn): KEPT_NIGHTLY photos from the Photos album "Kitchen keepers"
go up each night before the fresh random set, ones that weren't up last night
first, so the whole album comes round in turn. Add on the kitchen slideshow
marks a photo as a keeper on the family page; each night this script puts those
photos in "Kitchen keepers" (add only, it never takes one out) and sends them
that night. The album is the one list to change by hand.
"""
from __future__ import annotations

import base64
import getpass
import hashlib
import json
import pathlib
import random
import re
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request

CONFIG = pathlib.Path.home() / ".photos-mcp" / "kitchen-sync.json"
KEYCHAIN_SERVICE = "family-base-kitchen-sync"
KEYCHAIN_ACCOUNT = "kitchen"
WORK_FOLDER = "Kitchen sync"   # under ~/Pictures/Claude Exports, emptied after each run
MAX_PHOTOS = 500               # the family page keeps at most this many
NIGHTLY = 300                  # a fresh set this big each night; 300 in and 300 out
                               # stays inside Cloudflare KV's free daily limits (1,000 each)
KEEPERS_ALBUM = "Kitchen keepers"  # every photo in it goes up every night
KEPT_NIGHTLY = 200             # this many of the keepers album go up each night, in turn
SHARED_MAX = 100              # at most this many of the nightly set from shared albums
MIN_SIDE = 800                 # smaller images are usually saved from the web or a message
# Photos' own image tags that mean "paperwork, not a memory". Matched lower case.
SKIP_LABELS = {
    "document", "documents", "receipt", "text", "paper", "handwriting", "whiteboard",
    "blackboard", "diagram", "chart", "menu", "invoice", "letter", "form", "credit card",
    "id card", "identity card", "passport", "business card", "barcode", "qr code",
    "screenshot", "x-ray", "x ray", "medical", "prescription", "computer screen",
    "monitor", "display", "screen",
}
SKIP_UTIS = {"public.png", "com.compuserve.gif"}
MAX_BYTES = 4 * 1024 * 1024    # and refuses anything bigger
SIZES = (2048, 1600, 1200)     # try smaller if a preview is too big
HOST_RE = re.compile(r"[a-z0-9.-]+\.[a-z]{2,}")
ID_RE = re.compile(r"[a-f0-9]{32}")


def log(*a):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)


def photo_id(uuid: str) -> str:
    """The name the family page knows a photo by: a hash, so the real id never leaves the Mac."""
    return hashlib.sha256(("kitchen:" + uuid.upper()).encode()).hexdigest()[:32]


# ---------- setup ----------

def setup() -> int:
    raw = getpass.getpass("Setup code (it won't show as you paste): ").strip()
    if not raw.startswith("kitchen-sync:"):
        print("That isn't a setup code. Copy it again from the kitchen preview page.")
        return 1
    try:
        d = json.loads(base64.b64decode(raw.split(":", 1)[1]))
        host, cid, secret = d["host"], d["client_id"], d["client_secret"]
    except Exception:
        print("That setup code is damaged. Copy it again, all of it.")
        return 1
    if not HOST_RE.fullmatch(host) or not isinstance(cid, str) or not isinstance(secret, str) or len(secret) < 16:
        print("That setup code doesn't look right. Nothing was saved.")
        return 1
    r = subprocess.run(["/usr/bin/security", "add-generic-password", "-U",
                        "-a", KEYCHAIN_ACCOUNT, "-s", KEYCHAIN_SERVICE, "-w", secret],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print("Couldn't save to the Keychain:", r.stderr.strip()[:200])
        return 1
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    old = {}
    if CONFIG.exists():
        try:
            old = json.loads(CONFIG.read_text())
        except Exception:
            old = {}
    CONFIG.write_text(json.dumps({"host": host, "client_id": cid,
                                  "skip_albums": old.get("skip_albums", [])}, indent=2) + "\n")
    CONFIG.chmod(0o600)
    print(f"Saved. The key is in your Keychain as \"{KEYCHAIN_SERVICE}\".")
    print("Next: run the same line with --check instead of --setup.")
    return 0


def load_config():
    if not CONFIG.exists():
        raise SystemExit("Not set up yet: run with --setup first.")
    c = json.loads(CONFIG.read_text())
    if not HOST_RE.fullmatch(c.get("host", "")):
        raise SystemExit(f"{CONFIG} has a bad host.")
    r = subprocess.run(["/usr/bin/security", "find-generic-password",
                        "-a", KEYCHAIN_ACCOUNT, "-s", KEYCHAIN_SERVICE, "-w"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("The key isn't in the Keychain (or the Keychain is locked). If the Mac's password "
                         "was just reset, macOS may have started a new, empty Keychain: copy the key back "
                         "from ~/Library/Keychains/login_renamed_*.keychain-db, or run --setup again.")
    skip = [a for a in c.get("skip_albums", []) if isinstance(a, str) and a.strip()]
    return c["host"], c["client_id"], r.stdout.strip(), skip


# ---------- talking to the family page ----------

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None  # a redirect means Access wants a sign-in: the key is wrong or expired


def ssl_context():
    try:
        import certifi  # comes with osxphotos' dependencies
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


class Page:
    def __init__(self, host, cid, secret):
        self.base = f"https://{host}/sync/kitchen"
        self.headers = {"CF-Access-Client-Id": cid, "CF-Access-Client-Secret": secret,
                        "User-Agent": "kitchen-sync"}
        self.opener = urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=ssl_context()))

    def call(self, method, path="", body=None, ctype=None):
        h = dict(self.headers)
        if ctype:
            h["Content-Type"] = ctype
        req = urllib.request.Request(self.base + path, data=body, method=method, headers=h)
        try:
            with self.opener.open(req, timeout=60) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308, 401, 403):
                raise SystemExit(f"The family page refused the key (HTTP {e.code}). Ask Claude for a new one.")
            return e.code, e.read()

    def post_json(self, path, obj):
        try:
            return self.call("POST", path, json.dumps(obj).encode(), "application/json")[0]
        except SystemExit:
            return 0

    def status(self, job, ok, note):
        """One line for the morning brief: did this job run, and what went wrong."""
        return self.post_json("/status", {"job": job, "ok": bool(ok), "note": str(note)[:120]})

    def ids(self):
        s, b = self.call("GET")
        if s != 200:
            raise SystemExit(f"Couldn't read the photo list (HTTP {s}).")
        d = json.loads(b)
        self.kept_ids = {i for i in d.get("kept", []) if ID_RE.fullmatch(i)}   # Add on the kitchen
        self.removed_ids = {i for i in d.get("removed", []) if ID_RE.fullmatch(i)}  # Remove wins
        return {i for i in d.get("ids", []) if ID_RE.fullmatch(i)}


# ---------- which photos may go up ----------

def why_not(p, skip_uuids=frozenset()):
    """The reason a photo stays off the kitchen wall, or None if it may go up."""
    if p.intrash or p.hidden:
        return "hidden or deleted"
    if p.ismovie or not getattr(p, "isphoto", True):
        return "video"
    if getattr(p, "screenshot", False) or getattr(p, "screen_recording", False):
        return "screenshot"
    if getattr(p, "syndicated", False) or getattr(p, "shared_moment", False):
        return "shared with you in Messages"
    if p.uuid in skip_uuids:
        return "in an album you left out"
    if getattr(p, "burst", False) and not (getattr(p, "burst_key", False) or getattr(p, "burst_selected", False)):
        return "extra burst shot"
    if (getattr(p, "uti", "") or "").lower() in SKIP_UTIS:
        return "PNG or GIF"
    w, h = getattr(p, "width", 0) or 0, getattr(p, "height", 0) or 0
    if w and h and min(w, h) < MIN_SIDE:
        return "small image"
    try:
        labels = {str(x).lower() for x in (p.labels or [])}
    except Exception:          # Photos hasn't finished analysing this library yet
        labels = set()
    if labels & SKIP_LABELS:
        return "document, receipt or text"
    return None


def shared_albums(d):
    """Every shared album, his own and the ones he joined (empty if Photos won't say)."""
    try:
        return list(getattr(d, "album_info_shared", None) or [])
    except Exception:
        return []


def is_shared(p, shared_uuids=frozenset()) -> bool:
    return bool(getattr(p, "shared", False)) or p.uuid in shared_uuids


def library_pool(skip_albums=()):
    """Every photo that may go up (library and shared albums), plus a count of the rest by reason
    (counts only), plus the set of ids that came from shared albums."""
    from photos_mcp import library as lib
    d = lib.db()
    skip_uuids, shared_uuids, extra = set(), set(), {}
    for a in list(d.album_info) + shared_albums(d):
        if (a.title or "") in skip_albums:
            skip_uuids.update(p.uuid for p in a.photos)
    for a in shared_albums(d):
        for p in a.photos:
            shared_uuids.add(p.uuid)
            extra[p.uuid] = p
    seen, pool, why = set(), [], {}
    for p in list(d.photos(intrash=False)) + list(extra.values()):
        if p.uuid in seen:
            continue
        seen.add(p.uuid)
        r = why_not(p, skip_uuids)
        if r:
            why[r] = why.get(r, 0) + 1
        else:
            pool.append(p)
    if not pool:
        raise SystemExit("No photos in the library passed the filters, so nothing was changed.")
    return pool, why, {photo_id(p.uuid) for p in pool if is_shared(p, shared_uuids)}


def pick(pool, have, rng=random, shared=frozenset(), shared_max=SHARED_MAX):
    """A random order to try: up to shared_max shared-album photos first, then library photos,
    preferring photos not up last night; any shared ones past shared_max come last of the fresh."""
    fresh = [p for p in pool if photo_id(p.uuid) not in have]
    old = [p for p in pool if photo_id(p.uuid) in have]
    rng.shuffle(fresh)
    rng.shuffle(old)
    sh = [p for p in fresh if photo_id(p.uuid) in shared]
    lib_ = [p for p in fresh if photo_id(p.uuid) not in shared]
    return sh[:shared_max] + lib_ + sh[shared_max:] + old


def keeper_ok(p) -> bool:
    """A hand-picked keeper skips the random set's filters, but never a hidden or deleted photo or a video."""
    return not (p.intrash or p.hidden or p.ismovie or not getattr(p, "isphoto", True))


def keepers(kept_ids=frozenset(), check=False):
    """Every keeper: photos in KEEPERS_ALBUM (his own album and any shared album with that name) plus photos marked with Add on the kitchen. Ones marked
    with Add but not yet in the album are added to it (unless check). Returns (photos, added, note):
    added is the family-page ids of Adds now in the album, note says what went wrong adding, or ''."""
    from photos_mcp import library as lib
    d = lib.db()
    found, note = {}, ""
    # His own album, plus a shared album of the same name so Jill can add from her phone (Dec 12, 2026).
    for a in list(d.album_info) + shared_albums(d):
        if (a.title or "") == KEEPERS_ALBUM:
            for p in a.photos:
                found[p.uuid] = p
    in_album = set(found)
    if kept_ids:
        want = set(kept_ids)
        for p in list(d.photos(intrash=False)) + [x for a in shared_albums(d) for x in a.photos]:
            if photo_id(p.uuid) in want and p.uuid not in found:
                found[p.uuid] = p
    new = [p for u, p in found.items() if u not in in_album and keeper_ok(p)]
    added = {photo_id(u) for u in in_album} & set(kept_ids)
    if new and not check:
        try:
            lib.add_to_album(new, KEEPERS_ALBUM, None)
            added |= {photo_id(p.uuid) for p in new}
            log(f"Added {len(new)} to the \"{KEEPERS_ALBUM}\" album from the kitchen's Add button")
        except Exception as e:  # never stops the night's photos
            note = f"couldn't add {len(new)} to {KEEPERS_ALBUM}: {str(e)[:80]}"
            log(note)
    return [p for p in found.values() if keeper_ok(p)], added, note


def pick_keepers(keep_ps, have, kept_ids=frozenset(), rng=random, n=KEPT_NIGHTLY):
    """Tonight's keepers: Adds waiting first, then ones that weren't up last night, then the rest, at random."""
    ps = list(keep_ps)
    rng.shuffle(ps)
    rank = lambda p: 0 if photo_id(p.uuid) in kept_ids else (1 if photo_id(p.uuid) not in have else 2)
    return sorted(ps, key=rank)[:n]


def preview_bytes(p):
    from photos_mcp import library as lib
    for px in SIZES:
        r = lib.export_preview(p, WORK_FOLDER, px)
        if not r.get("ok"):
            return None, r.get("why", "couldn't make a preview")
        path = pathlib.Path(r["path"])
        data = path.read_bytes()
        path.unlink(missing_ok=True)
        if len(data) <= MAX_BYTES:
            return data, None
    return None, "too big even at 1200 px"


def clean_work_folder():
    from photos_mcp import library as lib
    shutil.rmtree(lib.EXPORT_ROOT / WORK_FOLDER, ignore_errors=True)


# ---------- the town and date line ----------

def date_text(d) -> str:
    """'Jun 14, 2019' (the day the photo was taken, as Photos has it)."""
    if not d:
        return ""
    try:
        return f"{d:%b} {d.day}, {d.year}"
    except Exception:
        return ""


def place_line(p) -> str:
    """'Leavenworth · Jun 14, 2019' from the photo's own Photos details: the town only (never a
    street, a place name that might be an address, or GPS), then the date. Unknown parts are left out."""
    town = ""
    pl = getattr(p, "place", None)
    names = getattr(pl, "names", None) if pl else None
    city = getattr(names, "city", None) if names else None
    if isinstance(city, (list, tuple)) and city and city[0]:
        town = str(city[0])
    town = re.sub(r"[^\w .'&-]", "", town).strip()[:34]
    return " · ".join(x for x in (town, date_text(getattr(p, "date", None))) if x)


def page_captions(page, tonight: dict):
    """Send tonight's town and date lines to the family page (free, no AI)."""
    caps = {i: {"p": line} for i, p in tonight.items() if (line := place_line(p))}
    if caps:
        page.post_json("/captions", {"captions": caps})


# ---------- sync ----------

def keychain_missing(services, has=None) -> list[str]:
    """Which of these saved Keychain items can't be found. Looks up names
    only (no -w), so no secret is read. A Mac password reset can leave macOS
    with a new, empty Keychain (Dec 19, 2026); this is the early warning."""
    if has is None:
        def has(svc):
            return subprocess.run(["/usr/bin/security", "find-generic-password", "-s", svc],
                                  capture_output=True).returncode == 0
    return [s for s in services if not has(s)]


def keychain_report(page, check, services):
    names = [KEYCHAIN_SERVICE] + [s for s in services if isinstance(s, str) and s.strip() and s != KEYCHAIN_SERVICE]
    gone = keychain_missing(names)
    ok = not gone
    note = f"{len(names)} saved keys there" if ok else "missing: " + ", ".join(gone)
    if gone and any(pathlib.Path.home().glob("Library/Keychains/login_renamed_*.keychain-db")):
        note += " (an older Keychain is set aside; copy them back from it)"
    log("Keychain: " + note)
    if not check:
        page.status("keychain", ok, note)


def sync(check: bool) -> int:
    host, cid, secret, skip_albums = load_config()
    page = Page(host, cid, secret)
    try:
        keychain_report(page, check, json.loads(CONFIG.read_text()).get("keychain_check", []))
    except Exception as e:  # never let the warning stop the photos
        log(f"Keychain check failed: {e}")
    try:
        return _sync(page, check, skip_albums)
    except SystemExit as e:
        if not check:
            page.status("photos", False, str(e))
        raise


def _sync(page, check, skip_albums) -> int:
    pool, why, shared = library_pool(skip_albums)
    have = page.ids()
    kept_ids = getattr(page, "kept_ids", set())
    all_keep, added, keep_note = keepers(kept_ids, check)
    gone_ids = getattr(page, "removed_ids", set())
    all_keep = [p for p in all_keep if photo_id(p.uuid) not in gone_ids]
    keep_ps = pick_keepers(all_keep, have, kept_ids, n=KEPT_NIGHTLY)
    keep_ids = {photo_id(p.uuid) for p in keep_ps}
    album_ids = {photo_id(p.uuid) for p in all_keep}
    # The rest of the album waits its turn: never in tonight's random set.
    pool = [p for p in pool if photo_id(p.uuid) not in album_ids and photo_id(p.uuid) not in gone_ids]
    n = min(NIGHTLY, MAX_PHOTOS - len(keep_ps), len(pool))
    left_off = ", ".join(f"{v} {k}" for k, v in sorted(why.items(), key=lambda kv: -kv[1])) or "none"
    log(f"Library: {len(pool)} photos may go up ({len(shared)} from shared albums); left off: {left_off}")
    log(f"Tonight: {len(keep_ps)} of {len(all_keep)} keepers, then {n} at random, replacing the {len(have)} on the kitchen screen now")
    if check:
        log("Check only: nothing sent.")
        return 0
    keep, tonight, skipped = [], {}, 0
    try:
        for p in keep_ps:          # keepers first, every night; one that's up already isn't sent again
            i = photo_id(p.uuid)
            if i in have:
                keep.append(i); tonight[i] = p
                continue
            data, reason = preview_bytes(p)
            if data is None:
                skipped += 1
                continue
            s, b = page.call("PUT", "/" + i, data, "image/jpeg")
            if s == 200:
                keep.append(i); tonight[i] = p
            else:              # 410: removed from the kitchen, so it stays off
                skipped += 1
        n += len(keep)
        for p in pick(pool, have, shared=shared):
            if len(keep) >= n or skipped >= 3 * n:
                break
            i = photo_id(p.uuid)
            if i in have:          # pool ran short of new photos: keep this one up
                keep.append(i)
                tonight[i] = p
                continue
            data, reason = preview_bytes(p)
            if data is None:
                skipped += 1
                continue           # try the next one in the random order
            s, b = page.call("PUT", "/" + i, data, "image/jpeg")
            if s == 200:
                keep.append(i)
                tonight[i] = p
            else:
                skipped += 1
                log(f"the page refused one photo (HTTP {s})")
    finally:
        clean_work_folder()
    if not keep:
        log("No photo could be sent tonight, so last night's stay up.")
        page.status("photos", False, "no photo could be sent, last night's stay up")
        return 1
    gone = [i for i in have if i not in set(keep)]
    for i in gone:
        page.call("DELETE", "/" + i)
    n_shared = sum(1 for i in keep if i in shared)
    s, b = page.call("POST", "/done", json.dumps({"ids": keep, "skipped": skipped, "shared": n_shared,
                                                 "keepers": [i for i in keep if i in keep_ids], "added": sorted(added)}).encode(), "application/json")
    if s != 200:
        log(f"Couldn't save the photo list (HTTP {s}).")
        page.status("photos", False, f"couldn't save the photo list (HTTP {s})")
        return 1
    n_kept = sum(1 for i in keep if i in keep_ids)
    log(f"Done: {len(keep)} on the kitchen screen ({n_kept} keepers, {n_shared} from shared albums), {len(gone)} taken down, {skipped} couldn't be sent.")
    if keep_note:
        page.status("photos", True, f"{len(keep)} photos up; {keep_note}")
    # The town and date line never undoes the photo copy: trouble here is only logged.
    try:
        page_captions(page, tonight)
    except Exception as e:
        log("Couldn't send the town and date lines:", str(e)[:120] or e.__class__.__name__)
    return 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--setup"]:
        return setup()
    if argv and argv[0] not in ("--check",):
        print(__doc__)
        return 2
    return sync(check=argv[:1] == ["--check"])


if __name__ == "__main__":
    sys.exit(main())
