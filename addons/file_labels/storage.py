"""Replace only the embedded label metadata in a validated RF document."""

from contextlib import contextmanager
from copy import copy
import io
import json
import mmap
import os
from pathlib import Path
import re
import shutil
from tempfile import NamedTemporaryFile
from zipfile import ZipFile

import numpy as np


FIELD = "rfmapFileLabels"
_STRING = rb'"(?:[^"\\]++|\\.)*"'
_TOKENS = re.compile(_STRING + rb"|[][{}]")
_LABEL_ARRAY = re.compile(rb"\s*:\s*(\[\s*(?:" + _STRING + rb"(?:\s*,\s*" + _STRING + rb")*)?\s*\])")
_OPEN_OBJECT = re.compile(rb"\s*\{")
_CHUNK = 1024 * 1024


def _edit_span(payload, document, labels):
    value = json.dumps(labels, ensure_ascii=False).encode("utf-8")
    opening = _OPEN_OBJECT.match(payload)
    if opening is None:
        raise ValueError("Expected an RF metadata object.")
    if document.file_labels is None:
        # The validated host snapshot covers the exact source identity checked at commit.
        return opening.end(), opening.end(), b'"rfmapFileLabels":' + value + b","

    # Keep every unrelated byte, including numeric precision and third-party JSON fields.
    depth = 0
    found = None
    for token in _TOKENS.finditer(payload):
        text = token[0]
        if text in (b"{", b"["):
            depth += 1
        elif text in (b"}", b"]"):
            depth -= 1
        elif depth == 1 and (text == b'"rfmapFileLabels"' or b"\\" in text and json.loads(text) == FIELD):
            if not re.compile(rb"\s*:").match(payload, token.end()):
                continue
            if found is not None:
                raise ValueError("The file has multiple rfmapFileLabels fields.")
            match = _LABEL_ARRAY.match(payload, token.end())
            if not match or tuple(json.loads(match[1])) != document.file_labels:
                break
            found = match.start(1), match.end(1), value
            if payload.find(b"rfmapFileLabels", match.end()) < 0 and payload.find(b"\\u", match.end()) < 0:
                return found
    else:
        if found is not None:
            return found
    raise ValueError("The saved label metadata has changed. Reload the document before saving.")


def _write_json(source, output, document, labels):
    # Unmapping a shared mapping of a writable descriptor advances ctime on APFS.
    # A private mapping keeps the source identity stable until the atomic replacement.
    with mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_COPY) as payload:
        start, end, value = _edit_span(payload, document, labels)
        for offset in range(0, start, _CHUNK):
            output.write(payload[offset:min(start, offset + _CHUNK)])
        output.write(value)
        for offset in range(end, len(payload), _CHUNK):
            output.write(payload[offset:offset + _CHUNK])


def _write_archive(source, output, document, labels):
    with ZipFile(source) as old, ZipFile(output, "w") as new:
        new.comment = old.comment
        metadata = old.getinfo("metadata.npy")
        for entry in old.infolist():
            info = copy(entry)
            if entry is metadata:
                array = np.load(io.BytesIO(old.read(entry)), allow_pickle=False)
                if array.ndim != 1 or array.dtype != np.uint8:
                    raise ValueError("Expected a UTF-8 uint8 metadata array.")
                raw = array.tobytes()
                start, end, value = _edit_span(raw, document, labels)
                encoded = np.frombuffer(raw[:start] + value + raw[end:], dtype=np.uint8)
                with new.open(info, "w") as member:
                    np.lib.format.write_array(member, encoded, allow_pickle=False)
            else:
                # Copy NPY members as opaque streams, preserving dtype, order, and unknown entries.
                with old.open(entry) as reader, new.open(info, "w") as writer:
                    shutil.copyfileobj(reader, writer, length=_CHUNK)


@contextmanager
def _commit_lock(path, source):
    if os.name == "posix":
        import fcntl

        fcntl.flock(source, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(source, fcntl.LOCK_UN)
    else:
        # Opening the lock exclusively also works on filesystems without flock.
        lock = path.with_name("." + path.name + ".labels.lock")
        marker = lock.open("xb")
        try:
            source.close()
            yield
        finally:
            marker.close()
            lock.unlink()


def write_labels(document, labels):
    path = document.path
    identity = document.source_identity
    if identity is None:
        raise ValueError("Reopen the RF document before editing labels.")
    changed = "The RF file changed after it was opened. Reload it before saving labels."
    if not identity.matches(path.stat()):
        raise ValueError(changed)
    if not path.stat().st_mode & 0o222:
        raise PermissionError(f"This RF file is read-only: {path.name}")
    # Require write access to the input even when its directory permits atomic replacement.
    with path.open("r+b") as source:
        if not identity.matches_open_file(os.fstat(source.fileno())):
            raise ValueError(changed)
        archived = source.read(4) == b"PK\x03\x04"
        source.seek(0)
        with NamedTemporaryFile(dir=path.parent, prefix=".rf-labels-", delete=False) as temp:
            temporary = Path(temp.name)
        try:
            with temporary.open("wb") as output:
                if archived:
                    _write_archive(source, output, document, labels)
                else:
                    _write_json(source, output, document, labels)
                output.flush()
                os.fsync(output.fileno())
            shutil.copystat(path, temporary)
            os.utime(temporary)
            with _commit_lock(path, source):
                if not identity.matches(path.stat()):
                    raise ValueError(changed)
                os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
