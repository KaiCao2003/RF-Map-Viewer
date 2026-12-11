"""Publish validated figure plans as PNG, PDF or raster-backed SVG.

The public model and rendering imports here are shared by desktop callers and
installed output providers. Preview and final exports use the same renderer.
"""

from __future__ import annotations

import base64
import ctypes
import errno
import hashlib
import io
import json
import math
import os
import re
import shutil
import stat
import sys
import tempfile
import uuid
import zlib
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, BinaryIO

from PIL import Image

from rfmapping_viewer.figure_rendering.drawing import (
    SINGLETON_Y_REFERENCE_COLUMNS,
    SINGLETON_Y_REFERENCE_ROWS,
    shared_scalar_scale,
    shared_symmetric_scale,
)
from rfmapping_viewer.figure_models import (
    DEFAULT_PAGE_SIZE,
    DestinationExistsError,
    ExportPage,
    ExportPlan,
    ExportResult,
    FIGURE_CANVAS_OFFSET,
    FigureExportError,
    FigureExportValidationError,
    FigureFormat,
    GeneratedPage,
    PLOT_KIND_REGISTRY,
    PlotDataProvider,
    PlotKind,
    PlotKindDefinition,
    PlotSpec,
    automatic_grid,
    iter_generated_pages,
)
from rfmapping_viewer.figure_rendering.page import PillowFigureRenderer, render_live_preview

try:  # POSIX advisory locks used by the descriptor-pinned publication backend.
    import fcntl
except ModuleNotFoundError:  # pragma: no cover - exercised on Windows CI.
    fcntl = None  # type: ignore[assignment]

try:  # Windows byte-range locks used by the path publication backend.
    import msvcrt
except ModuleNotFoundError:  # pragma: no cover - unavailable on POSIX.
    msvcrt = None  # type: ignore[assignment]


SVG_RENDERING_CONTRACT = (
    "SVG files contain the renderer's lossless PNG as an embedded data URI; "
    "plot primitives are not editable vector paths."
)
EXPORT_MANIFEST_NAME = "manifest.json"
EXPORT_MANIFEST_VERSION = 2
EXPORT_PRODUCER = "rfmapping.python.figure-export"
DEFAULT_FILE_MODE = 0o660
DEFAULT_DIRECTORY_MODE = 0o770
_USE_PATH_PUBLICATION = os.name == "nt"


def _safe_component(value: Any) -> str:
    component = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value).strip()).strip("-._")
    return component or "unnamed"


def _page_filename(generated: GeneratedPage, suffix: str) -> str:
    return (
        f"{generated.unit_position + 1:04d}__"
        f"unit-{_safe_component(generated.unit_id)}__"
        f"page-{generated.page_index + 1:02d}-{_safe_component(generated.page.name)}"
        f".{suffix}"
    )


def _png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=False, compress_level=6)
    return buffer.getvalue()


def _svg_bytes(image: Image.Image) -> bytes:
    encoded = base64.b64encode(_png_bytes(image)).decode("ascii")
    width, height = image.size
    document = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{width}" height="{height}" viewBox="0 0 {width} {height}">\n'
        f'  <image width="{width}" height="{height}" '
        f'href="data:image/png;base64,{encoded}"/>\n'
        "</svg>\n"
    )
    return document.encode("utf-8")


@dataclass(frozen=True, slots=True)
class _EntryIdentity:
    device: int
    inode: int
    mode: int

    @classmethod
    def from_stat(cls, result: os.stat_result) -> _EntryIdentity:
        return cls(result.st_dev, result.st_ino, result.st_mode)


@dataclass(frozen=True, slots=True)
class _PdfFileIdentity:
    """Content-sensitive identity for an existing PDF overwrite target.

    ``_EntryIdentity`` intentionally remains limited to stable directory-entry
    fields because parent-directory timestamps change during publication.  A
    PDF target needs a stronger snapshot: an in-place writer preserves the
    inode, so size/timestamps and a digest are required to detect that race.
    """

    entry: _EntryIdentity
    size: int
    mtime_ns: int
    ctime_ns: int
    sha256: str

    @classmethod
    def from_stat_and_digest(
        cls,
        result: os.stat_result,
        digest: str,
    ) -> _PdfFileIdentity:
        return cls(
            entry=_EntryIdentity.from_stat(result),
            size=result.st_size,
            mtime_ns=result.st_mtime_ns,
            ctime_ns=result.st_ctime_ns,
            sha256=digest,
        )


class _ParentDirectory:
    """A pinned, non-symlink parent directory used for relative publication."""

    __slots__ = ("path", "fd", "identity")

    def __init__(self, path: Path, fd: int):
        self.path = path
        self.fd = fd
        self.identity = _EntryIdentity.from_stat(os.fstat(fd))

    def verify(self) -> None:
        """Fail closed if the path no longer names the pinned directory."""

        try:
            path_stat = os.lstat(self.path)
        except OSError as exc:
            raise FigureExportError(
                f"export parent directory disappeared while rendering: {self.path}"
            ) from exc
        if stat.S_ISLNK(path_stat.st_mode) or not stat.S_ISDIR(path_stat.st_mode):
            raise FigureExportError(
                f"export parent path changed type while rendering: {self.path}"
            )
        comparison_fd = os.open(self.path, _directory_open_flags())
        try:
            current = _EntryIdentity.from_stat(os.fstat(comparison_fd))
        finally:
            os.close(comparison_fd)
        pinned = _EntryIdentity.from_stat(os.fstat(self.fd))
        if current != self.identity or pinned != self.identity:
            raise FigureExportError(
                f"export parent directory was replaced while rendering: {self.path}"
            )


def _directory_open_flags() -> int:
    return (
        os.O_RDONLY
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_DIRECTORY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )


def _fsync_directory_fd(descriptor: int) -> None:
    """Durably flush a directory where the host filesystem supports it."""

    try:
        os.fsync(descriptor)
    except OSError as exc:
        unsupported = {errno.EINVAL, errno.EOPNOTSUPP}
        if hasattr(errno, "ENOTSUP"):
            unsupported.add(errno.ENOTSUP)
        if exc.errno not in unsupported:
            raise


@contextmanager
def _open_parent_directory(path: Path) -> Iterator[_ParentDirectory]:
    try:
        path_stat = os.lstat(path)
    except OSError as exc:
        raise FigureExportError(f"cannot open export parent directory: {path}") from exc
    if stat.S_ISLNK(path_stat.st_mode) or not stat.S_ISDIR(path_stat.st_mode):
        raise FigureExportError(f"export parent must be a real directory: {path}")
    descriptor = os.open(path, _directory_open_flags())
    parent = _ParentDirectory(path, descriptor)
    try:
        parent.verify()
        yield parent
    finally:
        os.close(descriptor)


def _entry_lstat(parent: _ParentDirectory, name: str) -> os.stat_result | None:
    try:
        return os.stat(name, dir_fd=parent.fd, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _same_identity(result: os.stat_result, identity: _EntryIdentity) -> bool:
    return (
        result.st_dev == identity.device
        and result.st_ino == identity.inode
        and result.st_mode == identity.mode
    )


def _atomic_write_bytes_at(
    directory_fd: int,
    name: str,
    contents: bytes,
    *,
    published_mode: int | None = None,
) -> None:
    temporary = f".{name}.tmp-{uuid.uuid4().hex}"
    descriptor: int | None = None
    try:
        descriptor = os.open(
            temporary,
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NOFOLLOW", 0),
            0o600,
            dir_fd=directory_fd,
        )
        with os.fdopen(descriptor, "wb") as stream:
            descriptor = None
            stream.write(contents)
            stream.flush()
            if published_mode is not None:
                os.fchmod(stream.fileno(), published_mode)
            os.fsync(stream.fileno())
        os.rename(
            temporary,
            name,
            src_dir_fd=directory_fd,
            dst_dir_fd=directory_fd,
        )
    finally:
        if descriptor is not None:
            os.close(descriptor)
        try:
            os.unlink(temporary, dir_fd=directory_fd)
        except FileNotFoundError:
            pass


def _prepare_export_directory_permissions(
    directory_fd: int,
    names: Sequence[str],
) -> None:
    """Make only a fully validated staging tree group-readable."""

    for name in names:
        descriptor = os.open(
            name,
            os.O_RDONLY
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NOFOLLOW", 0),
            dir_fd=directory_fd,
        )
        try:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                raise FigureExportError(
                    f"export member is not a regular file: {name}"
                )
            os.fchmod(descriptor, DEFAULT_FILE_MODE)
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    current_mode = os.fstat(directory_fd).st_mode
    inherited_setgid = current_mode & stat.S_ISGID
    os.fchmod(directory_fd, DEFAULT_DIRECTORY_MODE | inherited_setgid)
    _fsync_directory_fd(directory_fd)


def _read_regular_bytes_at(
    directory_fd: int,
    name: str,
    *,
    maximum_size: int = 16 * 1024 * 1024,
) -> bytes:
    descriptor = os.open(
        name,
        os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0),
        dir_fd=directory_fd,
    )
    try:
        file_stat = os.fstat(descriptor)
        if not stat.S_ISREG(file_stat.st_mode):
            raise FigureExportError(f"export member is not a regular file: {name}")
        if file_stat.st_size > maximum_size:
            raise FigureExportError(f"export metadata file is too large: {name}")
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(descriptor, min(1024 * 1024, maximum_size + 1 - total))
            if not chunk:
                return b"".join(chunks)
            chunks.append(chunk)
            total += len(chunk)
            if total > maximum_size:
                raise FigureExportError(f"export metadata file is too large: {name}")
    finally:
        os.close(descriptor)


def _manifest_json_value(value: Any, *, label: str) -> Any:
    if isinstance(value, Enum):
        return value.value
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise FigureExportValidationError(f"{label} must contain finite numbers")
        return value
    if isinstance(value, Mapping):
        converted: dict[str, Any] = {}
        for key in sorted(value):
            if not isinstance(key, str):
                raise FigureExportValidationError(f"{label} keys must be strings")
            converted[key] = _manifest_json_value(value[key], label=f"{label}.{key}")
        return converted
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [
            _manifest_json_value(item, label=f"{label}[{index}]")
            for index, item in enumerate(value)
        ]
    raise FigureExportValidationError(
        f"{label} contains unsupported value type {type(value).__name__}"
    )


def _manifest_spec(plan: ExportPlan) -> dict[str, Any]:
    return {
        "unitIds": list(plan.unit_ids),
        "metadata": _manifest_json_value(
            plan.metadata,
            label="export metadata",
        ),
        "pages": [
            {
                "name": page.name,
                **({} if page.include_details else {"includeDetails": False}),
                "plots": [
                    {
                        "kind": plot.kind.value,
                        "title": plot.title,
                        "options": _manifest_json_value(
                            plot.options,
                            label=f"plot options for {plot.kind.value}",
                        ),
                    }
                    for plot in page.plots
                ],
            }
            for page in plan.pages
        ],
    }


def _page_manifest_metadata(generated: GeneratedPage, suffix: str) -> dict[str, Any]:
    return {
        "file": _page_filename(generated, suffix),
        "unitId": generated.unit_id,
        "unitPosition": generated.unit_position,
        "pageIndex": generated.page_index,
        "pageName": generated.page.name,
    }


