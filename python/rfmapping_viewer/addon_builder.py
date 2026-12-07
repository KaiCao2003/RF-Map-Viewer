"""Build a publisher's schema 3 catalog and verified add-on archives."""

import argparse
import hashlib
import json
import shutil
from pathlib import Path, PurePosixPath, PureWindowsPath
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from rfmapping_viewer.addons import Addon, MAX_DOWNLOAD_BYTES, MAX_UNPACKED_BYTES, package_asset


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _package(source, key, spec, staging):
    metadata = {name: value for name, value in spec.items() if name != "files"}
    fields = {"name", "description", "version", "api_version", "contributes"}
    missing = fields - metadata.keys()
    if missing:
        raise ValueError(f"{key}: missing {', '.join(sorted(missing))}.")
    unknown = metadata.keys() - fields - {"symbol", "tint", "shortcut", "install_message"}
    if unknown:
        raise ValueError(f"{key}: unknown fields {', '.join(sorted(unknown))}.")
    asset = package_asset(key, metadata["version"])

    files = spec.get("files")
    if not isinstance(files, list) or not all(isinstance(name, str) for name in files):
        raise ValueError(f"{key}: files must list the package's files.")
    if "__init__.py" not in files or len(set(files)) != len(files):
        raise ValueError(f"{key}: list each file once, including __init__.py at the root.")

    root = source / key
    if root.is_symlink():
        raise ValueError(f"{key}: the package directory must be inside the source.")
    archive_path = staging / asset
    size = 0
    with ZipFile(archive_path, "w") as archive:
        for name in sorted(files):
            relative = PurePosixPath(name)
            file = root / name
            if (relative.as_posix() != name or ".." in relative.parts or relative.is_absolute()
                    or "\\" in name or PureWindowsPath(name).drive or file.resolve() != file):
                raise ValueError(f"{key}: invalid package path {name!r}.")
            size += file.stat().st_size
            if size > MAX_UNPACKED_BYTES:
                raise ValueError(f"{key}: unpacked files exceed 256 MiB.")
            # Fixed timestamps keep the digest stable across builds of the same inputs.
            member = ZipInfo(name)
            member.compress_type = ZIP_DEFLATED
            with file.open("rb") as src, archive.open(member, "w") as dest:
                shutil.copyfileobj(src, dest)
    if archive_path.stat().st_size > MAX_DOWNLOAD_BYTES:
        raise ValueError(f"{key}: archive exceeds 64 MiB.")
    entry = dict(metadata, id=key, asset=asset, sha256=_digest(archive_path))
    item = Addon.parse(entry)
    if item.api_version < 1 or not item.compatible:
        raise ValueError(f"{key}: unsupported API version or contributions.")
    return entry


def build_source(manifest: Path, output: Path) -> Path:
    specs = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(specs, dict) or not all(isinstance(spec, dict) for spec in specs.values()):
        raise ValueError("The source manifest must map each add-on ID to its metadata and files.")
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as scratch:
        staging = Path(scratch)
        entries = [_package(manifest.resolve().parent, key, spec, staging) for key, spec in specs.items()]
        for entry in entries:
            archive = output / entry["asset"]
            try:
                archive.hardlink_to(staging / entry["asset"])
            except FileExistsError:
                if _digest(archive) != entry["sha256"]:
                    raise ValueError(f"Increase the version before replacing {archive.name}.") from None
        index = staging / "addon_list.json"
        index.write_text(json.dumps({"schema": 3, "addons": entries}, indent=2) + "\n", encoding="utf-8")
        return index.replace(output / index.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        print(build_source(args.manifest, args.output))
    except (ValueError, OSError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
