# Architecture

`bookmark_exporter.py` is intentionally a single file. It's organized top to
bottom as a pipeline: **detect → read → collect → export**. This document
describes each stage and the reasoning behind the non-obvious decisions.

## Pipeline overview

```
            ┌─────────────────┐
 BROWSER_DIRS (per-OS paths)   │
            └────────┬─────────┘
                     ▼
   chromium_profiles() / firefox_profiles()   ── profile discovery
                     ▼
 read_chromium_bookmarks() / read_firefox_bookmarks()  ── parsing → Bookmark[]
                     ▼
                 collect()                      ── fan-out across browsers
                     ▼
       export_csv() / export_json() / export_html()
```

Everything downstream of `collect()` operates on a flat `list[Bookmark]` —
the folder hierarchy is carried as a single `folder_path` string
(`"Bookmarks Bar/Dev/Python"`), not as a nested structure. This keeps the
CSV/JSON exporters trivial; only the HTML exporter needs the hierarchy back
as a tree, so it rebuilds one from the flat string at export time
(see [HTML export](#html-export-_hnode-tree) below).

## Data model

```python
@dataclass
class Bookmark:
    title: str
    url: str
    folder_path: str
    date_added: Optional[datetime]
    browser: str
    profile: str
```

`bookmark_exporter.py:35-51`. One dataclass is shared by every browser's
parser and every exporter — Chromium and Firefox readers both normalize their
very different source formats down to this one shape before anything else
touches the data.

## Browser path table

`BROWSER_DIRS` (`bookmark_exporter.py:67-99`) is a static
`dict[browser][os] -> list[Path]` of conventional install locations. The tool
does not query the registry, Spotlight, or any package manager — it simply
checks whether the conventional path exists. This is reliable in practice
because all six browsers use fixed, well-documented profile locations.

Each OS maps to **a list** of candidate paths (not just one) so that
alternate install locations (e.g. an Opera installed via a package manager
vs. the official installer) can be added later without changing the lookup
code — `collect()` already iterates over every path in the list.

### The Opera exception

Every Chromium-based browser except Opera stores profiles as subdirectories
of a "User Data" directory (`User Data/Default/Bookmarks`,
`User Data/Profile 1/Bookmarks`, …). Opera's base path (e.g.
`%APPDATA%\Opera Software\Opera Stable` on Windows) **is** the profile
directory — `Bookmarks` sits directly inside it, with no `Default/`
subdirectory.

`chromium_profiles()` (`bookmark_exporter.py:146-174`) handles this by
checking for `Bookmarks` directly in the given base path first, before
falling back to scanning for `Default/` and `Profile N/` subdirectories:

```python
if (user_data / "Bookmarks").exists():
    return [(user_data, "Default")]
```

This means the same function transparently supports both layouts — adding a
new single-profile-layout browser requires no new code, just a `BROWSER_DIRS`
entry whose path resolves to the profile directory itself.

## Chromium parser

Chrome, Brave, Edge, Chromium, and Opera all share the same `Bookmarks` JSON
schema: a tree under `roots`, with `bookmark_bar`, `other`, and `synced` as
the three top-level containers.

`_walk_chromium_node()` (`bookmark_exporter.py:220-247`) recursively walks
this tree:

- `type == "url"` → emit a `Bookmark`, using the accumulated folder path
- `type == "folder"` → append the folder's `name` to the path and recurse
  into `children`

`_CHROME_ROOTS` (`bookmark_exporter.py:251-255`) maps the three internal root
keys to human-readable folder names (`"Bookmarks Bar"`, `"Other Bookmarks"`,
`"Mobile Bookmarks"`) so the exported `folder_path` reads naturally instead of
exposing Chrome's internal key names.

Profile display names come from each profile's `Preferences` file
(`_profile_display_name()`, `bookmark_exporter.py:131-143`) — this is what
lets the exported `profile` column show something like `"Work"` instead of
the directory name `Profile 1`.

### Timestamps

Chrome stores `date_added` as **microseconds since 1601-01-01** (the Windows
FILETIME epoch, inherited from WebKit). `_chrome_ts()`
(`bookmark_exporter.py:107-114`) converts this to a UTC `datetime` by
subtracting the offset between the 1601 and 1970 epochs
(11,644,473,600 seconds) before handing it to `datetime.fromtimestamp`.

## Firefox parser

Firefox stores bookmarks relationally in `places.sqlite`, not as a single
JSON blob. `read_firefox_bookmarks()` (`bookmark_exporter.py:288-369`):

1. **Copies `places.sqlite` to a temp file** before opening it. Firefox holds
   the live database open (and may be using WAL mode) while running; reading
   the original file directly risks lock contention or, in the worst case,
   reading a torn/partial page mid-write. Working from a copy, opened
   `?mode=ro`, sidesteps this entirely and never touches the user's real
   profile.
2. **Loads all folders into memory first**
   (`SELECT id, title, parent FROM moz_bookmarks WHERE type = 2`) into a
   `dict[id -> (title, parent_id)]`.
3. **Walks the parent chain** for each bookmark's containing folder
   (`_folder_path()`, `bookmark_exporter.py:325-339`) up to the root,
   collecting folder titles, then reverses the list to get root-to-leaf
   order. A `seen` set guards against any cyclical parent chain so this can
   never infinite-loop on malformed data.
4. **Queries bookmarks** (`type = 1`) joined against `moz_places` for the
   URL, explicitly excluding `place:` URIs (Firefox's internal virtual
   "queries" — saved searches like "Most Visited", not real bookmarks).

Loading all folders up front rather than recursively querying per-bookmark
turns what would be O(bookmarks × depth) queries into a single query plus
in-memory dictionary lookups — meaningful on profiles with tens of thousands
of bookmarks.

### Timestamps

Firefox stores `dateAdded` as microseconds since the **Unix epoch** directly
— no offset needed, just a division by 1,000,000 (`_firefox_ts()`,
`bookmark_exporter.py:117-124`).

## Profile discovery

- `chromium_profiles()` — see [The Opera exception](#the-opera-exception)
  above.
- `firefox_profiles()` (`bookmark_exporter.py:177-213`) — parses
  `profiles.ini` with `configparser`, resolving each profile's `Path` (which
  may be relative or absolute, per `IsRelative`) and keeping only entries
  whose directory actually contains a `places.sqlite`. If `profiles.ini` is
  missing or yields nothing, it falls back to scanning the base directory for
  any subdirectory containing `places.sqlite`.

Both discovery functions return `list[tuple[Path, str]]` — `(profile_dir,
display_name)` — which is exactly what the corresponding reader function
needs.

## Collection (`collect()`)

`bookmark_exporter.py:376-401` is the fan-out point: for each requested
browser, for each candidate base path that exists, for each profile
discovered in that base path, call the appropriate reader and extend one flat
list. A browser/profile that yields zero bookmarks (uninitialized profile, or
a browser that's installed but has never had a bookmark saved) is not an
error — it's just an empty contribution to the list, logged at `DEBUG`/`INFO`
rather than raised.

## Exporters

### CSV / JSON

Both are a direct serialization of `Bookmark.as_dict()`
(`bookmark_exporter.py:43-51`) over the flat list — no tree logic needed,
since `folder_path` is already a single string field.

### HTML export: `_HNode` tree

The Netscape Bookmark format *requires* real nested `<DL>` elements per
folder — a flat list of links with a `folder_path` attribute isn't valid
output and wouldn't survive re-import into a browser. `export_html()`
(`bookmark_exporter.py:473-494`) rebuilds a tree for this purpose only:

1. Each bookmark's path is reconstructed as
   `[browser, profile, *folder_path.split("/")]` — so the HTML groups first
   by browser, then by profile, then by the original folder structure.
2. `_insert_bm()` (`bookmark_exporter.py:441-447`) walks/creates `_HNode`
   children along that path and appends the bookmark to the leaf.
3. `_render_tree()` (`bookmark_exporter.py:450-470`) recursively emits
   `<DT><H3>folder</H3><DL><p>...</DL><p>` for each child node, and
   `<DT><A HREF=...>` for each bookmark in the current node.

This tree is built fresh on every `export_html()` call and discarded
afterward — it's not part of the shared `Bookmark` model because nothing else
needs it.

## Error handling philosophy

Per-profile and per-browser failures are caught and logged, not raised: a
corrupt `Bookmarks` JSON file, an unreadable `places.sqlite`, or a
permissions error listing profiles should not abort the whole export when
other browsers/profiles are fine. `collect()` always returns whatever it
could read; `main()` only treats a *fully empty* result as a (non-fatal)
warning.

## Extensibility

- **A new Chromium-based browser** (e.g. Vivaldi): add one entry to
  `BROWSER_DIRS` with its per-OS path(s) and add the name to the
  `--browsers` choices. If its profile layout matches the standard
  `Default/Profile N` pattern, no other code changes are needed.
- **A new output format**: add a function with the signature
  `(bms: list[Bookmark], path: Path) -> None` and register it in the
  `exporters` dict in `main()` (`bookmark_exporter.py:644`).
- **A wholly new browser family** (not Chromium- or Gecko-based): needs its
  own reader function returning `list[Bookmark]`, plus a branch in
  `collect()` to call it.
