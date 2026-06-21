# TODO

Known limitations and ideas for future work, roughly grouped. Nothing here is
committed — pull from this list when there's a concrete need, rather than
building ahead of one.

## Browser support

- [ ] Vivaldi (Chromium-based; likely just a new `BROWSER_DIRS` entry —
  standard `Default`/`Profile N` layout).
- [ ] Arc (Chromium-based, macOS-only so far).
- [ ] Safari (`~/Library/Safari/Bookmarks.plist`) — different format
  entirely; would need a `plistlib`-based reader (stdlib, so still
  dependency-free).
- [ ] Tor Browser (Firefox-based; same `places.sqlite` reader should work,
  just needs its install path added).
- [ ] Custom/renamed Chromium profile directories — currently only
  `Default` and `Profile N` are recognized; arbitrary profile directory
  names are skipped.

## Data fidelity

- [ ] Bookmark separators (Firefox `type = 3`) are currently dropped
  entirely; could be preserved as a marker if a faithful re-import matters.
- [ ] Favicons are not extracted (available in `moz_favicons` for Firefox,
  and as separate cache files for Chromium browsers).
- [ ] Firefox tags (`moz_tags` / `moz_bookmarks` type 4) aren't exported.
- [ ] Chromium "meta_info" (e.g. notes some sync clients attach) isn't read.

## Cross-browser features

- [ ] Deduplication: collapse the same URL bookmarked in multiple
  browsers/profiles into one record with a list of sources, as an optional
  mode.
- [ ] Diff mode: compare two exports (e.g. before/after a profile migration)
  and report added/removed/moved bookmarks.
- [ ] Date-range and keyword/regex filtering at export time.

## Output formats

- [ ] Markdown export (flat or nested list, for note-taking tools).
- [ ] Streaming writes for CSV/JSON so very large profiles (100k+ bookmarks)
  don't need the full list resident in memory at once — currently
  `collect()` materializes everything before any exporter runs.

## Robustness

- [ ] Detect and report locked/in-use `Bookmarks` JSON files distinctly from
  "file not found" (currently both surface as a logged error and an empty
  result for that profile).
- [ ] Encrypted/managed profiles (e.g. enterprise-policy Chrome profiles with
  restricted bookmark sync) haven't been tested.

## Testing & packaging

- [ ] Unit tests against small fixture `Bookmarks` JSON and `places.sqlite`
  files (no real browser installation required to run CI).
- [ ] `pyproject.toml` + console-script entry point so the tool can be
  installed as `bookmark-export` rather than invoked via `python
  bookmark_exporter.py`.
- [ ] GitHub Actions matrix across Windows/macOS/Linux and Python 3.10–3.13.

## CLI

- [ ] `--dry-run` to print counts per browser/profile without writing files.
- [ ] `--dedupe` flag wiring up the deduplication mode above once it exists.
- [ ] Exit with a non-zero status code when *every* requested browser fails
  to produce results that the user explicitly named.
