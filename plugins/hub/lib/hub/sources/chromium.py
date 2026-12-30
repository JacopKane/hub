"""Reads one History file of a Chromium browser profile, without changing it. This is the only code in hub that
opens one.

The file is opened read-only and immutable, so a lock the browser holds does not stop the read. hub reads a copy
instead whenever a journal file sits beside it, as one does while the browser is open or after a write was left half
done. It also reads a copy when that open fails. The file and its journal are copied into a private temporary folder,
SQLite rolls back any write left half done, and the copy is deleted when the read ends.
Chrome counts time in microseconds since 1601-01-01 UTC.
"""
import os
import shutil
import sqlite3
import tempfile
from urllib.parse import quote

from .. import replies

EPOCH_GAP = 11644473600  # seconds from 1601-01-01 to 1970-01-01
COLUMNS = {"urls": {"id", "url", "title", "last_visit_time"},
           "visits": {"id", "url", "visit_time", "originator_cache_guid"},
           "keyword_search_terms": {"url_id", "term"}}
DAY_OF = "date({} / 1000000 - " + str(EPOCH_GAP) + ", 'unixepoch', 'localtime')"  # the local day, as mail.date_of
VISITS = ("SELECT urls.url, urls.title, count(*), group_concat(DISTINCT " + DAY_OF.format("visits.visit_time") + "),"
          " max(visits.originator_cache_guid IS NULL OR visits.originator_cache_guid = ''),"
          " max(visits.originator_cache_guid IS NOT NULL AND visits.originator_cache_guid != ''),"
          " max(visits.visit_time) FROM visits JOIN urls ON urls.id = visits.url WHERE visits.visit_time > ?"
          " GROUP BY urls.id")
PRESENT = "SELECT url FROM urls WHERE last_visit_time > ?"  # a page's newest visit, so no pass over every visit
SEARCHES = ("SELECT keyword_search_terms.term, " + DAY_OF.format("urls.last_visit_time") + ", urls.last_visit_time"
            " FROM keyword_search_terms"
            " JOIN urls ON urls.id = keyword_search_terms.url_id WHERE urls.last_visit_time > ?")
DAY = 24 * 60 * 60
KEEP_DAYS = 90


class SchemaChanged(Exception):
    pass


def micro_of(epoch):
    return int((epoch + EPOCH_GAP) * 1_000_000)


def epoch_of(micro):
    return micro / 1_000_000 - EPOCH_GAP


def not_read(reason):
    return {"state": "not_read", "reason": reason}


def has_columns(db):
    return all(wanted <= {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
               for table, wanted in COLUMNS.items())


def read_open(db, since_micro, now, kinds):
    if not has_columns(db):
        raise SchemaChanged()
    visits = [(url or "", title or "", count, [day for day in (days or "").split(",") if day], bool(here), bool(synced),
               newest)
              for url, title, count, days, here, synced, newest in db.execute(VISITS, (since_micro,))] \
        if "browser_history" in kinds else []
    present = {replies.shown_site(url or "") for (url,) in db.execute(PRESENT, (micro_of(now - KEEP_DAYS * DAY),))} \
        if "browser_history" in kinds else set()
    searches = [(term or "", day, at) for term, day, at in db.execute(SEARCHES, (since_micro,)) if day] \
        if "search_terms" in kinds else []
    return {"state": "read", "visits": [row[:6] for row in visits], "searches": [row[:2] for row in searches],
            "synced": any(row[5] for row in visits),
            "sites_present": present - {"(removed)"},
            "newest": max([since_micro] + [row[6] for row in visits] + [row[2] for row in searches])}


def read_copy(path, since_micro, now, kinds):
    """Reads a private copy of the file and its journal, so SQLite rolls back a write the browser left half done."""
    folder = tempfile.mkdtemp()
    try:
        copy = os.path.join(folder, "History")
        shutil.copyfile(path, copy)
        if os.path.exists(path + "-journal"):
            shutil.copyfile(path + "-journal", copy + "-journal")
        db = sqlite3.connect(copy)
        try:
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                return not_read("busy")
            return read_open(db, since_micro, now, kinds)
        finally:
            db.close()
    except SchemaChanged:
        return not_read("schema")
    except (sqlite3.Error, OSError):
        return not_read("busy")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def read(path, since_micro, now, kinds=replies.READ_KINDS):
    """What the file holds after since_micro, for the kinds asked. Visits come one row per page as (url, title,
    visits, days, here, synced), with days as YYYY-MM-DD, and searches as (term, day). sites_present holds every
    site visited in the last 90 days, and newest is the newest time read."""
    try:
        with open(path, "rb"):  # a folder the system guards fails here, and hub shows no dialog
            pass
    except FileNotFoundError:
        return not_read("not_found")
    except PermissionError:
        return not_read("no_permission")
    except OSError:
        return not_read("busy")
    if os.path.exists(path + "-journal"):  # a journal is there while the browser is open or a write was left half done
        return read_copy(path, since_micro, now, kinds)
    try:
        db = sqlite3.connect(f"file:{quote(os.path.abspath(path))}?mode=ro&immutable=1", uri=True)
    except sqlite3.Error:
        return read_copy(path, since_micro, now, kinds)
    try:
        return read_open(db, since_micro, now, kinds)
    except SchemaChanged:
        return not_read("schema")
    except PermissionError:
        return not_read("no_permission")
    except sqlite3.DatabaseError:
        return read_copy(path, since_micro, now, kinds)
    finally:
        db.close()