def _manifest_document(
    plan: ExportPlan,
    generated_pages: Sequence[GeneratedPage],
    rendered_integrity: Sequence[tuple[int, str]],
) -> dict[str, Any]:
    files: list[dict[str, Any]] = []
    for generated, (size, digest) in zip(
        generated_pages,
        rendered_integrity,
        strict=True,
    ):
        entry = _page_manifest_metadata(generated, plan.format.value)
        entry.update(
            {
                "size": size,
                "sha256": digest,
            }
        )
        files.append(entry)
    return {
        "manifestVersion": EXPORT_MANIFEST_VERSION,
        "producer": EXPORT_PRODUCER,
        "format": plan.format.value,
        "spec": _manifest_spec(plan),
        "files": files,
    }


def _manifest_bytes(document: Mapping[str, Any]) -> bytes:
    return (
        json.dumps(document, indent=2, sort_keys=True, allow_nan=False) + "\n"
    ).encode("utf-8")


def _validate_manifest_spec_shape(spec: Any, *, manifest_version: int) -> None:
    if not isinstance(spec, dict):
        raise FigureExportError("export manifest spec must be an object")
    expected_keys = (
        {"unitIds", "pages"}
        if manifest_version == 1
        else {"unitIds", "metadata", "pages"}
    )
    if set(spec) != expected_keys:
        raise FigureExportError("export manifest contains an invalid figure spec")
    unit_ids = spec.get("unitIds")
    pages = spec.get("pages")
    metadata = spec.get("metadata", {})
    if (
        not isinstance(unit_ids, list)
        or not unit_ids
        or any(isinstance(unit_id, bool) or not isinstance(unit_id, int) for unit_id in unit_ids)
        or len(set(unit_ids)) != len(unit_ids)
        or not isinstance(pages, list)
        or not pages
        or not isinstance(metadata, dict)
    ):
        raise FigureExportError("export manifest contains an invalid figure spec")
    try:
        _manifest_json_value(metadata, label="export metadata")
    except FigureExportValidationError as exc:
        raise FigureExportError(
            "export manifest contains invalid provenance metadata"
        ) from exc
    page_names: list[str] = []
    for page in pages:
        if not isinstance(page, dict):
            raise FigureExportError("export manifest contains an invalid page spec")
        page_keys = set(page)
        if "includeDetails" in page_keys and manifest_version >= 2:
            if not isinstance(page["includeDetails"], bool):
                raise FigureExportError("export manifest contains an invalid page style")
            page_keys.remove("includeDetails")
        if page_keys != {"name", "plots"}:
            raise FigureExportError("export manifest contains an invalid page spec")
        if not isinstance(page["name"], str) or not page["name"]:
            raise FigureExportError("export manifest contains an invalid page name")
        if page["name"] in page_names:
            raise FigureExportError("export manifest contains duplicate page names")
        page_names.append(page["name"])
        plots = page["plots"]
        if not isinstance(plots, list) or not plots:
            raise FigureExportError("export manifest page must contain plots")
        for plot in plots:
            if not isinstance(plot, dict) or set(plot) != {"kind", "title", "options"}:
                raise FigureExportError("export manifest contains an invalid plot spec")
            if plot["kind"] not in PLOT_KIND_REGISTRY:
                raise FigureExportError("export manifest contains an unknown plot kind")
            if plot["title"] is not None and not isinstance(plot["title"], str):
                raise FigureExportError("export manifest contains an invalid plot title")
            if not isinstance(plot["options"], dict):
                raise FigureExportError("export manifest contains invalid plot options")
            try:
                _manifest_json_value(
                    plot["options"],
                    label=f"plot options for {plot['kind']}",
                )
            except FigureExportValidationError as exc:
                raise FigureExportError(
                    "export manifest contains invalid plot options"
                ) from exc
            subtitle = plot["options"].get("subtitle")
            if subtitle is not None and not isinstance(subtitle, str):
                raise FigureExportError(
                    "export manifest contains an invalid plot subtitle"
                )


def _manifest_v1_spec(plan: ExportPlan) -> dict[str, Any]:
    spec = _manifest_spec(plan)
    spec.pop("metadata", None)
    return spec


def _metadata_from_manifest_spec(
    spec: Mapping[str, Any],
    figure_format: str,
) -> list[dict[str, Any]]:
    metadata: list[dict[str, Any]] = []
    for unit_position, unit_id in enumerate(spec["unitIds"]):
        for page_index, page in enumerate(spec["pages"]):
            metadata.append(
                {
                    "file": (
                        f"{unit_position + 1:04d}__"
                        f"unit-{_safe_component(unit_id)}__"
                        f"page-{page_index + 1:02d}-{_safe_component(page['name'])}"
                        f".{figure_format}"
                    ),
                    "unitId": unit_id,
                    "unitPosition": unit_position,
                    "pageIndex": page_index,
                    "pageName": page["name"],
                }
            )
    return metadata


def _open_directory_entry(
    parent: _ParentDirectory,
    name: str,
) -> tuple[int, _EntryIdentity]:
    entry_stat = _entry_lstat(parent, name)
    if entry_stat is None:
        raise FileNotFoundError(name)
    if stat.S_ISLNK(entry_stat.st_mode) or not stat.S_ISDIR(entry_stat.st_mode):
        raise FigureExportError(f"export target must be a real directory: {parent.path / name}")
    descriptor = os.open(name, _directory_open_flags(), dir_fd=parent.fd)
    opened = os.fstat(descriptor)
    if opened.st_dev != entry_stat.st_dev or opened.st_ino != entry_stat.st_ino:
        os.close(descriptor)
        raise FigureExportError(f"export target changed while it was being opened: {name}")
    return descriptor, _EntryIdentity.from_stat(opened)


def _validate_export_directory(
    parent: _ParentDirectory,
    name: str,
    *,
    expected_plan: ExportPlan | None,
) -> _EntryIdentity:
    """Validate exporter provenance, the frozen spec, and every page checksum."""

    descriptor, identity = _open_directory_entry(parent, name)
    try:
        try:
            raw_manifest = _read_regular_bytes_at(descriptor, EXPORT_MANIFEST_NAME)
            document = json.loads(raw_manifest.decode("utf-8"))
        except (FileNotFoundError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise FigureExportError(
                f"refusing to overwrite unverified directory {parent.path / name}: "
                f"{EXPORT_MANIFEST_NAME} is missing or invalid"
            ) from exc
        if not isinstance(document, dict) or set(document) != {
            "manifestVersion",
            "producer",
            "format",
            "spec",
            "files",
        }:
            raise FigureExportError("export manifest has an invalid top-level structure")
        manifest_version = document["manifestVersion"]
        if (
            isinstance(manifest_version, bool)
            or not isinstance(manifest_version, int)
            or manifest_version not in {1, EXPORT_MANIFEST_VERSION}
        ):
            raise FigureExportError("export manifest version is not supported")
        if document["producer"] != EXPORT_PRODUCER:
            raise FigureExportError("export manifest producer marker does not match")
        figure_format = document["format"]
        if figure_format not in {FigureFormat.PNG.value, FigureFormat.SVG.value}:
            raise FigureExportError("export manifest format is not a directory format")
        _validate_manifest_spec_shape(
            document["spec"],
            manifest_version=manifest_version,
        )
        if expected_plan is not None:
            if figure_format != expected_plan.format.value:
                raise FigureExportError("existing export format does not match this plan")
            expected_spec = (
                _manifest_v1_spec(expected_plan)
                if manifest_version == 1
                else _manifest_spec(expected_plan)
            )
            if document["spec"] != expected_spec:
                raise FigureExportError("existing export spec does not match this plan")

        files = document["files"]
        if not isinstance(files, list) or not files:
            raise FigureExportError("export manifest files must be a non-empty list")
        expected_metadata = _metadata_from_manifest_spec(document["spec"], figure_format)
        file_names: list[str] = []
        for index, entry in enumerate(files):
            if not isinstance(entry, dict) or set(entry) != {
                "file",
                "unitId",
                "unitPosition",
                "pageIndex",
                "pageName",
                "size",
                "sha256",
            }:
                raise FigureExportError("export manifest contains an invalid file entry")
            metadata = {
                key: entry[key]
                for key in (
                    "file",
                    "unitId",
                    "unitPosition",
                    "pageIndex",
                    "pageName",
                )
            }
            if index >= len(expected_metadata) or metadata != expected_metadata[index]:
                raise FigureExportError("existing export page structure does not match this plan")
            filename = entry["file"]
            if (
                not isinstance(filename, str)
                or Path(filename).name != filename
                or filename in {"", ".", "..", EXPORT_MANIFEST_NAME}
                or Path(filename).suffix.lower() != f".{figure_format}"
            ):
                raise FigureExportError("export manifest contains an unsafe page filename")
            if filename in file_names:
                raise FigureExportError("export manifest contains duplicate page filenames")
            if isinstance(entry["size"], bool) or not isinstance(entry["size"], int) or entry["size"] < 0:
                raise FigureExportError("export manifest contains an invalid page size")
            digest = entry["sha256"]
            if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
                raise FigureExportError("export manifest contains an invalid page checksum")
            file_names.append(filename)
        if len(files) != len(expected_metadata):
            raise FigureExportError("existing export page count does not match this plan")
        if set(os.listdir(descriptor)) != {EXPORT_MANIFEST_NAME, *file_names}:
            raise FigureExportError("export directory contents do not match its manifest")

        for entry in files:
            page_fd = os.open(
                entry["file"],
                os.O_RDONLY
                | getattr(os, "O_CLOEXEC", 0)
                | getattr(os, "O_NOFOLLOW", 0),
                dir_fd=descriptor,
            )
            try:
                page_stat = os.fstat(page_fd)
                if not stat.S_ISREG(page_stat.st_mode) or page_stat.st_size != entry["size"]:
                    raise FigureExportError("export page type or size does not match its manifest")
                digest = hashlib.sha256()
                while chunk := os.read(page_fd, 1024 * 1024):
                    digest.update(chunk)
                if digest.hexdigest() != entry["sha256"]:
                    raise FigureExportError("export page checksum does not match its manifest")
            finally:
                os.close(page_fd)
    finally:
        os.close(descriptor)
    return identity


def _remove_directory_at(parent: _ParentDirectory, name: str) -> None:
    entry_stat = _entry_lstat(parent, name)
    if entry_stat is None:
        return
    if stat.S_ISLNK(entry_stat.st_mode) or not stat.S_ISDIR(entry_stat.st_mode):
        raise FigureExportError(f"refusing to remove unexpected export entry: {name}")
    shutil.rmtree(name, dir_fd=parent.fd)


def _make_staging_directory(parent: _ParentDirectory, destination_name: str) -> tuple[str, int]:
    for _attempt in range(32):
        name = f".{destination_name}.tmp-{uuid.uuid4().hex}"
        try:
            os.mkdir(name, mode=0o700, dir_fd=parent.fd)
        except FileExistsError:
            continue
        descriptor = os.open(name, _directory_open_flags(), dir_fd=parent.fd)
        return name, descriptor
    raise FigureExportError("could not allocate a unique export staging directory")


def _make_staging_file(
    parent: _ParentDirectory,
    destination_name: str,
    *,
    suffix: str,
) -> tuple[str, int]:
    for _attempt in range(32):
        name = f".{destination_name}.tmp-{uuid.uuid4().hex}{suffix}"
        try:
            descriptor = os.open(
                name,
                os.O_RDWR
                | os.O_CREAT
                | os.O_EXCL
                | getattr(os, "O_CLOEXEC", 0)
                | getattr(os, "O_NOFOLLOW", 0),
                0o600,
                dir_fd=parent.fd,
            )
        except FileExistsError:
            continue
        return name, descriptor
    raise FigureExportError("could not allocate a unique export staging file")


def _atomic_directory_rename(
    staged: Path,
    destination: Path,
    *,
    exchange: bool,
    parent_fd: int | None = None,
) -> None:
    """Publish or exchange sibling entries using one pinned parent ``dir_fd``."""

    if staged.parent != destination.parent:
        raise FigureExportError("atomic publication requires sibling paths")
    close_parent = parent_fd is None
    directory_fd = (
        os.open(staged.parent, _directory_open_flags()) if parent_fd is None else parent_fd
    )
    libc = ctypes.CDLL(None, use_errno=True)
    source_bytes = os.fsencode(staged.name)
    destination_bytes = os.fsencode(destination.name)
    try:
        try:
            if sys.platform == "darwin":
                operation = libc.renameatx_np
                operation.argtypes = (
                    ctypes.c_int,
                    ctypes.c_char_p,
                    ctypes.c_int,
                    ctypes.c_char_p,
                    ctypes.c_uint,
                )
                operation.restype = ctypes.c_int
                # <sys/stdio.h>: RENAME_SWAP=0x2, RENAME_EXCL=0x4.
                flags = 0x00000002 if exchange else 0x00000004
                result = operation(
                    directory_fd,
                    source_bytes,
                    directory_fd,
                    destination_bytes,
                    flags,
                )
            elif sys.platform.startswith("linux"):
                operation = libc.renameat2
                operation.argtypes = (
                    ctypes.c_int,
                    ctypes.c_char_p,
                    ctypes.c_int,
                    ctypes.c_char_p,
                    ctypes.c_uint,
                )
                operation.restype = ctypes.c_int
                # <linux/fs.h>: RENAME_NOREPLACE=1, RENAME_EXCHANGE=2.
                flags = 2 if exchange else 1
                result = operation(
                    directory_fd,
                    source_bytes,
                    directory_fd,
                    destination_bytes,
                    flags,
                )
            else:
                raise FigureExportError(
                    "atomic directory publication is unsupported on this platform"
                )
        except AttributeError as exc:
            raise FigureExportError(
                "the operating system does not provide atomic directory publication"
            ) from exc
    finally:
        if close_parent:
            os.close(directory_fd)
    if result == 0:
        return
    error_number = ctypes.get_errno()
    if not exchange and error_number in {errno.EEXIST, errno.ENOTEMPTY}:
        raise DestinationExistsError(
            f"destination already exists: {destination}; pass overwrite=True to replace it"
        )
    if error_number == errno.ENOENT:
        raise FileNotFoundError(error_number, os.strerror(error_number), destination)
    raise OSError(error_number, os.strerror(error_number), destination)


def _publish_journal_name(destination_name: str) -> str:
    return f".{destination_name}.figure-export-journal.json"


def _publish_lock_name(destination_name: str) -> str:
    return f".{destination_name}.figure-export.lock"


@contextmanager
def _directory_publish_lock(
    parent: _ParentDirectory,
    destination_name: str,
) -> Iterator[None]:
    if fcntl is None:
        raise FigureExportError("descriptor publication locks require fcntl")
    lock_name = _publish_lock_name(destination_name)
    descriptor = os.open(
        lock_name,
        os.O_RDWR
        | os.O_CREAT
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0),
        0o600,
        dir_fd=parent.fd,
    )
    acquired = False
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise FigureExportError(f"export publish lock is not a regular file: {lock_name}")
        os.fchmod(descriptor, DEFAULT_FILE_MODE)
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        acquired = True
        yield
    finally:
        try:
            if acquired:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)


