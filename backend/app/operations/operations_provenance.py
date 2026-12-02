"""Provenance and freshness (F13): a document's source URL from MANIFEST.md, when it was ingested, and its age.

source_url comes from data/corpus/MANIFEST.md, matched by KB and file name
(case-insensitive); a blank URL cell, or a file not in the manifest (an
upload from the UI), gives null. ingested_at is when processing finished
successfully, so re-seeding resets it. Freshness is age since ingestion, not
the document's publication date: a stale flag says "re-check this source",
not "this content is outdated".
"""

import os
import re
import threading
from datetime import datetime, timezone

from ingestion.ingestion_status_constants import INGESTION_STATUS_SUCCESS

URL_PATTERN = re.compile(r"^https?://\S+$", re.IGNORECASE)
SECONDS_PER_DAY = 86400
TIMESTAMP_FORMATS = ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S.%fZ")


def parse_manifest(text):
    """{(kb_id, file name lowercased): url or None} from the manifest's Markdown table.

    A row is | Title | `kb_id/file` | URL | KB | Downloaded on |. The header,
    the separator and rows with a different shape are skipped; the KB column
    wins over the folder in the file path. A URL cell that isn't an http(s)
    URL is None.
    """
    entries = {}
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) < 4:
            continue
        file_cell, url_cell, kb_cell = cells[1].strip("`").strip(), cells[2], cells[3].strip("`").strip()
        if not file_cell or file_cell.lower() == "file" or set(file_cell) <= set("-: "):
            continue
        folder, _, name = file_cell.replace("\\", "/").rpartition("/")
        kb_id = (kb_cell or folder).lower()
        entries[(kb_id, name.lower())] = url_cell if URL_PATTERN.match(url_cell) else None
    return entries


class ManifestSourceUrls(object):
    """Source URLs from MANIFEST.md, re-read when the file changes (so filling in a URL needs no restart)."""

    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._mtime = None
        self._entries = {}

    def _load(self):
        try:
            mtime = os.path.getmtime(self.path)
        except OSError:
            return {}
        with self._lock:
            if mtime != self._mtime:
                try:
                    with open(self.path, encoding="utf-8") as handle:
                        self._entries = parse_manifest(handle.read())
                except OSError:
                    self._entries = {}
                self._mtime = mtime
            return self._entries

    def url_for(self, kb_id, file_name):
        """The manifest URL for this KB's file, or None (blank, not listed, or no manifest)."""
        if not file_name:
            return None
        return self._load().get(((kb_id or "").lower(), os.path.basename(file_name).lower()))


def parse_timestamp(value):
    """An aware UTC datetime from '2026-12-01T17:00:00Z', or None."""
    if not value:
        return None
    for timestamp_format in TIMESTAMP_FORMATS:
        try:
            return datetime.strptime(value, timestamp_format).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def age_days(ingested_at, now):
    """Whole days since ingested_at (never negative), or None without a timestamp."""
    moment = parse_timestamp(ingested_at)
    if moment is None:
        return None
    return max(0, int((now - moment).total_seconds() // SECONDS_PER_DAY))


def freshness(ingested_at, now, stale_days):
    """{ingested_at, age_days, stale}: stale once the age is past stale_days (null without a timestamp)."""
    days = age_days(ingested_at, now)
    return {"ingested_at": ingested_at if days is not None else None, "age_days": days,
            "stale": None if days is None else days > stale_days}


def document_provenance(document, source_urls, now, stale_days):
    """{source_url, ingested_at, age_days, stale} for a status dict (GET /documents shape).

    ingested_at is the time the document reached success (completed_at), null otherwise.
    """
    ingested_at = document.get("completed_at") if document.get("ingestion_status") == INGESTION_STATUS_SUCCESS else None
    result = {"source_url": source_urls.url_for(document.get("kb_id"), document.get("original_filename"))}
    result.update(freshness(ingested_at, now, stale_days))
    return result
