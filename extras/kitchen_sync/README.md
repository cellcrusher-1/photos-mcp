# Kitchen screen photos (optional extra)

Each night at 3:07 AM this puts a fresh random set of 300 photos from the
whole Photos library and every shared album on the family page's kitchen
screen, and takes down last night's set. Up to 100 of the 300 come from shared
albums (yours and the ones you joined); the library fills the rest. Not part of the connector: the connector still makes no network
connections. This script is the only piece that does, and only to the family
page's photo entrance, with its own key.

What never goes up:

- Videos, screenshots, hidden photos and Recently Deleted.
- Photos sent to you in Messages ("Shared with You") and shared moments.
- Photos that Photos tags as documents, receipts, text, paper, cards, screens
  and the like (`SKIP_LABELS`), PNG and GIF images, images under 800 px on a
  side, and the extra shots of a burst.
- Any album you name, shared or not: add its exact name to `"skip_albums"` in
  `~/.photos-mcp/kitchen-sync.json`, for example `"skip_albums": ["Work", "Receipts"]`.

How it sends:

- A JPEG preview (2048 px) of each photo, named by a one-way hash, never the
  file name. The family page strips location, camera, dates and captions on
  arrival.
- Photos that weren't up last night are picked first. If a preview can't be
  made (for example, a photo only in iCloud), it tries the next one.
- 300 in and 300 out a night stays inside Cloudflare KV's free daily limits.
- The key lives in your Keychain ("family-base-kitchen-sync"), never in a file.

Setup, once, on the Mac Studio (after `git pull`):

1. On the family page's kitchen preview, tap **Show the Mac setup command**
   and follow it (`kitchen_sync.py --setup`).
2. `~/.photos-mcp/venv/bin/python ~/photos-mcp/extras/kitchen_sync/kitchen_sync.py --check`
   shows how many photos may go up and how many each filter leaves off.
3. `~/photos-mcp/extras/kitchen_sync/install.sh`

The Mac needs to be on and you logged in at 3:07 AM (the Keychain is locked at
the login screen). Log: `~/Library/Logs/kitchen-sync.log`. Stop it:
`install.sh --remove`.

## Town and date

Each photo on the kitchen screen gets one line in the corner, the town and the
date it was taken, like "Leavenworth · Jun 14, 2019". Both come from the
photo's own Photos details, on the Mac, at town level only (never a street or
GPS); a part Photos doesn't know is left out. No description and no AI
service: "I don't need a description of the photos. I can clearly see it."

The morning brief: when the photo copy has trouble, the script tells the family
page (the "photos" job line), so the brief can say so. A good night's line says
how many photos came from shared albums.

## Keepers

The Photos album **Kitchen keepers** holds the photos that always come back.
Each night 200 of them go up, ones that weren't up the night before first, so
the whole album comes round in turn; the fresh random set of 300 fills the
rest. Add on the kitchen slideshow puts a photo in the album that night (add
only) and it goes up that night. To take a keeper off for good, take it out
of the album and tap Remove on the kitchen (Remove always wins).

A **shared** album named Kitchen keepers counts too, so Jill (or anyone it's
shared with) can add keepers from a phone: Share > Add to Shared Album >
Kitchen keepers. Its photos rotate with the rest; they don't count toward the
100-a-night cap on shared photos.