def _write_publish_journal(
    parent: _ParentDirectory,
    destination_name: str,
    *,
    staged_name: str,
    backup_name: str,
    state: str,
    old_identity: _EntryIdentity,
    new_identity: _EntryIdentity,
) -> None:
    document = {
        "journalVersion": 2,
        "destination": destination_name,
        "staged": staged_name,
        "backup": backup_name,
        "state": state,
        "oldIdentity": {
            "device": old_identity.device,
            "inode": old_identity.inode,
            "mode": old_identity.mode,
        },
        "newIdentity": {
            "device": new_identity.device,
            "inode": new_identity.inode,
            "mode": new_identity.mode,
        },
    }
    _atomic_write_bytes_at(
        parent.fd,
        _publish_journal_name(destination_name),
        _manifest_bytes(document),
        published_mode=DEFAULT_FILE_MODE,
    )
    _fsync_directory_fd(parent.fd)


def _validated_transaction_name(value: Any, *, prefix: str, label: str) -> str:
    if (
        not isinstance(value, str)
        or Path(value).name != value
        or value in {"", ".", ".."}
        or not value.startswith(prefix)
    ):
        raise FigureExportError(f"export publish journal has an invalid {label} name")
    return value


def _read_publish_journal(
    parent: _ParentDirectory,
    destination_name: str,
) -> dict[str, Any] | None:
    journal_name = _publish_journal_name(destination_name)
    if _entry_lstat(parent, journal_name) is None:
        return None
    try:
        document = json.loads(_read_regular_bytes_at(parent.fd, journal_name).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FigureExportError("export publish journal is not valid JSON") from exc
    if not isinstance(document, dict) or set(document) != {
        "journalVersion",
        "destination",
        "staged",
        "backup",
        "state",
        "oldIdentity",
        "newIdentity",
    }:
        raise FigureExportError("export publish journal has an invalid structure")
    if document["journalVersion"] != 2 or document["destination"] != destination_name:
        raise FigureExportError("export publish journal target does not match")
    state = document["state"]
    if state not in {"prepared", "old_moved", "new_moved"}:
        raise FigureExportError("export publish journal has an invalid state")
    staged_name = _validated_transaction_name(
        document["staged"],
        prefix=f".{destination_name}.tmp-",
        label="staged",
    )
    backup_name = _validated_transaction_name(
        document["backup"],
        prefix=f".{destination_name}.backup-",
        label="backup",
    )
    identities: dict[str, _EntryIdentity] = {}
    for document_key, result_key in (
        ("oldIdentity", "old_identity"),
        ("newIdentity", "new_identity"),
    ):
        raw_identity = document[document_key]
        if not isinstance(raw_identity, dict) or set(raw_identity) != {
            "device",
            "inode",
            "mode",
        }:
            raise FigureExportError("export publish journal has an invalid entry identity")
        values = (raw_identity["device"], raw_identity["inode"], raw_identity["mode"])
        if any(isinstance(value, bool) or not isinstance(value, int) for value in values):
            raise FigureExportError("export publish journal identity must contain integers")
        identities[result_key] = _EntryIdentity(*values)
    return {
        "state": state,
        "staged": staged_name,
        "backup": backup_name,
        **identities,
    }


def _clear_publish_journal(parent: _ParentDirectory, destination_name: str) -> None:
    try:
        os.unlink(_publish_journal_name(destination_name), dir_fd=parent.fd)
    except FileNotFoundError:
        pass
    _fsync_directory_fd(parent.fd)


def _require_transaction_directory(
    parent: _ParentDirectory,
    name: str,
) -> bool:
    entry_stat = _entry_lstat(parent, name)
    if entry_stat is None:
        return False
    if stat.S_ISLNK(entry_stat.st_mode) or not stat.S_ISDIR(entry_stat.st_mode):
        raise FigureExportError(f"export transaction entry changed type: {name}")
    return True


def _recover_directory_publish_locked(
    parent: _ParentDirectory,
    destination: Path,
    *,
    directory_validator: Callable[[str], _EntryIdentity] | None = None,
) -> None:
    validate_directory = directory_validator or (
        lambda name: _validate_export_directory(parent, name, expected_plan=None)
    )
    journal = _read_publish_journal(parent, destination.name)
    if journal is None:
        return
    staged_name = journal["staged"]
    backup_name = journal["backup"]
    state = journal["state"]
    old_identity = journal["old_identity"]
    new_identity = journal["new_identity"]
    staged_exists = _require_transaction_directory(parent, staged_name)
    backup_exists = _require_transaction_directory(parent, backup_name)
    destination_exists = _require_transaction_directory(parent, destination.name)
    staged_stat = _entry_lstat(parent, staged_name)
    backup_stat = _entry_lstat(parent, backup_name)
    destination_stat = _entry_lstat(parent, destination.name)
    if backup_exists and (
        backup_stat is None or not _same_identity(backup_stat, old_identity)
    ):
        raise FigureExportError("export publish backup identity does not match its journal")
    if staged_exists and (
        staged_stat is None or not _same_identity(staged_stat, new_identity)
    ):
        raise FigureExportError("export publish staging identity does not match its journal")
    if destination_exists and (
        destination_stat is None
        or not (
            _same_identity(destination_stat, old_identity)
            or _same_identity(destination_stat, new_identity)
        )
    ):
        raise FigureExportError(
            "export destination identity does not match its publish journal; "
            "refusing destructive recovery"
        )

    if backup_exists and not destination_exists:
        _atomic_directory_rename(
            parent.path / backup_name,
            destination,
            exchange=False,
            parent_fd=parent.fd,
        )
        _fsync_directory_fd(parent.fd)
        if staged_exists:
            _remove_directory_at(parent, staged_name)
        _clear_publish_journal(parent, destination.name)
        return

    if backup_exists and destination_exists and not staged_exists:
        if destination_stat is None or not _same_identity(destination_stat, new_identity):
            raise FigureExportError("export publish journal destination is not the new output")
        try:
            validate_directory(destination.name)
        except Exception:
            _atomic_directory_rename(
                destination,
                parent.path / staged_name,
                exchange=False,
                parent_fd=parent.fd,
            )
            _atomic_directory_rename(
                parent.path / backup_name,
                destination,
                exchange=False,
                parent_fd=parent.fd,
            )
            _remove_directory_at(parent, staged_name)
        else:
            _remove_directory_at(parent, backup_name)
        _fsync_directory_fd(parent.fd)
        _clear_publish_journal(parent, destination.name)
        return

    if backup_exists and destination_exists and staged_exists:
        raise FigureExportError("ambiguous export publish journal; refusing destructive recovery")

    if not backup_exists and destination_exists:
        if state == "old_moved":
            raise FigureExportError("export publish backup is missing; recovery cannot be proven safe")
        expected_destination_identity = (
            old_identity if state == "prepared" else new_identity
        )
        if destination_stat is None or not _same_identity(
            destination_stat,
            expected_destination_identity,
        ):
            raise FigureExportError("export publish journal state and destination disagree")
        validate_directory(destination.name)
        if staged_exists:
            if state != "prepared":
                raise FigureExportError("export publish journal and staging state disagree")
            _remove_directory_at(parent, staged_name)
        _clear_publish_journal(parent, destination.name)
        return

    if not backup_exists and not destination_exists and staged_exists and state == "prepared":
        validate_directory(staged_name)
        _atomic_directory_rename(
            parent.path / staged_name,
            destination,
            exchange=False,
            parent_fd=parent.fd,
        )
        _fsync_directory_fd(parent.fd)
        _clear_publish_journal(parent, destination.name)
        return

    raise FigureExportError("export publish journal cannot be recovered without data loss")


def _recover_directory_publish_with_parent(
    parent: _ParentDirectory,
    destination: Path,
) -> None:
    with _directory_publish_lock(parent, destination.name):
        parent.verify()
        _recover_directory_publish_locked(parent, destination)
        parent.verify()


def _recover_directory_publish(destination: Path) -> None:
    """Recover or finish an interrupted CIFS directory replacement."""

    with _open_parent_directory(destination.parent) as parent:
        _recover_directory_publish_with_parent(parent, destination)


def _rollback_fallback_replace(
    parent: _ParentDirectory,
    destination: Path,
    staged_name: str,
    backup_name: str,
    *,
    old_identity: _EntryIdentity,
    new_identity: _EntryIdentity,
) -> None:
    backup_exists = _require_transaction_directory(parent, backup_name)
    destination_exists = _require_transaction_directory(parent, destination.name)
    staged_exists = _require_transaction_directory(parent, staged_name)
    backup_stat = _entry_lstat(parent, backup_name)
    destination_stat = _entry_lstat(parent, destination.name)
    staged_stat = _entry_lstat(parent, staged_name)
    if backup_exists and (
        backup_stat is None or not _same_identity(backup_stat, old_identity)
    ):
        raise FigureExportError("cannot roll back an export backup with changed identity")
    if staged_exists and (
        staged_stat is None or not _same_identity(staged_stat, new_identity)
    ):
        raise FigureExportError("cannot roll back an export staging directory with changed identity")
    if backup_exists:
        if destination_exists:
            if staged_exists:
                raise FigureExportError(
                    "cannot restore old export because an unexpected destination appeared"
                )
            if destination_stat is None or not _same_identity(
                destination_stat,
                new_identity,
            ):
                raise FigureExportError(
                    "cannot restore old export over a destination with changed identity"
                )
            _atomic_directory_rename(
                destination,
                parent.path / staged_name,
                exchange=False,
                parent_fd=parent.fd,
            )
        _atomic_directory_rename(
            parent.path / backup_name,
            destination,
            exchange=False,
            parent_fd=parent.fd,
        )
        _fsync_directory_fd(parent.fd)
        if _require_transaction_directory(parent, staged_name):
            _remove_directory_at(parent, staged_name)
    _clear_publish_journal(parent, destination.name)


def _fallback_replace_directory_locked(
    parent: _ParentDirectory,
    staged: Path,
    destination: Path,
    *,
    expected_identity: _EntryIdentity,
    directory_validator: Callable[[str], _EntryIdentity] | None = None,
) -> None:
    """Crash-recoverable CIFS fallback when atomic exchange is unavailable.

    CIFS mounts commonly implement ``RENAME_NOREPLACE`` but reject
    ``RENAME_EXCHANGE``.  This journaled two-rename transaction keeps a unique
    backup in the same parent, fsyncs every state transition, restores the old
    directory on ordinary exceptions, and lets a later request recover after a
    process crash.  On filesystems without exchange there is unavoidably a very
    short interval between the two renames during which the destination path is
    absent; the backup and journal make that interval recoverable, not invisible.
    """

    backup_name = f".{destination.name}.backup-{uuid.uuid4().hex}"
    backup_removed = False
    staged_stat = _entry_lstat(parent, staged.name)
    if staged_stat is None or not stat.S_ISDIR(staged_stat.st_mode):
        raise FigureExportError("export staging directory disappeared before publication")
    new_identity = _EntryIdentity.from_stat(staged_stat)
    validate_directory = directory_validator or (
        lambda name: _validate_export_directory(parent, name, expected_plan=None)
    )
    _write_publish_journal(
        parent,
        destination.name,
        staged_name=staged.name,
        backup_name=backup_name,
        state="prepared",
        old_identity=expected_identity,
        new_identity=new_identity,
    )
    try:
        _atomic_directory_rename(
            destination,
            parent.path / backup_name,
            exchange=False,
            parent_fd=parent.fd,
        )
        _fsync_directory_fd(parent.fd)
        backup_stat = _entry_lstat(parent, backup_name)
        if backup_stat is None or not _same_identity(backup_stat, expected_identity):
            raise FigureExportError("export destination changed during fallback publication")
        parent.verify()
        _write_publish_journal(
            parent,
            destination.name,
            staged_name=staged.name,
            backup_name=backup_name,
            state="old_moved",
            old_identity=expected_identity,
            new_identity=new_identity,
        )
        _atomic_directory_rename(
            staged,
            destination,
            exchange=False,
            parent_fd=parent.fd,
        )
        _fsync_directory_fd(parent.fd)
        parent.verify()
        validate_directory(destination.name)
        _write_publish_journal(
            parent,
            destination.name,
            staged_name=staged.name,
            backup_name=backup_name,
            state="new_moved",
            old_identity=expected_identity,
            new_identity=new_identity,
        )
        _remove_directory_at(parent, backup_name)
        _fsync_directory_fd(parent.fd)
        backup_removed = True
        _clear_publish_journal(parent, destination.name)
    except BaseException as exc:
        if backup_removed:
            # The new directory is durably committed and the old one no longer
            # exists.  A surviving journal is harmless and is cleared by the
            # next request; do not report a failure that cannot be rolled back.
            return
        try:
            _rollback_fallback_replace(
                parent,
                destination,
                staged.name,
                backup_name,
                old_identity=expected_identity,
                new_identity=new_identity,
            )
        except BaseException as rollback_exc:
            raise FigureExportError(
                "directory overwrite failed and automatic rollback did not complete; "
                "the publish journal was retained for recovery"
            ) from rollback_exc
        raise exc


def _pdf_descriptor_digest(descriptor: int) -> str:
    digest = hashlib.sha256()
    os.lseek(descriptor, 0, os.SEEK_SET)
    while True:
        chunk = os.read(descriptor, 1024 * 1024)
        if not chunk:
            return digest.hexdigest()
        digest.update(chunk)


def _same_pdf_file_metadata(
    result: os.stat_result,
    identity: _PdfFileIdentity,
) -> bool:
    return (
        _same_identity(result, identity.entry)
        and result.st_size == identity.size
        and result.st_mtime_ns == identity.mtime_ns
        and (os.name == "nt" or result.st_ctime_ns == identity.ctime_ns)
    )


def _same_pdf_snapshot(
    current: _PdfFileIdentity,
    expected: _PdfFileIdentity,
) -> bool:
    return (
        current.entry == expected.entry
        and current.size == expected.size
        and current.mtime_ns == expected.mtime_ns
        and current.sha256 == expected.sha256
        and (os.name == "nt" or current.ctime_ns == expected.ctime_ns)
    )


def _snapshot_pdf_file(
    parent: _ParentDirectory,
    name: str,
    entry_stat: os.stat_result,
) -> _PdfFileIdentity:
    descriptor = os.open(
        name,
        os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0),
        dir_fd=parent.fd,
    )
    try:
        before = os.fstat(descriptor)
        if not _same_identity(before, _EntryIdentity.from_stat(entry_stat)):
            raise FigureExportError(
                "PDF overwrite target changed while it was being opened"
            )
        digest = _pdf_descriptor_digest(descriptor)
        after = os.fstat(descriptor)
    finally:
        os.close(descriptor)
    snapshot = _PdfFileIdentity.from_stat_and_digest(before, digest)
    refreshed = _entry_lstat(parent, name)
    if (
        not _same_pdf_file_metadata(after, snapshot)
        or refreshed is None
        or not _same_pdf_file_metadata(refreshed, snapshot)
    ):
        raise FigureExportError(
            "PDF overwrite target changed while its content was being inspected"
        )
    return snapshot


