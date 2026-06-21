#!/usr/bin/env python3
"""
Browser Bookmark Exporter
Exports bookmarks from Firefox, Chrome, Brave, Opera, Edge, and Chromium.
Outputs CSV, JSON, and HTML with full folder hierarchy preserved.
Requires Python 3.10+. Uses only the standard library.
"""

import argparse
import configparser
import csv
import json
import logging
import os
import platform
import shutil
import sqlite3
import sys
import textwrap
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

__version__ = "1.0.0"

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class Bookmark:
    title: str
    url: str
    folder_path: str          # slash-separated hierarchy, e.g. "Bookmarks Bar/Dev/Python"
    date_added: Optional[datetime]
    browser: str
    profile: str

    def as_dict(self) -> dict:
        return {
            "title": self.title,
            "url": self.url,
            "folder_path": self.folder_path,
            "date_added": self.date_added.isoformat() if self.date_added else "",
            "browser": self.browser,
            "profile": self.profile,
        }


# ---------------------------------------------------------------------------
# Platform-aware base paths
# ---------------------------------------------------------------------------

_OS = platform.system()  # 'Windows' | 'Darwin' | 'Linux'
_HOME = Path.home()
_LOCAL = Path(os.environ.get("LOCALAPPDATA", ""))
_ROAMING = Path(os.environ.get("APPDATA", ""))

# Each value is a list so we can try multiple locations in order.
# For Chromium-family browsers the path is the "User Data" directory that
# contains profile sub-directories (Default/, Profile 1/, …).
# Opera is special: on all platforms its base path IS the profile directory.
BROWSER_DIRS: dict[str, dict[str, list[Path]]] = {
    "Chrome": {
        "Windows": [_LOCAL / "Google" / "Chrome" / "User Data"],
        "Darwin":  [_HOME / "Library" / "Application Support" / "Google" / "Chrome"],
        "Linux":   [_HOME / ".config" / "google-chrome"],
    },
    "Brave": {
        "Windows": [_LOCAL / "BraveSoftware" / "Brave-Browser" / "User Data"],
        "Darwin":  [_HOME / "Library" / "Application Support" / "BraveSoftware" / "Brave-Browser"],
        "Linux":   [_HOME / ".config" / "BraveSoftware" / "Brave-Browser"],
    },
    "Opera": {
        # Opera's base IS the profile directory (no Default/ sub-dir)
        "Windows": [_ROAMING / "Opera Software" / "Opera Stable"],
        "Darwin":  [_HOME / "Library" / "Application Support" / "com.operasoftware.Opera"],
        "Linux":   [_HOME / ".config" / "opera"],
    },
    "Edge": {
        "Windows": [_LOCAL / "Microsoft" / "Edge" / "User Data"],
        "Darwin":  [_HOME / "Library" / "Application Support" / "Microsoft Edge"],
        "Linux":   [_HOME / ".config" / "microsoft-edge"],
    },
    "Chromium": {
        "Windows": [_LOCAL / "Chromium" / "User Data"],
        "Darwin":  [_HOME / "Library" / "Application Support" / "Chromium"],
        "Linux":   [_HOME / ".config" / "chromium"],
    },
    "Firefox": {
        "Windows": [_ROAMING / "Mozilla" / "Firefox"],
        "Darwin":  [_HOME / "Library" / "Application Support" / "Firefox"],
        "Linux":   [_HOME / ".mozilla" / "firefox"],
    },
}

ALL_BROWSERS = list(BROWSER_DIRS)

# ---------------------------------------------------------------------------
# Timestamp helpers
# ---------------------------------------------------------------------------

def _chrome_ts(us: int) -> Optional[datetime]:
    """Microseconds since 1601-01-01 → UTC datetime."""
    if not us:
        return None
    try:
        return datetime.fromtimestamp(us / 1_000_000 - 11_644_473_600, tz=timezone.utc)
    except (OSError, OverflowError, ValueError):
        return None


