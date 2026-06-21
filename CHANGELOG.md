# Changelog

All notable changes to this project are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project follows [Semantic Versioning](https://semver.org/).

## [Unreleased]

Nothing yet.

## [1.0.0] - 2026-06-15

### Added

- Initial release of `bookmark_exporter.py`, a single-file, stdlib-only CLI.
- Auto-detection of browser profiles on Windows, macOS, and Linux for:
  Chrome, Brave, Edge, Chromium, Opera (Chromium-based `Bookmarks` JSON), and
  Firefox (`places.sqlite`).
- Multi-profile support: `Default` / `Profile N` for Chromium-based browsers,
  and every profile listed in `profiles.ini` for Firefox.
- Folder hierarchy preserved end-to-end as a slash-separated `folder_path`
  (e.g. `Bookmarks Bar/Dev/Python`).
- Export to CSV, JSON, and HTML (standard Netscape Bookmark File format with
  real nested folders, re-importable into any browser).
- Per-record metadata: title, URL, folder path, date added (UTC, ISO 8601),
  browser name, and profile name.
- Command-line interface (`--browsers`, `--formats`, `--output`, `--prefix`,
  `--list-browsers`, `--verbose`, `--version`).
- Logging to stderr with per-profile bookmark counts and skip reasons.
- Firefox reads are done from a temporary copy of `places.sqlite`, opened
  read-only, so a running Firefox instance is never locked or modified.
