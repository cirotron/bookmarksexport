# Browser Bookmark Exporter

A single-file Python CLI that auto-detects installed browser profiles and exports
all bookmarks — title, URL, folder path, date added, browser, and profile — to
CSV, JSON, and/or HTML.

No third-party dependencies. No network access. Everything runs locally against
files already on disk.

## Supported browsers

| Browser  | Windows | macOS | Linux | Source format |
|----------|:-------:|:-----:|:-----:|----------------|
| Chrome   | ✅ | ✅ | ✅ | `Bookmarks` (JSON) |
| Brave    | ✅ | ✅ | ✅ | `Bookmarks` (JSON) |
| Edge     | ✅ | ✅ | ✅ | `Bookmarks` (JSON) |
| Chromium | ✅ | ✅ | ✅ | `Bookmarks` (JSON) |
| Opera    | ✅ | ✅ | ✅ | `Bookmarks` (JSON) |
| Firefox  | ✅ | ✅ | ✅ | `places.sqlite` |

Multiple profiles per browser are detected automatically (`Default`, `Profile 1`,
`Profile 2`, … for Chromium-based browsers; every profile listed in
`profiles.ini` for Firefox).

## Requirements

- Python 3.10 or newer
- Standard library only (`sqlite3`, `json`, `csv`, `argparse`, `configparser`, …)

## Quick start

```bash
# Export everything (all detected browsers) to CSV + JSON + HTML
python bookmark_exporter.py

# See what the tool can find on this machine before exporting anything
python bookmark_exporter.py --list-browsers

# Only specific browsers
python bookmark_exporter.py --browsers Chrome Firefox

# Only specific formats
python bookmark_exporter.py --formats json

# Custom output directory and filename prefix
python bookmark_exporter.py --output ~/exports --prefix my_bookmarks

# Verbose / debug logging (per-profile bookmark counts, skip reasons, etc.)
python bookmark_exporter.py -v
```

Output files are timestamped: `bookmarks_20260615_201531.csv`,
`bookmarks_20260615_201531.json`, `bookmarks_20260615_201531.html`.

## CLI reference

| Argument | Values | Default | Description |
|---|---|---|---|
| `--browsers` | `Chrome Firefox Brave Opera Edge Chromium` | all detected | Restrict the scan to specific browsers |
| `--formats` | `csv json html` | all three | Which output formats to write |
| `--output` | directory path | `.` | Output directory (created if missing) |
| `--prefix` | string | `bookmarks` | Filename stem; timestamp is appended |
| `--list-browsers` | flag | off | Print detected browsers/profiles and exit (no export) |
| `-v`, `--verbose` | flag | off | Enable debug logging |
| `--version` | flag | — | Print version and exit |

## Output formats

### CSV / JSON

Both are flat lists of bookmark records with the same fields:

| Field | Description |
|---|---|
| `title` | Bookmark title |
| `url` | Bookmark URL |
| `folder_path` | Slash-separated folder hierarchy, e.g. `Bookmarks Bar/Dev/Python` |
| `date_added` | ISO-8601 UTC timestamp (ISO 8601, blank if unavailable) |
| `browser` | `Chrome`, `Firefox`, `Brave`, `Opera`, `Edge`, or `Chromium` |
| `profile` | Profile display name (e.g. `Default`, `Work`) |

JSON wraps the list with a little metadata:

```json
{
  "exported_at": "2026-06-15T20:15:31+00:00",
  "count": 21750,
  "bookmarks": [
    {
      "title": "Example",
      "url": "https://example.com",
      "folder_path": "Bookmarks Bar/Dev",
      "date_added": "2014-10-06T07:39:06.388201+00:00",
      "browser": "Chrome",
      "profile": "Default"
    }
  ]
}
```

### HTML

Standard [Netscape Bookmark File](https://en.wikipedia.org/wiki/Bookmark_file)
format — the same format every browser uses for its own import/export. Folder
hierarchy is rebuilt as nested `<DL>` trees, grouped first by browser, then by
profile, then by the original folder path. The file can be re-imported into any
browser's bookmark manager.

## How detection works

The tool never asks the OS or browser for its data directory — it knows the
conventional path for each browser on each platform and checks whether it
exists. See [ARCHITECTURE.md](ARCHITECTURE.md) for the full path table and the
profile-discovery logic, including the Opera-specific quirk where the profile
directory has no `Default/` subdirectory.

## Notes on Firefox

Firefox bookmarks live in a SQLite database (`places.sqlite`) that Firefox
keeps locked while running. To avoid lock contention or corrupting a live
database, the tool always copies the file to a temporary location first and
opens that copy read-only — the original is never touched.

## Troubleshooting

- **"No bookmarks found"** — run with `--list-browsers` first. A browser can be
  installed but show "(no profiles found)" if it has never had a bookmark
  saved (its `Bookmarks` file / `places.sqlite` doesn't exist yet).
- **A profile is missing** — for Chromium browsers, the tool only recognizes
  `Default` and `Profile N` directory names; a renamed or non-standard profile
  directory won't be picked up automatically.
- **Garbled characters in the terminal** — this is usually a terminal codepage
  issue, not a data problem. CSV/JSON/HTML files are written as UTF-8
  regardless of what the console displays.

## Project docs

- [ARCHITECTURE.md](ARCHITECTURE.md) — internal design, data flow, module breakdown
- [CHANGELOG.md](CHANGELOG.md) — version history
- [TODO.md](TODO.md) — known limitations and ideas for future work
- [DEVLOG.md](DEVLOG.md) — development notes and decisions made along the way