def _pdf_file_matches_snapshot(
    parent: _ParentDirectory,
    name: str,
    expected: _PdfFileIdentity,
) -> bool:
    """Verify one path and descriptor against a pre-render content snapshot."""

    entry_stat = _entry_lstat(parent, name)
    if entry_stat is None or not _same_pdf_file_metadata(entry_stat, expected):
        return False
    descriptor: int | None = None
    try:
        descriptor = os.open(
            name,
            os.O_RDONLY
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NOFOLLOW", 0),
            dir_fd=parent.fd,
        )
        before = os.fstat(descriptor)
        if not _same_pdf_file_metadata(before, expected):
            return False
        digest = _pdf_descriptor_digest(descriptor)
        after = os.fstat(descriptor)
        refreshed = _entry_lstat(parent, name)
        return (
            digest == expected.sha256
            and _same_pdf_file_metadata(after, expected)
            and refreshed is not None
            and _same_pdf_file_metadata(refreshed, expected)
        )
    except OSError:
        return False
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _pdf_content_matches_snapshot(
    parent: _ParentDirectory,
    name: str,
    expected: _PdfFileIdentity,
) -> bool:
    """Compare a hard-link backup after publication changed its ctime.

    Creating/removing a hard link legitimately changes ctime on the old inode,
    so this phase pins the backup's current metadata but still requires the
    original mode, size, mtime, and complete contents.
    """

    entry_stat = _entry_lstat(parent, name)
    if (
        entry_stat is None
        or not stat.S_ISREG(entry_stat.st_mode)
        or entry_stat.st_mode != expected.entry.mode
        or entry_stat.st_size != expected.size
        or entry_stat.st_mtime_ns != expected.mtime_ns
    ):
        return False
    descriptor: int | None = None
    try:
        pinned_path = _PdfFileIdentity.from_stat_and_digest(
            entry_stat,
            expected.sha256,
        )
        descriptor = os.open(
            name,
            os.O_RDONLY
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NOFOLLOW", 0),
            dir_fd=parent.fd,
        )
        before = os.fstat(descriptor)
        pinned_descriptor = _PdfFileIdentity.from_stat_and_digest(
            before,
            expected.sha256,
        )
        if (
            before.st_mode != expected.entry.mode
            or before.st_size != expected.size
            or before.st_mtime_ns != expected.mtime_ns
        ):
            return False
        digest = _pdf_descriptor_digest(descriptor)
        after = os.fstat(descriptor)
        refreshed = _entry_lstat(parent, name)
        return (
            digest == expected.sha256
            and _same_pdf_file_metadata(after, pinned_descriptor)
            and refreshed is not None
            and _same_pdf_file_metadata(refreshed, pinned_path)
        )
    except OSError:
        return False
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _inspect_pdf_destination(
    parent: _ParentDirectory,
    destination: Path,
    *,
    overwrite: bool,
) -> _PdfFileIdentity | None:
    entry_stat = _entry_lstat(parent, destination.name)
    if entry_stat is None:
        return None
    if not overwrite:
        raise DestinationExistsError(
            f"destination already exists: {destination}; pass overwrite=True to replace it"
        )
    if stat.S_ISLNK(entry_stat.st_mode) or not stat.S_ISREG(entry_stat.st_mode):
        raise FigureExportError("PDF overwrite target must be a regular non-symlink file")
    return _snapshot_pdf_file(parent, destination.name, entry_stat)


