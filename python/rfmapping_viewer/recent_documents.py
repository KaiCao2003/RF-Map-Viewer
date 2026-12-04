"""Recently opened RF documents for the desktop viewer."""

from __future__ import annotations

import ctypes
import logging
import ntpath
import os
import sys
from contextlib import closing, contextmanager, suppress
from functools import lru_cache
from pathlib import Path

from rfmapping_viewer.settings import viewer_settings_path


_HISTORY_LIMIT = 20


def _history_row(path: Path) -> tuple[str, str]:
    name = os.path.abspath(path.expanduser())
    return (ntpath.normcase(name) if sys.platform == "win32" else name, name)


def _profile_history(*, add: Path | None = None, clear: bool = False) -> list[Path]:
    import sqlite3

    history = viewer_settings_path().with_name("recent-files.sqlite3")
    try:
        history.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(history)) as db, db:
            insert = "INSERT OR REPLACE INTO recent (path_key, path) VALUES (?, ?)"
            if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                # Another launch may finish the import while we wait for the write lock.
                db.execute("BEGIN IMMEDIATE")
                if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                    db.execute("CREATE TABLE recent (path_key TEXT UNIQUE, path TEXT NOT NULL)")
                    if sys.platform == "darwin" and not clear:
                        with suppress(OSError):
                            legacy = _mac_recent_documents().list()[:_HISTORY_LIMIT]
                            db.executemany(insert, (_history_row(path) for path in reversed(legacy)))
                    db.execute("PRAGMA user_version = 1")
            if clear:
                db.execute("DELETE FROM recent")
            elif add is not None:
                db.execute(insert, _history_row(add))
                db.execute("DELETE FROM recent WHERE rowid NOT IN "
                           "(SELECT rowid FROM recent ORDER BY rowid DESC LIMIT ?)", (_HISTORY_LIMIT,))
            else:
                return [Path(path) for path, in db.execute("SELECT path FROM recent ORDER BY rowid DESC")]
    except (OSError, sqlite3.Error) as exc:
        # A profile write failure must not interrupt opening a recording.
        logging.getLogger(__name__).warning("Recent files unavailable: %s", exc)
    return []


class _MacRecentDocuments:
    def __init__(self) -> None:
        self._appkit = ctypes.CDLL(
            "/System/Library/Frameworks/AppKit.framework/AppKit"
        )
        self._objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        self._objc.objc_getClass.argtypes = (ctypes.c_char_p,)
        self._objc.objc_getClass.restype = ctypes.c_void_p
        self._objc.sel_registerName.argtypes = (ctypes.c_char_p,)
        self._objc.sel_registerName.restype = ctypes.c_void_p
        self._message_address = ctypes.cast(
            self._objc.objc_msgSend, ctypes.c_void_p
        ).value

    def _send(
        self, receiver, selector, result_type=ctypes.c_void_p,
        argument_types=(), *arguments,
    ):
        # objc_msgSend must use each method's concrete ABI on Apple Silicon.
        call = ctypes.CFUNCTYPE(
            result_type, ctypes.c_void_p, ctypes.c_void_p, *argument_types,
        )(self._message_address)
        return call(receiver, self._objc.sel_registerName(selector), *arguments)

    @contextmanager
    def _pool(self):
        pool = self._send(self._objc.objc_getClass(b"NSAutoreleasePool"), b"new")
        try:
            yield
        finally:
            self._send(pool, b"drain", None)

    def _controller(self):
        return self._send(
            self._objc.objc_getClass(b"NSDocumentController"),
            b"sharedDocumentController",
        )

    def list(self) -> list[Path]:
        with self._pool():
            urls = self._send(self._controller(), b"recentDocumentURLs")
            count = self._send(urls, b"count", ctypes.c_ulong)
            paths = []
            for index in range(count):
                url = self._send(
                    urls, b"objectAtIndex:", ctypes.c_void_p,
                    (ctypes.c_ulong,), index,
                )
                if self._send(url, b"isFileURL", ctypes.c_bool):
                    path = self._send(url, b"fileSystemRepresentation", ctypes.c_char_p)
                    if path:
                        paths.append(Path(os.fsdecode(path)))
            return paths

    def record(self, path: Path) -> None:
        with self._pool():
            string = self._send(
                self._objc.objc_getClass(b"NSString"), b"stringWithUTF8String:",
                ctypes.c_void_p, (ctypes.c_char_p,), str(path).encode("utf-8"),
            )
            url = self._send(
                self._objc.objc_getClass(b"NSURL"), b"fileURLWithPath:",
                ctypes.c_void_p, (ctypes.c_void_p,), string,
            )
            self._send(
                self._controller(), b"noteNewRecentDocumentURL:",
                None, (ctypes.c_void_p,), url,
            )

    def clear(self) -> None:
        with self._pool():
            self._send(
                self._controller(), b"clearRecentDocuments:",
                None, (ctypes.c_void_p,), None,
            )


@lru_cache(maxsize=1)
def _mac_recent_documents() -> _MacRecentDocuments:
    return _MacRecentDocuments()


def list_recent_documents() -> list[Path]:
    """Return most recently opened files first. Call on the Tk main thread."""

    if sys.platform in {"darwin", "win32"}:
        return _profile_history()
    return []


def record_recent_document(path: str | Path) -> None:
    """Record a successfully opened document on the Tk main thread."""

    if sys.platform in {"darwin", "win32"}:
        _profile_history(add=Path(path))
    if sys.platform == "darwin":
        with suppress(OSError):
            _mac_recent_documents().record(Path(path).expanduser().resolve())


def clear_recent_documents() -> None:
    """Clear the viewer's history while keeping the RF files."""

    if sys.platform in {"darwin", "win32"}:
        _profile_history(clear=True)
    if sys.platform == "darwin":
        with suppress(OSError):
            _mac_recent_documents().clear()