def _firefox_ts(us: int) -> Optional[datetime]:
    """Microseconds since Unix epoch → UTC datetime."""
    if not us:
        return None
    try:
        return datetime.fromtimestamp(us / 1_000_000, tz=timezone.utc)
    except (OSError, OverflowError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Profile discovery
# ---------------------------------------------------------------------------

def _profile_display_name(profile_dir: Path, fallback: str) -> str:
    """Read the human name from Chromium's Preferences file."""
    prefs = profile_dir / "Preferences"
    if prefs.exists():
        try:
            with prefs.open(encoding="utf-8") as f:
                data = json.load(f)
            name = data.get("profile", {}).get("name", "")
            if name:
                return name
        except Exception:
            pass
    return fallback


def chromium_profiles(user_data: Path) -> list[tuple[Path, str]]:
    """
    Return (profile_dir, display_name) pairs for a Chromium user-data directory.
    Handles both the standard Chrome layout (User Data/Default/) and the Opera
    layout where the given path is itself the profile directory.
    """
    if not user_data.exists():
        return []

    # Opera / single-profile: the base directory contains Bookmarks directly.
    if (user_data / "Bookmarks").exists():
        return [(user_data, "Default")]

    results: list[tuple[Path, str]] = []

    # Default profile
    default = user_data / "Default"
    if default.is_dir() and (default / "Bookmarks").exists():
        results.append((default, _profile_display_name(default, "Default")))

    # Numbered profiles: Profile 1, Profile 2, …
    try:
        for entry in sorted(user_data.iterdir()):
            if entry.is_dir() and entry.name.startswith("Profile ") and (entry / "Bookmarks").exists():
                results.append((entry, _profile_display_name(entry, entry.name)))
    except PermissionError as exc:
        log.warning("Cannot list profiles in %s: %s", user_data, exc)

    return results


def firefox_profiles(base: Path) -> list[tuple[Path, str]]:
    """Return (profile_dir, name) pairs found in a Firefox base directory."""
    if not base.exists():
        return []

    results: list[tuple[Path, str]] = []
    ini = base / "profiles.ini"

    if ini.exists():
        cfg = configparser.ConfigParser()
        try:
            cfg.read(ini, encoding="utf-8")
        except Exception as exc:
            log.warning("Cannot parse profiles.ini at %s: %s", ini, exc)
        else:
            for section in cfg.sections():
                if not section.startswith("Profile"):
                    continue
                raw_path = cfg.get(section, "Path", fallback=None)
                name = cfg.get(section, "Name", fallback=section)
                is_rel = cfg.getboolean(section, "IsRelative", fallback=True)
                if not raw_path:
                    continue
                pdir = (base / raw_path) if is_rel else Path(raw_path)
                if pdir.exists() and (pdir / "places.sqlite").exists():
                    results.append((pdir, name))

    # Fallback: scan for directories that contain places.sqlite
    if not results:
        try:
            for entry in base.iterdir():
                if entry.is_dir() and (entry / "places.sqlite").exists():
                    results.append((entry, entry.name))
        except PermissionError:
            pass

    return results


# ---------------------------------------------------------------------------
# Chromium bookmark parser
# ---------------------------------------------------------------------------

def _walk_chromium_node(
    node: dict,
    folder: str,
    browser: str,
    profile: str,
) -> list[Bookmark]:
    """Recursively parse a single node in Chrome's Bookmarks JSON tree."""
    out: list[Bookmark] = []
    node_type = node.get("type", "")
    name = node.get("name") or ""

    if node_type == "url":
        out.append(
            Bookmark(
                title=name,
                url=node.get("url") or "",
                folder_path=folder,
                date_added=_chrome_ts(int(node.get("date_added") or 0)),
                browser=browser,
                profile=profile,
            )
        )
    elif node_type == "folder":
        child_folder = f"{folder}/{name}" if folder else name
        for child in node.get("children") or []:
            out.extend(_walk_chromium_node(child, child_folder, browser, profile))

    return out


# Root keys in Chrome's Bookmarks file and their display names
_CHROME_ROOTS = {
    "bookmark_bar": "Bookmarks Bar",
    "other": "Other Bookmarks",
    "synced": "Mobile Bookmarks",
}


def read_chromium_bookmarks(
    profile_dir: Path,
    browser: str,
    profile: str,
) -> list[Bookmark]:
    bfile = profile_dir / "Bookmarks"
    try:
        with bfile.open(encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as exc:
        log.error("Corrupt Bookmarks file %s: %s", bfile, exc)
        return []
    except OSError as exc:
        log.error("Cannot open %s: %s", bfile, exc)
        return []

    roots = data.get("roots") or {}
    out: list[Bookmark] = []
    for key, label in _CHROME_ROOTS.items():
        if key in roots:
            out.extend(_walk_chromium_node(roots[key], label, browser, profile))

    log.info("  %-12s | %-20s | %d bookmarks", browser, profile, len(out))
    return out


# ---------------------------------------------------------------------------
# Firefox bookmark parser
# ---------------------------------------------------------------------------

def read_firefox_bookmarks(profile_dir: Path, profile: str) -> list[Bookmark]:
    """
    Read bookmarks from Firefox's places.sqlite.
    The database is copied to a temp file first to avoid locking issues when
    Firefox is running.
    """
    src = profile_dir / "places.sqlite"
    if not src.exists():
        log.debug("No places.sqlite in %s", profile_dir)
        return []

    tmp: Optional[Path] = None
    try:
        fd, tmp_str = tempfile.mkstemp(suffix=".sqlite")
        os.close(fd)
        tmp = Path(tmp_str)
        shutil.copy2(src, tmp)
    except OSError as exc:
        log.error("Cannot copy Firefox DB %s: %s", src, exc)
        if tmp and tmp.exists():
            tmp.unlink(missing_ok=True)
        return []

    out: list[Bookmark] = []
    try:
        # Open read-only to avoid any WAL writes
        con = sqlite3.connect(f"file:{tmp}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        cur = con.cursor()

        # Build folder map: id → (title, parent_id)
        cur.execute("SELECT id, title, parent FROM moz_bookmarks WHERE type = 2")
        folders: dict[int, tuple[str, int]] = {
            int(row["id"]): (row["title"] or "", int(row["parent"] or 0))
            for row in cur.fetchall()
        }

        def _folder_path(fid: int) -> str:
            parts: list[str] = []
            seen: set[int] = set()
            cur_id = fid
            while cur_id and cur_id not in seen:
                seen.add(cur_id)
                entry = folders.get(cur_id)
                if entry is None:
                    break
                title, parent = entry
                if title:
                    parts.append(title)
                cur_id = parent
            parts.reverse()
            return "/".join(parts)

        cur.execute(
            """
            SELECT b.title, b.parent, b.dateAdded, p.url
            FROM   moz_bookmarks b
            JOIN   moz_places p ON b.fk = p.id
            WHERE  b.type = 1
              AND  p.url NOT LIKE 'place:%'
            """
        )
        for row in cur.fetchall():
            out.append(
                Bookmark(
                    title=row["title"] or "",
                    url=row["url"] or "",
                    folder_path=_folder_path(int(row["parent"] or 0)),
                    date_added=_firefox_ts(int(row["dateAdded"] or 0)),
                    browser="Firefox",
                    profile=profile,
                )
            )
        con.close()
    except sqlite3.Error as exc:
        log.error("SQLite error reading %s: %s", src, exc)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)

    log.info("  %-12s | %-20s | %d bookmarks", "Firefox", profile, len(out))
    return out


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------

def collect(browsers: Optional[list[str]] = None) -> list[Bookmark]:
    """Auto-detect installed browsers and return all bookmarks."""
    targets = browsers if browsers is not None else ALL_BROWSERS
    all_bm: list[Bookmark] = []

    for browser in targets:
        paths = BROWSER_DIRS.get(browser, {}).get(_OS, [])
        installed = False

        for base in paths:
            if not base.exists():
                continue
            installed = True
            log.info("Scanning %s → %s", browser, base)

            if browser == "Firefox":
                for pdir, pname in firefox_profiles(base):
                    all_bm.extend(read_firefox_bookmarks(pdir, pname))
            else:
                for pdir, pname in chromium_profiles(base):
                    all_bm.extend(read_chromium_bookmarks(pdir, browser, pname))

        if not installed:
            log.debug("%s: not found on this system", browser)

    return all_bm


# ---------------------------------------------------------------------------
# Exporters
# ---------------------------------------------------------------------------

_CSV_FIELDS = ["title", "url", "folder_path", "date_added", "browser", "profile"]


def export_csv(bms: list[Bookmark], path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=_CSV_FIELDS)
        w.writeheader()
        for bm in bms:
            w.writerow(bm.as_dict())
    log.info("CSV  → %s  (%d rows)", path, len(bms))


def export_json(bms: list[Bookmark], path: Path) -> None:
    payload = {
        "exported_at": datetime.now(tz=timezone.utc).isoformat(),
        "count": len(bms),
        "bookmarks": [bm.as_dict() for bm in bms],
    }
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    log.info("JSON → %s  (%d entries)", path, len(bms))


# --- HTML export: builds a proper nested Netscape bookmark file ---

@dataclass
class _HNode:
    """Internal tree node used to build the nested HTML structure."""
    name: str
    children: dict[str, "_HNode"] = field(default_factory=dict)
    bookmarks: list[Bookmark] = field(default_factory=list)


def _insert_bm(root: _HNode, path_parts: list[str], bm: Bookmark) -> None:
    node = root
    for part in path_parts:
        if part not in node.children:
            node.children[part] = _HNode(name=part)
        node = node.children[part]
    node.bookmarks.append(bm)


def _render_tree(node: _HNode, depth: int = 0) -> list[str]:
    pad = "    " * depth
    lines: list[str] = []

    for bm in node.bookmarks:
        add_date = (
            f' ADD_DATE="{int(bm.date_added.timestamp())}"'
            if bm.date_added
            else ""
        )
        lines.append(
            f'{pad}<DT><A HREF="{_esc(bm.url)}"{add_date}>{_esc(bm.title)}</A>'
        )

    for child in node.children.values():
        lines.append(f'{pad}<DT><H3>{_esc(child.name)}</H3>')
        lines.append(f'{pad}<DL><p>')
        lines.extend(_render_tree(child, depth + 1))
        lines.append(f'{pad}</DL><p>')

    return lines


def export_html(bms: list[Bookmark], path: Path) -> None:
    root = _HNode(name="root")
    for bm in bms:
        # Tree: browser / profile / folder_hierarchy
        folder_parts = [p for p in bm.folder_path.split("/") if p]
        parts = [bm.browser, bm.profile] + folder_parts
        _insert_bm(root, parts, bm)

    header = [
        "<!DOCTYPE NETSCAPE-Bookmark-file-1>",
        "<!-- This is an automatically generated file. -->",
        '<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">',
        "<TITLE>Bookmarks</TITLE>",
        "<H1>Bookmarks</H1>",
        "<DL><p>",
    ]
    body = _render_tree(root, depth=1)
    footer = ["</DL><p>"]

    with path.open("w", encoding="utf-8") as f:
        f.write("\n".join(header + body + footer) + "\n")
    log.info("HTML → %s  (%d links)", path, len(bms))


def _esc(s: str) -> str:
    return (
        s.replace("&", "&amp;")
         .replace("<", "&lt;")
         .replace(">", "&gt;")
         .replace('"', "&quot;")
    )


# ---------------------------------------------------------------------------
# List-browsers command
# ---------------------------------------------------------------------------

def list_browsers() -> None:
    print(f"Platform : {_OS}")
    print(f"Home     : {_HOME}")
    print()

    for browser, os_map in BROWSER_DIRS.items():
        bases = os_map.get(_OS, [])
        found = False
        for base in bases:
            if not base.exists():
                continue
            found = True
            print(f"[FOUND] {browser}")
            print(f"        path: {base}")
            profiles = (
                firefox_profiles(base)
                if browser == "Firefox"
                else chromium_profiles(base)
            )
            if profiles:
                for _, pname in profiles:
                    print(f"        profile: {pname}")
            else:
                print("        (no profiles found)")
            break
        if not found:
            print(f"[    -] {browser}  (not installed)")
    print()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="bookmark_exporter",
        description="Export bookmarks from Firefox, Chrome, Brave, Opera, Edge, and Chromium.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent(
            """\
            Examples:
              # Export everything to all three formats in the current directory
              python bookmark_exporter.py

              # Only Chrome and Firefox, JSON output
              python bookmark_exporter.py --browsers Chrome Firefox --formats json

              # Custom output directory and filename prefix
              python bookmark_exporter.py --output ~/exports --prefix my_bookmarks

              # Show which browsers are detected on this machine
              python bookmark_exporter.py --list-browsers

              # Verbose / debug logging
              python bookmark_exporter.py -v
            """
        ),
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument(
        "--browsers",
        nargs="+",
        choices=ALL_BROWSERS,
        metavar="BROWSER",
        default=None,
        help=(
            "Browsers to scan (default: all detected). "
            f"Choices: {', '.join(ALL_BROWSERS)}"
        ),
    )
    p.add_argument(
        "--formats",
        nargs="+",
        choices=["csv", "json", "html"],
        default=["csv", "json", "html"],
        metavar="FORMAT",
        help="Output formats (default: csv json html)",
    )
    p.add_argument(
        "--output",
        type=Path,
        default=Path("."),
        metavar="DIR",
        help="Output directory (default: current directory)",
    )
    p.add_argument(
        "--prefix",
        default="bookmarks",
        metavar="NAME",
        help="Filename stem prefix (default: bookmarks)",
    )
    p.add_argument(
        "--list-browsers",
        action="store_true",
        help="Detect and print installed browsers, then exit",
    )
    p.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Enable debug-level logging",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)-8s %(message)s",
        stream=sys.stderr,
    )

    args = _build_parser().parse_args(argv)

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    if args.list_browsers:
        list_browsers()
        return 0

    log.info("Browser Bookmark Exporter v%s", __version__)
    bms = collect(args.browsers)

    if not bms:
        log.warning("No bookmarks found.")
        return 0

    log.info("Total: %d bookmarks collected", len(bms))

    args.output.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    stem = f"{args.prefix}_{ts}"

    exporters = {"csv": export_csv, "json": export_json, "html": export_html}
    for fmt in args.formats:
        exporters[fmt](bms, args.output / f"{stem}.{fmt}")

    out_dir = args.output.resolve()
    print(f"\n{len(bms)} bookmarks exported to {out_dir}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