def _verified_pdf_backup_link(
    parent: _ParentDirectory,
    destination_name: str,
    backup_name: str,
    *,
    expected_identity: _EntryIdentity,
    backup_stat: os.stat_result,
) -> bool:
    """Verify a hard-link backup when CIFS reports path-scoped inode numbers.

    A ``nounix`` CIFS mount can return distinct synthetic ``st_ino`` values for
    two paths to the same hard-linked file.  In that case an inode-only check
    falsely reports that the stable destination changed.  Keep the normal
    identity check as the fast path; this fallback pins both non-symlink paths
    and requires matching type, device, mode, size, and contents.  The lab CIFS
    client reports unstable ``st_nlink`` values for both path stats and open
    file descriptors, so link counts are deliberately not used as evidence.
    """

    flags = (
        os.O_RDONLY
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    destination_fd: int | None = None
    backup_fd: int | None = None
    try:
        # Capture both freshly created paths before opening them, then pin each
        # observation to its own nofollow descriptor below.  Do not inspect
        # ``st_nlink``: CIFS can report one or two nondeterministically.
        destination_path_stat = _entry_lstat(parent, destination_name)
        backup_path_stat = _entry_lstat(parent, backup_name)
        if destination_path_stat is None or backup_path_stat is None:
            return False
        destination_path_identity = _EntryIdentity.from_stat(destination_path_stat)
        backup_path_identity = _EntryIdentity.from_stat(backup_path_stat)
        if not _same_identity(destination_path_stat, expected_identity):
            return False
        if not _same_identity(backup_path_stat, _EntryIdentity.from_stat(backup_stat)):
            return False
        destination_fd = os.open(destination_name, flags, dir_fd=parent.fd)
        backup_fd = os.open(backup_name, flags, dir_fd=parent.fd)
        destination_fd_stat = os.fstat(destination_fd)
        backup_fd_stat = os.fstat(backup_fd)
        if not _same_identity(destination_fd_stat, destination_path_identity):
            return False
        if not _same_identity(backup_fd_stat, backup_path_identity):
            return False
        observed = (
            destination_path_stat,
            destination_fd_stat,
            backup_path_stat,
            backup_fd_stat,
        )
        if any(not stat.S_ISREG(result.st_mode) for result in observed):
            return False
        if any(result.st_dev != destination_fd_stat.st_dev for result in observed):
            return False
        if any(result.st_mode != destination_fd_stat.st_mode for result in observed):
            return False
        if any(result.st_size != destination_fd_stat.st_size for result in observed):
            return False
        while True:
            destination_chunk = os.read(destination_fd, 1024 * 1024)
            backup_chunk = os.read(backup_fd, 1024 * 1024)
            if destination_chunk != backup_chunk:
                return False
            if not destination_chunk:
                refreshed_destination = _entry_lstat(parent, destination_name)
                refreshed_backup = _entry_lstat(parent, backup_name)
                return (
                    refreshed_destination is not None
                    and refreshed_backup is not None
                    and _same_identity(
                        refreshed_destination,
                        destination_path_identity,
                    )
                    and _same_identity(refreshed_backup, backup_path_identity)
                )
    except OSError:
        return False
    finally:
        if backup_fd is not None:
            os.close(backup_fd)
        if destination_fd is not None:
            os.close(destination_fd)


def _commit_file(
    parent: _ParentDirectory,
    staged_name: str,
    destination: Path,
    *,
    overwrite: bool,
    expected_identity: _PdfFileIdentity | None,
) -> None:
    with _directory_publish_lock(parent, destination.name):
        try:
            _commit_file_locked(
                parent,
                staged_name,
                destination,
                overwrite=overwrite,
                expected_identity=expected_identity,
            )
        finally:
            try:
                os.unlink(staged_name, dir_fd=parent.fd)
            except FileNotFoundError:
                pass
            else:
                _fsync_directory_fd(parent.fd)


def _commit_file_locked(
    parent: _ParentDirectory,
    staged_name: str,
    destination: Path,
    *,
    overwrite: bool,
    expected_identity: _PdfFileIdentity | None,
) -> None:
    """Publish one staged PDF while its destination-name lock is held."""

    parent.verify()
    current = _entry_lstat(parent, destination.name)
    if expected_identity is None:
        try:
            os.link(
                staged_name,
                destination.name,
                src_dir_fd=parent.fd,
                dst_dir_fd=parent.fd,
                follow_symlinks=False,
            )
        except FileExistsError as exc:
            raise DestinationExistsError(
                f"destination already exists: {destination}; pass overwrite=True to replace it"
            ) from exc
        _fsync_directory_fd(parent.fd)
        try:
            parent.verify()
        except BaseException:
            destination_stat = _entry_lstat(parent, destination.name)
            staged_stat = _entry_lstat(parent, staged_name)
            if (
                destination_stat is not None
                and staged_stat is not None
                and destination_stat.st_dev == staged_stat.st_dev
                and destination_stat.st_ino == staged_stat.st_ino
            ):
                os.unlink(destination.name, dir_fd=parent.fd)
                _fsync_directory_fd(parent.fd)
            raise
        os.unlink(staged_name, dir_fd=parent.fd)
        _fsync_directory_fd(parent.fd)
        return
    if (
        not overwrite
        or current is None
        or not _same_identity(current, expected_identity.entry)
        or not _pdf_file_matches_snapshot(
            parent,
            destination.name,
            expected_identity,
        )
    ):
        raise FigureExportError("PDF overwrite target changed while pages were rendering")
    if stat.S_ISLNK(current.st_mode) or not stat.S_ISREG(current.st_mode):
        raise FigureExportError("PDF overwrite target must remain a regular non-symlink file")
    backup_name = f".{destination.name}.backup-{uuid.uuid4().hex}.pdf"
    os.link(
        destination.name,
        backup_name,
        src_dir_fd=parent.fd,
        dst_dir_fd=parent.fd,
        follow_symlinks=False,
    )
    backup_stat = _entry_lstat(parent, backup_name)
    backup_verified = backup_stat is not None and (
        _same_identity(backup_stat, expected_identity.entry)
        or _verified_pdf_backup_link(
            parent,
            destination.name,
            backup_name,
            expected_identity=expected_identity.entry,
            backup_stat=backup_stat,
        )
    ) and _pdf_content_matches_snapshot(
        parent,
        backup_name,
        expected_identity,
    )
    if not backup_verified:
        try:
            os.unlink(backup_name, dir_fd=parent.fd)
        except FileNotFoundError:
            pass
        raise FigureExportError("PDF overwrite target changed during publication")
    try:
        # The hard-link backup must be durable before replacing the only
        # stable destination name.  A failure here is handled as a pre-mutation
        # publish failure and removes both transaction entries.
        _fsync_directory_fd(parent.fd)
        os.replace(
            staged_name,
            destination.name,
            src_dir_fd=parent.fd,
            dst_dir_fd=parent.fd,
        )
        _fsync_directory_fd(parent.fd)
        parent.verify()
    except BaseException:
        try:
            _rollback_pdf_file_publish(
                parent,
                staged_name,
                destination.name,
                backup_name,
                expected_identity=expected_identity.entry,
            )
        except BaseException as rollback_error:
            raise FigureExportError(
                "PDF publication failed and the original target could not be restored"
            ) from rollback_error
        raise
    if not _pdf_content_matches_snapshot(
        parent,
        backup_name,
        expected_identity,
    ):
        try:
            _rollback_pdf_file_publish(
                parent,
                staged_name,
                destination.name,
                backup_name,
                expected_identity=expected_identity.entry,
            )
        except BaseException as rollback_error:
            raise FigureExportError(
                "PDF target changed during publication and could not be restored"
            ) from rollback_error
        raise FigureExportError("PDF overwrite target changed during publication")
    _finalize_pdf_file_publish(parent, destination.name, backup_name)


def _rollback_pdf_file_publish(
    parent: _ParentDirectory,
    staged_name: str,
    destination_name: str,
    backup_name: str,
    *,
    expected_identity: _EntryIdentity,
) -> None:
    """Restore the pre-publish PDF state after a replace-phase failure."""

    staged_still_exists = _entry_lstat(parent, staged_name) is not None
    current = _entry_lstat(parent, destination_name)
    if (
        staged_still_exists
        and current is not None
        and _same_identity(current, expected_identity)
    ):
        # ``os.replace(staged, destination)`` failed before mutating either
        # name.  Renaming two hard links to the same inode is a POSIX no-op, so
        # explicitly remove the backup name instead of attempting a rollback.
        try:
            os.unlink(backup_name, dir_fd=parent.fd)
        except FileNotFoundError:
            pass
    else:
        os.replace(
            backup_name,
            destination_name,
            src_dir_fd=parent.fd,
            dst_dir_fd=parent.fd,
        )
        # When destination already refers to the old inode, POSIX permits the
        # hard-link rename above to be a no-op.  Remove the remaining backup
        # name explicitly after confirming that it still exists.
        if _entry_lstat(parent, backup_name) is not None:
            os.unlink(backup_name, dir_fd=parent.fd)
    _fsync_directory_fd(parent.fd)


def _finalize_pdf_file_publish(
    parent: _ParentDirectory,
    destination_name: str,
    backup_name: str,
) -> None:
    """Remove a PDF backup without reporting a committed export as failed.

    If backup removal fails before changing the directory, the old PDF can
    still be restored and the export fails closed.  Once the backup name is
    gone, the new destination is the only recoverable state.  A cleanup fsync
    failure must therefore not be surfaced as an export failure: the publish
    itself was already fsynced and reporting failure would falsely imply that
    the old destination remains visible.
    """

    try:
        os.unlink(backup_name, dir_fd=parent.fd)
    except FileNotFoundError:
        pass
    except OSError as cleanup_error:
        if _entry_lstat(parent, backup_name) is not None:
            try:
                os.replace(
                    backup_name,
                    destination_name,
                    src_dir_fd=parent.fd,
                    dst_dir_fd=parent.fd,
                )
                _fsync_directory_fd(parent.fd)
            except BaseException as rollback_error:
                raise FigureExportError(
                    "PDF backup cleanup failed and the original target could not be restored"
                ) from rollback_error
            raise FigureExportError(
                "PDF backup cleanup failed; publication was rolled back"
            ) from cleanup_error
        # The unlink completed before raising.  Treat the new PDF as committed.
    try:
        _fsync_directory_fd(parent.fd)
    except OSError:
        # Publication and its first directory fsync already succeeded.  With
        # no named backup left there is no safe state to roll back to.
        pass


def _commit_directory(
    parent: _ParentDirectory,
    staged: Path,
    destination: Path,
    *,
    overwrite: bool,
    expected_identity: _EntryIdentity | None,
    plan: ExportPlan,
) -> None:
    with _directory_publish_lock(parent, destination.name):
        parent.verify()
        _recover_directory_publish_locked(parent, destination)
        if expected_identity is None:
            try:
                _atomic_directory_rename(
                    staged,
                    destination,
                    exchange=False,
                    parent_fd=parent.fd,
                )
                _fsync_directory_fd(parent.fd)
                parent.verify()
            except BaseException:
                if _entry_lstat(parent, destination.name) is not None and _entry_lstat(parent, staged.name) is None:
                    try:
                        _atomic_directory_rename(
                            destination,
                            staged,
                            exchange=False,
                            parent_fd=parent.fd,
                        )
                        _fsync_directory_fd(parent.fd)
                    except BaseException:
                        pass
                raise
            return

        if not overwrite:
            raise DestinationExistsError(
                f"destination already exists: {destination}; pass overwrite=True to replace it"
            )
        current_identity = _validate_export_directory(
            parent,
            destination.name,
            expected_plan=None,
        )
        if current_identity != expected_identity:
            raise FigureExportError("export destination changed while pages were rendering")
        try:
            _atomic_directory_rename(
                staged,
                destination,
                exchange=True,
                parent_fd=parent.fd,
            )
        except OSError as exc:
            unsupported = {errno.EINVAL, errno.ENOSYS, errno.EOPNOTSUPP}
            if hasattr(errno, "ENOTSUP"):
                unsupported.add(errno.ENOTSUP)
            if exc.errno not in unsupported:
                raise
            _fallback_replace_directory_locked(
                parent,
                staged,
                destination,
                expected_identity=expected_identity,
            )
            return
        old_stat = _entry_lstat(parent, staged.name)
        try:
            if old_stat is None or not _same_identity(old_stat, expected_identity):
                raise FigureExportError("export destination changed during atomic exchange")
            _fsync_directory_fd(parent.fd)
            parent.verify()
        except BaseException:
            _atomic_directory_rename(
                staged,
                destination,
                exchange=True,
                parent_fd=parent.fd,
            )
            _fsync_directory_fd(parent.fd)
            raise
        _remove_directory_at(parent, staged.name)
        _fsync_directory_fd(parent.fd)


def _pdf_utf16_literal(value: str) -> bytes:
    """Return a PDF literal string containing UTF-16BE text with a BOM."""

    escaped = bytearray()
    for byte in b"\xfe\xff" + value.encode("utf-16-be"):
        replacement = {
            ord("\\"): b"\\\\",
            ord("("): b"\\(",
            ord(")"): b"\\)",
            0x08: b"\\b",
            0x09: b"\\t",
            0x0A: b"\\n",
            0x0C: b"\\f",
            0x0D: b"\\r",
        }.get(byte)
        escaped.extend(replacement if replacement is not None else bytes((byte,)))
    return b"(" + bytes(escaped) + b")"


def _write_pdf_object(
    stream: BinaryIO,
    offsets: list[int],
    object_number: int,
    contents: bytes,
) -> None:
    offsets[object_number] = stream.tell()
    stream.write(f"{object_number} 0 obj\n".encode("ascii"))
    stream.write(contents)
    if not contents.endswith(b"\n"):
        stream.write(b"\n")
    stream.write(b"endobj\n")


def _lossless_rgb_bytes(image: Image.Image) -> bytes:
    """Return a Flate-compressed, byte-exact DeviceRGB raster."""

    return zlib.compress(image.tobytes(), level=6)


def write_streaming_pdf(
    stream: BinaryIO,
    page_count: int,
    image_provider: Callable[[int], Image.Image],
    *,
    title: str,
    resolution: float = 150.0,
    export_metadata: Mapping[str, Any] | None = None,
) -> None:
    """Write a raster PDF while retaining only the current page image.

    ``image_provider`` is called with each zero-based page index.  The writer
    owns the returned image and closes it after its lossless RGB stream has been
    written, including when encoding fails.  The page count must be known up
    front so the single authoritative PDF page tree can be emitted before any
    raster page is requested.

    Pillow 10.x's incremental ``append=True`` PDF path corrupts the trailer
    chain after four appends (``PdfFormatError: trailer loop found``).  The
    project's supported Pillow range includes that release, so construct the
    small PDF object graph directly.  Every rendered RGB page is Flate
    compressed, preserving exact preview pixels.
    """

    if not math.isfinite(resolution) or resolution <= 0:
        raise FigureExportValidationError("PDF resolution must be positive and finite")
    if (
        isinstance(page_count, bool)
        or not isinstance(page_count, int)
        or page_count <= 0
    ):
        raise FigureExportValidationError("PDF export requires at least one page")
    if not callable(image_provider):
        raise FigureExportValidationError("PDF image provider must be callable")
    if not isinstance(title, str):
        raise FigureExportValidationError("PDF title must be a string")
    if export_metadata is not None and not isinstance(export_metadata, Mapping):
        raise FigureExportValidationError("PDF export metadata must be a mapping")
    metadata_document = (
        {}
        if export_metadata is None
        else _manifest_json_value(export_metadata, label="PDF export metadata")
    )
    metadata_bytes = json.dumps(
        metadata_document,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    metadata_digest = hashlib.sha256(metadata_bytes).hexdigest()

    # 1: catalog, 2: pages tree, then page/content/image triples and an Info obj.
    info_object = 3 + 3 * page_count
    object_count = info_object
    offsets = [0] * (object_count + 1)
    page_objects = [3 + 3 * index for index in range(page_count)]

    stream.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    _write_pdf_object(
        stream,
        offsets,
        1,
        b"<< /Type /Catalog /Pages 2 0 R >>",
    )
    kids = b" ".join(f"{number} 0 R".encode("ascii") for number in page_objects)
    _write_pdf_object(
        stream,
        offsets,
        2,
        b"<< /Type /Pages /Count "
        + str(page_count).encode("ascii")
        + b" /Kids [ "
        + kids
        + b" ] >>",
    )

    for index in range(page_count):
        page_object = page_objects[index]
        contents_object = page_object + 1
        image_object = page_object + 2
        rendered = image_provider(index)
        rgb_image: Image.Image | None = None
        try:
            rgb_image = rendered.convert("RGB")
            width, height = rgb_image.size
            compressed_rgb = _lossless_rgb_bytes(rgb_image)
        finally:
            if rgb_image is not None and rgb_image is not rendered:
                rgb_image.close()
            rendered.close()

        width_points = width * 72.0 / resolution
        height_points = height * 72.0 / resolution
        width_text = f"{width_points:.6f}".rstrip("0").rstrip(".")
        height_text = f"{height_points:.6f}".rstrip("0").rstrip(".")
        media_box = f"0 0 {width_text} {height_text}".encode("ascii")
        _write_pdf_object(
            stream,
            offsets,
            page_object,
            b"<< /Type /Page /Parent 2 0 R /MediaBox [ "
            + media_box
            + b" ] /Resources << /ProcSet [ /PDF /ImageC ] "
            + b"/XObject << /image "
            + f"{image_object} 0 R".encode("ascii")
            + b" >> >> /Contents "
            + f"{contents_object} 0 R".encode("ascii")
            + b" >>",
        )
        page_commands = (
            f"q {width_text} 0 0 {height_text} 0 0 cm /image Do Q\n"
        ).encode("ascii")
        _write_pdf_object(
            stream,
            offsets,
            contents_object,
            b"<< /Length "
            + str(len(page_commands)).encode("ascii")
            + b" >>\nstream\n"
            + page_commands
            + b"endstream",
        )
        _write_pdf_object(
            stream,
            offsets,
            image_object,
            b"<< /Type /XObject /Subtype /Image /Width "
            + str(width).encode("ascii")
            + b" /Height "
            + str(height).encode("ascii")
            + b" /ColorSpace /DeviceRGB /BitsPerComponent 8 "
            + b"/Filter /FlateDecode /Length "
            + str(len(compressed_rgb)).encode("ascii")
            + b" >>\nstream\n"
            + compressed_rgb
            + b"\nendstream",
        )
        del compressed_rgb

    _write_pdf_object(
        stream,
        offsets,
        info_object,
        b"<< /Title "
        + _pdf_utf16_literal(title)
        + b" /RFMExportManifest "
        + _pdf_utf16_literal(metadata_bytes.decode("utf-8"))
        + b" /RFMExportManifestSHA256 "
        + _pdf_utf16_literal(metadata_digest)
        + b" >>",
    )
    xref_offset = stream.tell()
    stream.write(f"xref\n0 {object_count + 1}\n".encode("ascii"))
    stream.write(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        if not 0 < offset <= 9_999_999_999:
            raise FigureExportError("PDF object offset exceeds the PDF 1.4 xref limit")
        stream.write(f"{offset:010d} 00000 n \n".encode("ascii"))
    stream.write(
        b"trailer\n<< /Size "
        + str(object_count + 1).encode("ascii")
        + b" /Root 1 0 R /Info "
        + f"{info_object} 0 R".encode("ascii")
        + b" >>\nstartxref\n"
        + str(xref_offset).encode("ascii")
        + b"\n%%EOF\n"
    )
    stream.flush()


def _write_pdf_document(
    stream: BinaryIO,
    generated_pages: Sequence[GeneratedPage],
    *,
    plan: ExportPlan,
    renderer: PillowFigureRenderer,
    data_provider: PlotDataProvider | None,
    title: str,
    resolution: float = 150.0,
) -> None:
    """Render a shared export plan through :func:`write_streaming_pdf`."""

    def image_provider(index: int) -> Image.Image:
        generated = generated_pages[index]
        return renderer.render_page(
            generated.unit_id,
            generated.page,
            data_provider=data_provider,
        )

    if any(page.trim_outer_margins for page in plan.pages):
        # Individual PDF page boxes give the dimensions after trimming.
        dimensions = {"canvasWidthPixels": renderer.page_size[0],
                      "canvasHeightPixels": renderer.page_size[1]}
    else:
        dimensions = {"widthPixels": renderer.page_size[0], "heightPixels": renderer.page_size[1]}
    write_streaming_pdf(
        stream,
        len(generated_pages),
        image_provider,
        title=title,
        resolution=resolution,
        export_metadata={
            "manifestVersion": EXPORT_MANIFEST_VERSION,
            "producer": EXPORT_PRODUCER,
            "format": FigureFormat.PDF.value,
            "spec": _manifest_spec(plan),
            "pages": [
                {
                    "unitId": generated.unit_id,
                    "unitPosition": generated.unit_position,
                    "pageIndex": generated.page_index,
                    "pageName": generated.page.name,
                }
                for generated in generated_pages
            ],
            "rendering": {
                **dimensions,
                "resolutionDpi": resolution,
                "encoding": "FlateDecode DeviceRGB 8-bit",
            },
        },
    )


def _path_is_link_like(path: Path) -> bool:
    """Return whether ``path`` is a symlink or a Windows junction."""

    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    return bool(is_junction is not None and is_junction())


def _path_lstat(path: Path) -> os.stat_result | None:
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def _path_parent_identity(path: Path) -> _EntryIdentity:
    result = _path_lstat(path)
    if (
        result is None
        or _path_is_link_like(path)
        or not stat.S_ISDIR(result.st_mode)
    ):
        raise FigureExportError(f"export parent must be a real directory: {path}")
    return _EntryIdentity.from_stat(result)


def _verify_path_parent(path: Path, expected: _EntryIdentity) -> None:
    result = _path_lstat(path)
    if (
        result is None
        or _path_is_link_like(path)
        or not stat.S_ISDIR(result.st_mode)
        or not _same_identity(result, expected)
    ):
        raise FigureExportError(
            f"export parent directory was replaced while rendering: {path}"
        )


def _read_regular_path(
    path: Path,
    *,
    maximum_size: int = 16 * 1024 * 1024,
) -> bytes:
    before = _path_lstat(path)
    if (
        before is None
        or _path_is_link_like(path)
        or not stat.S_ISREG(before.st_mode)
    ):
        raise FigureExportError(f"export member is not a regular file: {path.name}")
    if before.st_size > maximum_size:
        raise FigureExportError(f"export metadata file is too large: {path.name}")
    descriptor = os.open(
        path,
        os.O_RDONLY
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_CLOEXEC", 0),
    )
    try:
        opened = os.fstat(descriptor)
        if not _same_identity(opened, _EntryIdentity.from_stat(before)):
            raise FigureExportError(
                f"export member changed while it was being opened: {path.name}"
            )
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(descriptor, min(1024 * 1024, maximum_size + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if total > maximum_size:
                raise FigureExportError(
                    f"export metadata file is too large: {path.name}"
                )
        after = os.fstat(descriptor)
    finally:
        os.close(descriptor)
    refreshed = _path_lstat(path)
    if (
        refreshed is None
        or not _same_identity(after, _EntryIdentity.from_stat(before))
        or not _same_identity(refreshed, _EntryIdentity.from_stat(before))
        or refreshed.st_size != before.st_size
    ):
        raise FigureExportError(
            f"export member changed while it was being read: {path.name}"
        )
    return b"".join(chunks)


def _same_regular_file_stat(
    current: os.stat_result,
    expected: os.stat_result,
) -> bool:
    """Compare stat snapshots produced within the same Windows/POSIX API domain."""

    return (
        stat.S_ISREG(current.st_mode)
        and stat.S_ISREG(expected.st_mode)
        and current.st_dev == expected.st_dev
        and current.st_ino == expected.st_ino
        and current.st_mode == expected.st_mode
        and current.st_size == expected.st_size
        and current.st_mtime_ns == expected.st_mtime_ns
        and (os.name == "nt" or current.st_ctime_ns == expected.st_ctime_ns)
    )


def _snapshot_pdf_path(path: Path) -> _PdfFileIdentity:
    before = _path_lstat(path)
    if (
        before is None
        or _path_is_link_like(path)
        or not stat.S_ISREG(before.st_mode)
    ):
        raise FigureExportError("PDF overwrite target must be a regular non-symlink file")
    descriptor = os.open(
        path,
        os.O_RDONLY
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_CLOEXEC", 0),
    )
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode) or opened.st_size != before.st_size:
            raise FigureExportError(
                "PDF overwrite target changed while it was being opened"
            )
        digest = _pdf_descriptor_digest(descriptor)
        after = os.fstat(descriptor)
    finally:
        os.close(descriptor)
    refreshed = _path_lstat(path)
    if (
        refreshed is None
        or not _same_regular_file_stat(after, opened)
        or not _same_regular_file_stat(refreshed, before)
    ):
        raise FigureExportError(
            "PDF overwrite target changed while its content was being inspected"
        )
    return _PdfFileIdentity.from_stat_and_digest(refreshed, digest)


def _pdf_path_matches_snapshot(path: Path, expected: _PdfFileIdentity) -> bool:
    try:
        return _same_pdf_snapshot(_snapshot_pdf_path(path), expected)
    except (FigureExportError, OSError):
        return False


def _validate_export_directory_path(
    path: Path,
    *,
    expected_plan: ExportPlan | None,
) -> _EntryIdentity:
    directory_stat = _path_lstat(path)
    if (
        directory_stat is None
        or _path_is_link_like(path)
        or not stat.S_ISDIR(directory_stat.st_mode)
    ):
        raise FigureExportError(f"export target must be a real directory: {path}")
    identity = _EntryIdentity.from_stat(directory_stat)
    try:
        document = json.loads(
            _read_regular_path(path / EXPORT_MANIFEST_NAME).decode("utf-8")
        )
    except (
        FileNotFoundError,
        UnicodeDecodeError,
        json.JSONDecodeError,
        FigureExportError,
    ) as exc:
        raise FigureExportError(
            f"refusing to overwrite unverified directory {path}: "
            f"{EXPORT_MANIFEST_NAME} is missing or invalid"
        ) from exc
    if not isinstance(document, dict) or set(document) != {
        "manifestVersion",
        "producer",
        "format",
        "spec",
        "files",
    }:
        raise FigureExportError("export manifest has an invalid top-level structure")
    manifest_version = document["manifestVersion"]
    if (
        isinstance(manifest_version, bool)
        or not isinstance(manifest_version, int)
        or manifest_version not in {1, EXPORT_MANIFEST_VERSION}
    ):
        raise FigureExportError("export manifest version is not supported")
    if document["producer"] != EXPORT_PRODUCER:
        raise FigureExportError("export manifest producer marker does not match")
    figure_format = document["format"]
    if figure_format not in {FigureFormat.PNG.value, FigureFormat.SVG.value}:
        raise FigureExportError("export manifest format is not a directory format")
    _validate_manifest_spec_shape(document["spec"], manifest_version=manifest_version)
    if expected_plan is not None:
        if figure_format != expected_plan.format.value:
            raise FigureExportError("existing export format does not match this plan")
        expected_spec = (
            _manifest_v1_spec(expected_plan)
            if manifest_version == 1
            else _manifest_spec(expected_plan)
        )
        if document["spec"] != expected_spec:
            raise FigureExportError("existing export spec does not match this plan")

    files = document["files"]
    if not isinstance(files, list) or not files:
        raise FigureExportError("export manifest files must be a non-empty list")
    expected_metadata = _metadata_from_manifest_spec(document["spec"], figure_format)
    file_names: list[str] = []
    for index, entry in enumerate(files):
        if not isinstance(entry, dict) or set(entry) != {
            "file",
            "unitId",
            "unitPosition",
            "pageIndex",
            "pageName",
            "size",
            "sha256",
        }:
            raise FigureExportError("export manifest contains an invalid file entry")
        metadata = {
            key: entry[key]
            for key in ("file", "unitId", "unitPosition", "pageIndex", "pageName")
        }
        if index >= len(expected_metadata) or metadata != expected_metadata[index]:
            raise FigureExportError("existing export page structure does not match this plan")
        filename = entry["file"]
        if (
            not isinstance(filename, str)
            or Path(filename).name != filename
            or filename in {"", ".", "..", EXPORT_MANIFEST_NAME}
            or Path(filename).suffix.lower() != f".{figure_format}"
        ):
            raise FigureExportError("export manifest contains an unsafe page filename")
        if filename in file_names:
            raise FigureExportError("export manifest contains duplicate page filenames")
        if (
            isinstance(entry["size"], bool)
            or not isinstance(entry["size"], int)
            or entry["size"] < 0
        ):
            raise FigureExportError("export manifest contains an invalid page size")
        digest = entry["sha256"]
        if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
            raise FigureExportError("export manifest contains an invalid page checksum")
        file_names.append(filename)
    if len(files) != len(expected_metadata):
        raise FigureExportError("existing export page count does not match this plan")
    if {entry.name for entry in os.scandir(path)} != {
        EXPORT_MANIFEST_NAME,
        *file_names,
    }:
        raise FigureExportError("export directory contents do not match its manifest")
    for entry in files:
        contents = _read_regular_path(
            path / entry["file"],
            maximum_size=max(16 * 1024 * 1024, entry["size"] + 1),
        )
        if (
            len(contents) != entry["size"]
            or hashlib.sha256(contents).hexdigest() != entry["sha256"]
        ):
            raise FigureExportError("export page checksum does not match its manifest")
    refreshed = _path_lstat(path)
    if refreshed is None or not _same_identity(refreshed, identity):
        raise FigureExportError("export directory changed while it was being validated")
    return identity


def _write_path_bytes(path: Path, contents: bytes) -> None:
    descriptor = os.open(
        path,
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_CLOEXEC", 0),
        0o600,
    )
    try:
        with os.fdopen(descriptor, "wb") as stream:
            descriptor = -1
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(path, DEFAULT_FILE_MODE)
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def _copy_binary_stream_to_path(path: Path, source: BinaryIO) -> None:
    """Copy an already rendered stream into a durable exclusive path."""

    descriptor = os.open(
        path,
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_CLOEXEC", 0),
        0o600,
    )
    try:
        with os.fdopen(descriptor, "wb") as destination:
            descriptor = -1
            shutil.copyfileobj(source, destination, length=1024 * 1024)
            destination.flush()
            os.fsync(destination.fileno())
        os.chmod(path, DEFAULT_FILE_MODE)
    finally:
        if descriptor >= 0:
            os.close(descriptor)


@contextmanager
def _path_publish_lock(parent: Path, destination_name: str) -> Iterator[None]:
    lock_path = parent / _publish_lock_name(destination_name)
    existing = _path_lstat(lock_path)
    if existing is not None and (
        _path_is_link_like(lock_path) or not stat.S_ISREG(existing.st_mode)
    ):
        raise FigureExportError(
            f"export publish lock is not a regular file: {lock_path.name}"
        )
    descriptor = os.open(
        lock_path,
        os.O_RDWR
        | os.O_CREAT
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_NOINHERIT", 0)
        | getattr(os, "O_CLOEXEC", 0),
        0o600,
    )
    acquired = False
    try:
        opened = os.fstat(descriptor)
        refreshed = _path_lstat(lock_path)
        if (
            refreshed is None
            or _path_is_link_like(lock_path)
            or not stat.S_ISREG(opened.st_mode)
            or not _same_identity(refreshed, _EntryIdentity.from_stat(opened))
        ):
            raise FigureExportError(
                f"export publish lock changed while opening: {lock_path.name}"
            )
        if msvcrt is not None:
            if opened.st_size == 0:
                os.write(descriptor, b"\0")
                os.fsync(descriptor)
            os.lseek(descriptor, 0, os.SEEK_SET)
            msvcrt.locking(descriptor, msvcrt.LK_LOCK, 1)
        elif fcntl is not None:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
        else:  # pragma: no cover - every supported host has one backend.
            raise FigureExportError("no advisory file-lock backend is available")
        acquired = True
        yield
    finally:
        try:
            if acquired and msvcrt is not None:
                os.lseek(descriptor, 0, os.SEEK_SET)
                msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
            elif acquired and fcntl is not None:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)


def _commit_pdf_path(
    parent: Path,
    parent_identity: _EntryIdentity,
    staged: Path,
    destination: Path,
    *,
    overwrite: bool,
    expected_identity: _PdfFileIdentity | None,
) -> None:
    with _path_publish_lock(parent, destination.name):
        _verify_path_parent(parent, parent_identity)
        current = _path_lstat(destination)
        if expected_identity is None:
            if current is not None:
                raise DestinationExistsError(
                    f"destination already exists: {destination}; "
                    "pass overwrite=True to replace it"
                )
            try:
                os.rename(staged, destination)
            except FileExistsError as exc:
                raise DestinationExistsError(
                    f"destination already exists: {destination}; "
                    "pass overwrite=True to replace it"
                ) from exc
            return
        if (
            not overwrite
            or current is None
            or _path_is_link_like(destination)
            or not stat.S_ISREG(current.st_mode)
            or not _pdf_path_matches_snapshot(destination, expected_identity)
        ):
            raise FigureExportError("PDF overwrite target changed while pages were rendering")
        backup = parent / f".{destination.name}.backup-{uuid.uuid4().hex}.pdf"
        shutil.copy2(destination, backup, follow_symlinks=False)
        backup_snapshot = _snapshot_pdf_path(backup)
        if (
            backup_snapshot.size != expected_identity.size
            or backup_snapshot.sha256 != expected_identity.sha256
        ):
            backup.unlink(missing_ok=True)
            raise FigureExportError("PDF overwrite backup could not be verified")
        staged_snapshot = _snapshot_pdf_path(staged)
        try:
            os.replace(staged, destination)
            published = _snapshot_pdf_path(destination)
            if (
                published.size != staged_snapshot.size
                or published.sha256 != staged_snapshot.sha256
            ):
                raise FigureExportError("published PDF does not match the staged file")
        except BaseException:
            if backup.exists():
                os.replace(backup, destination)
            raise
        backup.unlink(missing_ok=True)


def _commit_directory_path(
    parent: Path,
    parent_identity: _EntryIdentity,
    staged: Path,
    destination: Path,
    *,
    overwrite: bool,
    expected_identity: _EntryIdentity | None,
    plan: ExportPlan,
) -> None:
    staged_identity = _EntryIdentity.from_stat(staged.lstat())
    with _path_publish_lock(parent, destination.name):
        _verify_path_parent(parent, parent_identity)
        current = _path_lstat(destination)
        if expected_identity is None:
            if current is not None:
                raise DestinationExistsError(
                    f"destination already exists: {destination}; "
                    "pass overwrite=True to replace it"
                )
            try:
                os.rename(staged, destination)
            except FileExistsError as exc:
                raise DestinationExistsError(
                    f"destination already exists: {destination}; "
                    "pass overwrite=True to replace it"
                ) from exc
            _validate_export_directory_path(destination, expected_plan=plan)
            return
        if not overwrite:
            raise DestinationExistsError(
                f"destination already exists: {destination}; pass overwrite=True to replace it"
            )
        current_identity = _validate_export_directory_path(
            destination,
            expected_plan=None,
        )
        if current_identity != expected_identity:
            raise FigureExportError("export destination changed while pages were rendering")
        backup = parent / f".{destination.name}.backup-{uuid.uuid4().hex}"
        os.rename(destination, backup)
        try:
            os.rename(staged, destination)
            published_identity = _validate_export_directory_path(
                destination,
                expected_plan=plan,
            )
            if published_identity != staged_identity:
                raise FigureExportError(
                    "export destination changed during directory publication"
                )
        except BaseException:
            published = _path_lstat(destination)
            if published is not None:
                if not _same_identity(published, staged_identity):
                    raise FigureExportError(
                        "directory publication failed and an unexpected destination "
                        "prevents automatic rollback"
                    )
                shutil.rmtree(destination)
            if backup.exists():
                os.rename(backup, destination)
            raise
        shutil.rmtree(backup)


def _export_figures_path_backend(
    plan: ExportPlan,
    *,
    data_provider: PlotDataProvider | None,
    renderer: PillowFigureRenderer,
    overwrite: bool,
    before_publish: Callable[[], None] | None,
) -> ExportResult:
    """Windows-safe publication using closed handles and absolute paths.

    Windows lacks POSIX ``dir_fd`` operations and atomic exchange of non-empty
    directories.  This backend retains the same validation and staging
    contract, serializes publishers with a byte-range lock, and uses an
    explicitly verified backup/rollback for directory replacement.
    """

    destination = plan.destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    parent = destination.parent
    parent_identity = _path_parent_identity(parent)
    generated_pages = tuple(iter_generated_pages(plan))
    if plan.format is FigureFormat.PDF:
        existing = _path_lstat(destination)
        if existing is not None and not overwrite:
            raise DestinationExistsError(
                f"destination already exists: {destination}; pass overwrite=True to replace it"
            )
        expected_identity = (
            None if existing is None else _snapshot_pdf_path(destination)
        )
        staged = parent / f".{destination.name}.tmp-{uuid.uuid4().hex}.pdf"
        with tempfile.TemporaryFile(
            mode="w+b",
            prefix="rfmapping-figure-export-",
            suffix=".pdf",
        ) as rendered_pdf:
            _write_pdf_document(
                rendered_pdf,
                generated_pages,
                plan=plan,
                renderer=renderer,
                data_provider=data_provider,
                title=destination.stem,
            )
            rendered_pdf.flush()
            os.fsync(rendered_pdf.fileno())
            _verify_path_parent(parent, parent_identity)
            try:
                rendered_pdf.seek(0)
                _copy_binary_stream_to_path(staged, rendered_pdf)
                if before_publish is not None:
                    before_publish()
                _commit_pdf_path(
                    parent,
                    parent_identity,
                    staged,
                    destination,
                    overwrite=overwrite,
                    expected_identity=expected_identity,
                )
            finally:
                staged.unlink(missing_ok=True)
        return ExportResult(
            plan.format,
            destination,
            (destination,),
            len(generated_pages),
        )

    existing = _path_lstat(destination)
    if existing is not None and not overwrite:
        raise DestinationExistsError(
            f"destination already exists: {destination}; pass overwrite=True to replace it"
        )
    expected_identity = (
        None
        if existing is None
        else _validate_export_directory_path(destination, expected_plan=None)
    )
    filenames: list[str] = []
    rendered_integrity: list[tuple[int, str]] = []
    with tempfile.TemporaryDirectory(
        prefix="rfmapping-figure-export-"
    ) as rendered_directory_name:
        rendered_directory = Path(rendered_directory_name)
        for item in generated_pages:
            image = renderer.render_page(
                item.unit_id,
                item.page,
                data_provider=data_provider,
            )
            try:
                contents = (
                    _png_bytes(image)
                    if plan.format is FigureFormat.PNG
                    else _svg_bytes(image)
                )
            finally:
                image.close()
            filename = _page_filename(item, plan.format.value)
            _write_path_bytes(rendered_directory / filename, contents)
            filenames.append(filename)
            rendered_integrity.append(
                (len(contents), hashlib.sha256(contents).hexdigest())
            )
        manifest = _manifest_document(plan, generated_pages, rendered_integrity)
        _write_path_bytes(
            rendered_directory / EXPORT_MANIFEST_NAME,
            _manifest_bytes(manifest),
        )
        _validate_export_directory_path(rendered_directory, expected_plan=plan)
        _verify_path_parent(parent, parent_identity)
        staged = parent / f".{destination.name}.tmp-{uuid.uuid4().hex}"
        staged.mkdir(mode=0o700)
        try:
            for filename in (*filenames, EXPORT_MANIFEST_NAME):
                with (rendered_directory / filename).open("rb") as source:
                    _copy_binary_stream_to_path(staged / filename, source)
            _validate_export_directory_path(staged, expected_plan=plan)
            os.chmod(staged, DEFAULT_DIRECTORY_MODE)
            if before_publish is not None:
                before_publish()
            _commit_directory_path(
                parent,
                parent_identity,
                staged,
                destination,
                overwrite=overwrite,
                expected_identity=expected_identity,
                plan=plan,
            )
        finally:
            if staged.exists():
                shutil.rmtree(staged)
    files = tuple(destination / filename for filename in filenames)
    return ExportResult(plan.format, destination, files, len(generated_pages))


def export_figures(
    plan: ExportPlan,
    *,
    data_provider: PlotDataProvider | None = None,
    renderer: PillowFigureRenderer | None = None,
    overwrite: bool = False,
    before_publish: Callable[[], None] | None = None,
) -> ExportResult:
    """Render and atomically commit every concrete page in ``plan``.

    ``overwrite`` defaults to ``False``.  PDF overwrite accepts only a regular,
    non-symlink ``.pdf`` file.  PNG/SVG overwrite is deliberately narrower: the
    existing directory must have this exporter's versioned ``manifest.json``,
    contain a structurally valid recorded spec and no unlisted entries, and pass
    every recorded page checksum.  A new recipe may replace a previous verified
    export, but an export root which also contains raw sessions can never replace
    a same-named source directory.

    Rendering happens entirely in a sibling staging entry.  The parent is held
    open and checked by device/inode before publication, while publication uses
    relative operations on that same directory descriptor.
    """

    if not isinstance(plan, ExportPlan):
        raise FigureExportValidationError("plan must be an ExportPlan")
    if not isinstance(overwrite, bool):
        raise FigureExportValidationError("overwrite must be a boolean")
    if before_publish is not None and not callable(before_publish):
        raise FigureExportValidationError(
            "before_publish must be callable or None"
        )
    active_renderer = renderer or PillowFigureRenderer()
    if _USE_PATH_PUBLICATION:
        return _export_figures_path_backend(
            plan,
            data_provider=data_provider,
            renderer=active_renderer,
            overwrite=overwrite,
            before_publish=before_publish,
        )
    destination = plan.destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    generated_pages = tuple(iter_generated_pages(plan))
    with _open_parent_directory(destination.parent) as parent:
        if plan.format is FigureFormat.PDF:
            expected_identity = _inspect_pdf_destination(
                parent,
                destination,
                overwrite=overwrite,
            )
            staged_name, staged_fd = _make_staging_file(
                parent,
                destination.name,
                suffix=".pdf",
            )
            page_count = len(generated_pages)
            try:
                with os.fdopen(os.dup(staged_fd), "wb") as stream:
                    _write_pdf_document(
                        stream,
                        generated_pages,
                        plan=plan,
                        renderer=active_renderer,
                        data_provider=data_provider,
                        title=destination.stem,
                    )
                os.fsync(staged_fd)
                os.fchmod(staged_fd, DEFAULT_FILE_MODE)
                os.fsync(staged_fd)
                if before_publish is not None:
                    before_publish()
                _commit_file(
                    parent,
                    staged_name,
                    destination,
                    overwrite=overwrite,
                    expected_identity=expected_identity,
                )
            finally:
                os.close(staged_fd)
                try:
                    os.unlink(staged_name, dir_fd=parent.fd)
                except FileNotFoundError:
                    pass
            return ExportResult(plan.format, destination, (destination,), page_count)

        _recover_directory_publish_with_parent(parent, destination)
        existing_stat = _entry_lstat(parent, destination.name)
        if existing_stat is not None and not overwrite:
            raise DestinationExistsError(
                f"destination already exists: {destination}; pass overwrite=True to replace it"
            )
        expected_identity = (
            None
            if existing_stat is None
            else _validate_export_directory(
                parent,
                destination.name,
                expected_plan=None,
            )
        )

        staged_name, staged_fd = _make_staging_directory(parent, destination.name)
        staged = parent.path / staged_name
        filenames: list[str] = []
        rendered_integrity: list[tuple[int, str]] = []
        try:
            for item in generated_pages:
                image = active_renderer.render_page(
                    item.unit_id,
                    item.page,
                    data_provider=data_provider,
                )
                try:
                    contents = (
                        _png_bytes(image)
                        if plan.format is FigureFormat.PNG
                        else _svg_bytes(image)
                    )
                finally:
                    image.close()
                filename = _page_filename(item, plan.format.value)
                _atomic_write_bytes_at(staged_fd, filename, contents)
                filenames.append(filename)
                rendered_integrity.append(
                    (len(contents), hashlib.sha256(contents).hexdigest())
                )
                del contents
            manifest = _manifest_document(plan, generated_pages, rendered_integrity)
            _atomic_write_bytes_at(
                staged_fd,
                EXPORT_MANIFEST_NAME,
                _manifest_bytes(manifest),
            )
            _fsync_directory_fd(staged_fd)
            _validate_export_directory(parent, staged_name, expected_plan=plan)
            _prepare_export_directory_permissions(
                staged_fd,
                (*filenames, EXPORT_MANIFEST_NAME),
            )
            if before_publish is not None:
                before_publish()
            _commit_directory(
                parent,
                staged,
                destination,
                overwrite=overwrite,
                expected_identity=expected_identity,
                plan=plan,
            )
        finally:
            os.close(staged_fd)
            if _entry_lstat(parent, staged_name) is not None:
                _remove_directory_at(parent, staged_name)
        files = tuple(destination / filename for filename in filenames)
        return ExportResult(plan.format, destination, files, len(generated_pages))


__all__ = [
    "DEFAULT_PAGE_SIZE",
    "SVG_RENDERING_CONTRACT",
    "DestinationExistsError",
    "ExportPage",
    "ExportPlan",
    "ExportResult",
    "FigureExportError",
    "FigureExportValidationError",
    "FigureFormat",
    "GeneratedPage",
    "PLOT_KIND_REGISTRY",
    "PillowFigureRenderer",
    "PlotDataProvider",
    "PlotKind",
    "PlotKindDefinition",
    "PlotSpec",
    "automatic_grid",
    "export_figures",
    "iter_generated_pages",
    "render_live_preview",
    "shared_scalar_scale",
    "shared_symmetric_scale",
]
