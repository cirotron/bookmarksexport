# Dev Log

Notes on decisions made while building and verifying `bookmark_exporter.py`,
and on real-world quirks discovered during testing. Background/rationale that
isn't obvious from the code alone — see [ARCHITECTURE.md](ARCHITECTURE.md)
for the structural description of how the pieces fit together.

## 2026-06-15 — Initial build

**Stdlib-only constraint.** The brief called for standard library wherever
possible. The two non-trivial reads (Chromium's `Bookmarks` JSON and
Firefox's `places.sqlite`) both have stdlib-native solutions (`json`,
`sqlite3`), so the whole tool ended up with zero third-party dependencies.
That also means no `requirements.txt` / virtualenv is needed to run it —
any Python 3.10+ interpreter works.

**One shared `Bookmark` dataclass.** Chrome's JSON tree and Firefox's
relational schema are structurally very different. Normalizing both into the
same flat record (`title`, `url`, `folder_path`, `date_added`, `browser`,
`profile`) immediately as each is parsed means every exporter is
browser-agnostic — they never need to know whether a record came from a
JSON file or a SQLite database.

**`folder_path` as a flat string, not a tree.** Carrying the hierarchy as a
single slash-joined string (`"Bookmarks Bar/Dev/Python"`) rather than a
nested structure keeps `Bookmark` a flat, CSV/JSON-friendly record. The
tradeoff is that the HTML exporter has to rebuild a tree from that string at
export time (`_HNode` / `_insert_bm` / `_render_tree`) — a deliberate
"parse once, lose the tree, rebuild only where needed" tradeoff rather than
threading a tree type through the whole pipeline for the one consumer that
actually needs it.

**Two different timestamp epochs.** Chrome/Chromium stores `date_added` as
microseconds since 1601-01-01 (the FILETIME epoch — inherited from WebKit on
Windows). Firefox stores `dateAdded` as microseconds since the Unix epoch.
Mixing these up silently produces *plausible but wrong* dates (off by ~369
years) rather than an obvious error, so the two conversions were written and
sanity-checked against known bookmark dates before trusting them, instead of
assuming they were the same unit.

**Why `places.sqlite` is copied before reading.** Firefox keeps this
database open (and frequently in WAL mode) the entire time it's running.
Opening the live file directly risks lock contention, and a hard read of a
WAL-mode database without going through SQLite's own locking can return
inconsistent results. Copying to a temp file and opening *that* copy with
`?mode=ro` sidesteps both problems and guarantees the user's real profile is
never written to, regardless of what query runs against it.

## 2026-06-15 — Verification against real installed browsers

Ran `--list-browsers` and a full export against an actual Windows machine to
sanity-check the detection logic against real installs rather than only
synthetic data. Three things came up that look like bugs at first glance but
are actually correct behavior:

- **Opera's profile layout is flat.** Initial `chromium_profiles()` only
  looked for `Default/Bookmarks` and `Profile N/Bookmarks` under the given
  base path — which works for Chrome/Brave/Edge/Chromium, but found nothing
  for Opera. Checked Opera's actual directory contents on disk and found
  `Bookmarks` sitting directly in `Opera Stable/`, with no `Default/`
  subdirectory at all. Fixed by checking for `(user_data / "Bookmarks")`
  first, before assuming the standard layout. See
  [ARCHITECTURE.md § The Opera exception](ARCHITECTURE.md#the-opera-exception).

- **Brave showed "no profiles found" — `User Data` was empty.** Confirmed by
  listing the directory directly: zero entries. This means Brave is
  installed but has never been launched/initialized (no profile has been
  created yet), not a bug in the detection code. Empty result is correct.

- **Edge showed "no profiles found" — `Default/` exists but has no
  `Bookmarks` file.** Edge has been run (the profile directory exists with
  60+ items: history, autofill, etc.) but no bookmark has ever been saved, so
  Chromium never created the `Bookmarks` file. Again, an empty result is the
  correct answer, not a parsing failure.

Takeaway: "browser installed" and "browser has a `Bookmarks`/`places.sqlite`
file" are different conditions, and the tool needs to treat the gap between
them as a normal, silent case — not log it as a warning or error.

**Full export sanity check.** Ran a real export across Chrome (21,746
bookmarks) and Firefox (4 bookmarks) — 21,750 total. Spot-checked:

- CSV header and first rows had the expected six columns, correct
  `folder_path` (`Bookmarks Bar/Barra de favoritos`, confirming non-English
  folder names round-trip correctly).
- JSON top-level shape (`exported_at`, `count`, `bookmarks`) and a sampled
  record's `date_added` parsed to a real, plausible date.
- HTML had the expected nested `<DT><H3>` / `<DL><p>` structure, three
  levels deep (browser → profile → folder), and `ADD_DATE` attributes
  present on link entries.

**Accented characters looked broken in the terminal — turned out to be a
display artifact, not a data bug.** A sampled JSON title containing
"Supercómputo" printed with replacement characters when echoed through the
shell. The JSON file itself is written with `ensure_ascii=False` and UTF-8
encoding, so the data on disk is correct; the mangling was the terminal's
codepage, not the export. Worth remembering before chasing what looks like
an encoding bug in this codebase — check the file's actual bytes before
assuming the writer is at fault.
