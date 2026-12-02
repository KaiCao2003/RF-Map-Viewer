from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from verify_versions import verify_manifest, verify_sources


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = json.loads((ROOT / "release/versions.json").read_text(encoding="utf-8"))


class ComponentVersionTests(unittest.TestCase):
    def test_manifest_and_all_source_declarations_match(self) -> None:
        verify_manifest(MANIFEST)
        verify_sources(ROOT, MANIFEST)

    def test_platform_letter_is_rejected_as_a_fourth_version_component(self) -> None:
        invalid = copy.deepcopy(MANIFEST)
        invalid["components"]["swift"]["release_version"] = "1.9.0.s"
        with self.assertRaisesRegex(ValueError, "must be SemVer"):
            verify_manifest(invalid)

    def test_one_feature_generation_behind_maps_to_previous_minor(self) -> None:
        candidate = copy.deepcopy(MANIFEST)
        major, minor, _patch = map(int, candidate["reference"]["version"].split("."))
        previous_version = f"{major}.{minor - 1}.4"
        swift = candidate["components"]["swift"]
        swift["release_version"] = previous_version
        swift["marketing_version"] = previous_version
        swift["feature_generation_offset"] = -1
        swift["artifact"] = f"RF_Map_Viewer-{previous_version}-swift-macos-arm64.zip"
        swift["checksum"] = f"SHA256SUMS-swift-{previous_version}.txt"
        swift["tag"] = f"swift-v{previous_version}"
        verify_manifest(candidate)

    def test_python_stable_windows_release_assets_are_canonical(self) -> None:
        fields_and_labels = {
            "windows_portable_artifact": "Python stable Windows portable artifact",
            "windows_installer_artifact": "Python stable Windows installer artifact",
            "windows_checksum": "Python stable Windows checksum",
        }
        for field, label in fields_and_labels.items():
            with self.subTest(field=field):
                candidate = copy.deepcopy(MANIFEST)
                candidate["components"]["python_stable"][field] = "wrong-name"
                with self.assertRaisesRegex(ValueError, label):
                    verify_manifest(candidate)

    def test_windows_build_change_requires_distinct_artifact_names(self) -> None:
        candidate = copy.deepcopy(MANIFEST)
        stable = candidate["components"]["python_stable"]
        previous_build = stable["windows_build"]
        stable["windows_build"] = str(int(previous_build) + 1)
        with self.assertRaisesRegex(ValueError, "Windows portable artifact"):
            verify_manifest(candidate)
        for field in (
            "windows_portable_artifact", "windows_installer_artifact", "windows_checksum"
        ):
            stable[field] = stable[field].replace(
                f"build{previous_build}", f"build{stable['windows_build']}"
            )
        verify_manifest(candidate)

    def test_windows_download_links_identify_the_numbered_build(self) -> None:
        stable = MANIFEST["components"]["python_stable"]
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        base = f"releases/download/python-v{stable['windows_release_version']}"
        for field in ("windows_installer_artifact", "windows_portable_artifact"):
            with self.subTest(field=field):
                self.assertIn(f"{base}/{stable[field]})", readme)

    def test_github_outputs_include_python_stable_windows_assets(self) -> None:
        verifier = ROOT / "release/verify_versions.py"
        with tempfile.TemporaryDirectory() as temporary_directory:
            output_path = Path(temporary_directory) / "github-output"
            subprocess.run(
                [sys.executable, str(verifier), "--github-output", str(output_path)],
                check=True,
                capture_output=True,
                text=True,
            )
            outputs = dict(
                line.split("=", 1)
                for line in output_path.read_text(encoding="utf-8").splitlines()
            )
        python_stable = MANIFEST["components"]["python_stable"]
        self.assertEqual(
            outputs["python_stable_build_windows"],
            str(python_stable["windows_release_version"] == python_stable["release_version"]).lower(),
        )
        self.assertEqual(
            outputs["python_stable_windows_portable_artifact"],
            python_stable["windows_portable_artifact"],
        )
        self.assertEqual(
            outputs["python_stable_windows_installer_artifact"],
            python_stable["windows_installer_artifact"],
        )
        self.assertEqual(
            outputs["python_stable_windows_checksum"],
            python_stable["windows_checksum"],
        )

    def test_windows_build_must_fit_version_resource(self) -> None:
        for build in ("-1", "65536", "110000", "invalid"):
            with self.subTest(build=build):
                candidate = copy.deepcopy(MANIFEST)
                candidate["components"]["python_stable"]["windows_build"] = build
                with self.assertRaisesRegex(ValueError, "16-bit VERSIONINFO"):
                    verify_manifest(candidate)

    def test_only_exact_component_tags_are_accepted(self) -> None:
        verifier = ROOT / "release/verify_versions.py"
        for tag in (
            MANIFEST["components"]["python_stable"]["tag"],
            MANIFEST["components"]["swift"]["tag"],
            MANIFEST["components"]["web"]["tag"],
        ):
            subprocess.run(
                [sys.executable, str(verifier), "--tag", tag],
                check=True,
                capture_output=True,
                text=True,
            )
        for tag in ("python-v1.10.0.2", "python-v1.10.0-alpha.3"):
            with self.subTest(tag=tag):
                rejected = subprocess.run(
                    [sys.executable, str(verifier), "--tag", tag],
                    check=False,
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(rejected.returncode, 0)
                self.assertIn("is not canonical", rejected.stderr)


if __name__ == "__main__":
    unittest.main()
