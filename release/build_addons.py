"""Build release assets for the viewer's independently installed utilities."""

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
        for file in sorted(package.rglob("*")):
            if file.is_file() and file.suffix in {".py", ".json"} and "__pycache__" not in file.parts:
                member = ZipInfo(file.relative_to(package).as_posix())
                member.compress_type = ZIP_DEFLATED
                archive.writestr(member, file.read_bytes())
    return dict(id=key, **info, asset=asset, sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def build_addons(source: Path, output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    entries = []
    for key, info in json.loads((source / "catalog.json").read_text()).items():
        entries.append(build_package(source, key, info, output))
    (output / "addons.json").write_text(json.dumps({"schema": 1, "addons": entries}, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    build_addons(Path(__file__).resolve().parents[1] / "addons", parser.parse_args().output)
