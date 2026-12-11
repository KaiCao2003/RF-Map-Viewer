"""Apply a single editor's unit changes to the current session selection."""

import errno
import os
from pathlib import Path

from rfmapping_viewer.adn_selection import load_adn_units, save_adn_units


def save_roi_edits(path: Path, probe_name: str, original: set[int], edited: set[int]) -> set[int]:
    # Atomic replacement changes the NPY inode. Keep the sibling lock file so
    # every editor locks the same inode, including when the NPY does not exist.
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(f".{path.name}.lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EACCES):
                raise ValueError("Another editor is saving this ROI. Try Save again.") from exc
            raise

        current = load_adn_units(path, probe_name)
        merged = (current - (original - edited)) | (edited - original)
        save_adn_units(path, probe_name, merged)
    return merged
