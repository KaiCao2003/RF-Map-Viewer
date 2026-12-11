"""Build release catalogs and packages for independently installed add-ons."""

import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


def build_package(source: Path, key: str, info: dict, output: Path) -> dict:
    package = source / key
    if not (package / "__init__.py").is_file():
        raise ValueError(f"Missing entrypoint for {key}")
    asset = f"{key}-{info['version']}.zip"
    path = output / asset
    with ZipFile(path, "w") as archive:
        members = [(file.relative_to(root).as_posix(), file)
                   for root in (package, source / "_shared")
                   for file in sorted(root.rglob("*")) if file.suffix in {".py", ".json"} and file.is_file()]
        # Bundle the viewer's keyboard bindings with independently updated packages.
        keyboard = Path(__file__).resolve().parents[1] / "python/rfmapping_viewer/keyboard.py"
        members.append((keyboard.name, keyboard))
        for name, file in members:
            if name in archive.namelist():
                raise ValueError(f"Duplicate file in {key}: {name}")
            member = ZipInfo(name)
            member.compress_type = ZIP_DEFLATED
            archive.writestr(member, file.read_bytes())
    metadata = {field: value for field, value in info.items() if field != "legacy_compatible"}
    return dict(id=key, **metadata, asset=asset, sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def compatibility_entries(entries: list[dict], previous: Path, output: Path, index: str, api: int) -> list[dict]:
    old = json.loads((previous / index).read_text())
    by_id = {item["id"]: item for item in old["addons"] if item.get("api_version", 0) <= api}
    result = []
    for entry in entries:
        if entry["api_version"] <= api:
            result.append(entry)
            continue
        fallback = by_id.get(entry["id"])
        if fallback is None:
            continue
        asset = f"{entry['id']}-{fallback['version']}.zip"
        if fallback["asset"] != asset or Path(asset).name != asset:
            raise ValueError(f"Invalid compatibility archive for {entry['id']}")
        if asset == entry["asset"] and fallback["sha256"] != entry["sha256"]:
            raise ValueError(f"Increment the package version before replacing {asset}")
        content = (previous / asset).read_bytes()
        if hashlib.sha256(content).hexdigest() != fallback["sha256"]:
            raise ValueError(f"Compatibility archive digest mismatch for {asset}")
        (output / asset).write_bytes(content)
        result.append(fallback)
    return result


def build_addons(source: Path, output: Path, previous: Path | None = None) -> None:
    output.mkdir(parents=True, exist_ok=True)
    entries = []
    legacy = []
    for key, info in json.loads((source / "catalog.json").read_text()).items():
        entry = build_package(source, key, info, output)
        entries.append(entry)
        if info.get("legacy_compatible", False):
            legacy.append({field: value for field, value in entry.items() if field not in {"api_version", "contributes"}})
    indexes = [("addons-api7.json", 3, entries), ("addons.json", 1, legacy)]
    if previous is None:
        # Source builds can still be installed by their traditional local catalog name.
        indexes.append(("addons-v3.json", 3, entries))
    else:
        for name, schema, api in (("addons-v3.json", 3, 6), ("addons-v2.json", 2, 3)):
            indexes.append((name, schema, compatibility_entries(entries, previous, output, name, api)))
    for name, schema, items in indexes:
        (output / name).write_text(json.dumps({"schema": schema, "addons": items}, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--previous", type=Path, help="Build API 2–6 indexes from prior v2/v3 catalogs and their ZIPs.")
    args = parser.parse_args()
    build_addons(Path(__file__).resolve().parents[1] / "addons", args.output, args.previous)
