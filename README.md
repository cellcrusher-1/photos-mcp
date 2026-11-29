# photos-mcp

A small Apple Photos connector (read-only except **adding photos to albums**) for Claude (desktop app and Claude Code),
built on [osxphotos](https://github.com/RhetTbull/osxphotos). Replaces the third-party
`osxphotos-mcp`, which fetched unpinned code and could run any osxphotos command.

## Tools

| Tool | What it does |
| --- | --- |
| `search_photos` | Filter by date, text, album, person, keyword, place, favorite, photo/video, has GPS. Returns details, counts per day, never images. |
| `get_photo` | Full details for one photo. |
| `list_albums` | Albums with folder and count. |
| `list_people_and_keywords` | Named people and keywords with counts. |
| `match_to_route` | Sort located photos onto an ordered list of points (relay exchanges, trip stops): nearest segment or nearest point. |
| `pick_photos` | Rank the best photos of named people in a date range: more of them in frame, favorites and Photos' quality score win; skips screenshots, extra burst frames, duplicate copies and near-identical shots; caps photos per day. |
| `add_to_album` | Add up to 200 photos to an album, creating it (and a top-level folder) if needed. Add only. |
| `export_previews` | Small JPEGs (≤2048 px) of up to 100 photos into `~/Pictures/Claude Exports/<folder>/`. |

## What it can't do (by design)

- Remove, delete, edit, tag or move anything in the library. The one change it can make is
  adding photos to an album (`add_to_album`), which macOS asks you to allow the first time
  ("Claude wants to control Photos"). Undo it by deleting the album in Photos; the photos stay.
- Run arbitrary osxphotos commands.
- Write anywhere except `~/Pictures/Claude Exports/`.
- Return hidden photos or Recently Deleted.
- Make network connections: this code never calls the internet (only the Claude app talks to Anthropic).
  The optional nightly kitchen screen photo copy in `extras/kitchen_sync/` is separate and is the one
  piece that does; see its README.

## Privacy

Runs on the Mac. Search results (dates, places, file names, people names) go to Claude
as part of the chat. Images leave the Mac only if Claude opens an exported preview or
you move one somewhere. Previews keep the photo's metadata, including GPS; strip it
before publishing a preview anywhere.

Known limits: `album` search may not match shared albums; Claude Code started from a
terminal may need that terminal app to have Full Disk Access too (`photos-mcp --check`
tells you).

## Install / update

1. uv installed (`uvx --version` works).
2. `git clone https://github.com/cellcrusher-1/photos-mcp.git ~/photos-mcp && cd ~/photos-mcp && ./install.sh`
3. Add the Python path it prints to System Settings → Privacy & Security → Full Disk
   Access. It is a Python used only by this connector (`~/.photos-mcp/python/...`).
4. Quit and reopen Claude.

Update later: `cd ~/photos-mcp && git pull && ./install.sh`. Versions are pinned in
`pyproject.toml` (mcp 2.3.0, osxphotos 0.78.1); bump them only on purpose.

## Tests

`PYTHONPATH=src python3 -m pytest -q tests` (runs anywhere; Photos access is faked).
