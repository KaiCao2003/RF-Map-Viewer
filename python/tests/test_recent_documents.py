import ctypes
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rfmapping_viewer import recent_documents


class RecentDocumentsTests(unittest.TestCase):
    def test_linux_does_not_load_appkit_or_persist_a_history(self) -> None:
        with (
            mock.patch.object(recent_documents.sys, "platform", "linux"),
            mock.patch.object(recent_documents, "_mac_recent_documents") as native,
        ):
            self.assertEqual(recent_documents.list_recent_documents(), [])
            recent_documents.record_recent_document("/tmp/example.rfmap")
            recent_documents.clear_recent_documents()
        native.assert_not_called()

    def test_windows_history_persists_distinct_files_in_open_order(self) -> None:
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.dict(os.environ, APPDATA=directory),
            mock.patch.object(recent_documents.sys, "platform", "win32"),
        ):
            folder = Path(directory)
            first = folder / "记录 #1.rfmap"
            other = folder / "another probe" / first.name
            first.touch()
            self.assertEqual(recent_documents.list_recent_documents(), [])
            recent_documents.record_recent_document(first)
            recent_documents.record_recent_document(other)
            self.assertEqual(recent_documents.list_recent_documents(), [other, first])
            reopened = first.with_suffix(".RFMAP")
            recent_documents.record_recent_document(reopened)
            self.assertEqual(recent_documents.list_recent_documents(), [reopened, other])
            recent_documents.clear_recent_documents()
            self.assertEqual(recent_documents.list_recent_documents(), [])
            self.assertTrue(first.is_file())

    def test_windows_history_keeps_the_last_twenty_and_tolerates_an_unwritable_profile(self) -> None:
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.dict(os.environ, APPDATA=directory),
            mock.patch.object(recent_documents.sys, "platform", "win32"),
        ):
            paths = [Path(directory) / f"unit-{i}.rfmap" for i in range(22)]
            for path in paths:
                recent_documents.record_recent_document(path)
            self.assertEqual(recent_documents.list_recent_documents(), paths[-1:-21:-1])

            blocked = Path(directory) / "unwritable"
            blocked.touch()
            with mock.patch.dict(os.environ, APPDATA=str(blocked)), self.assertLogs(level="WARNING"):
                recent_documents.record_recent_document(paths[0])
                self.assertEqual(recent_documents.list_recent_documents(), [])

    def test_mac_imports_native_history_once_and_keeps_new_opens_and_clears(self) -> None:
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.object(recent_documents.sys, "platform", "darwin"),
            mock.patch.object(recent_documents, "_mac_recent_documents") as native,
            mock.patch.object(recent_documents, "viewer_settings_path", return_value=Path(directory) / "settings.json"),
        ):
            paths = [Path(directory) / name for name in ("newest.rfmap", "older.json")]
            native.return_value.list.return_value = paths
            self.assertEqual(recent_documents.list_recent_documents(), paths)
            path = Path(directory) / "nested" / ".." / "记录.rfmap"
            recent_documents.record_recent_document(path)
            native.return_value.record.assert_called_once_with(
                Path(directory).resolve() / "记录.rfmap"
            )
            native.return_value.list.return_value = []
            self.assertEqual(recent_documents.list_recent_documents(), [Path(directory) / "记录.rfmap", *paths])
            recent_documents.clear_recent_documents()
            native.return_value.clear.assert_called_once_with()
            native.return_value.list.return_value = paths
            self.assertEqual(recent_documents.list_recent_documents(), [])
            native.return_value.list.assert_called_once_with()

    def test_mac_opens_are_recorded_when_appkit_has_no_history(self) -> None:
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.object(recent_documents.sys, "platform", "darwin"),
            mock.patch.object(recent_documents, "viewer_settings_path", return_value=Path(directory) / "settings.json"),
            mock.patch.object(recent_documents, "_mac_recent_documents") as native,
        ):
            native.return_value.list.return_value = []
            path = Path(directory) / "map.rfmap"
            recent_documents.record_recent_document(path)
            self.assertEqual(recent_documents.list_recent_documents(), [path])
            recent_documents.clear_recent_documents()
            self.assertEqual(recent_documents.list_recent_documents(), [])

    def test_native_list_preserves_order_and_unicode_and_skips_non_file_urls(self) -> None:
        native = object.__new__(recent_documents._MacRecentDocuments)
        native._objc = mock.Mock()
        paths = ["/data/记录 #1.rfmap", "/data/older.json"]

        def send(receiver, selector, result_type=ctypes.c_void_p,
                 argument_types=(), *arguments):
            if selector == b"recentDocumentURLs":
                return "urls"
            if selector == b"count":
                return 3
            if selector == b"objectAtIndex:":
                return arguments[0]
            if selector == b"isFileURL":
                return receiver != 1
            if selector == b"fileSystemRepresentation":
                return paths[receiver // 2].encode("utf-8")
            return "object"

        native._send = mock.Mock(side_effect=send)
        self.assertEqual(native.list(), [Path(path) for path in paths])
        self.assertEqual(native._send.call_args, mock.call("object", b"drain", None))

    def test_native_record_converts_file_path_without_url_escaping(self) -> None:
        native = object.__new__(recent_documents._MacRecentDocuments)
        native._objc = mock.Mock()
        native._objc.objc_getClass.side_effect = lambda name: name
        native._send = mock.Mock(return_value="object")
        path = Path("/data/记录 #1.rfmap")
        native.record(path)
        native._send.assert_any_call(
            b"NSString", b"stringWithUTF8String:", ctypes.c_void_p,
            (ctypes.c_char_p,), str(path).encode("utf-8"),
        )
        native._send.assert_any_call(
            b"NSURL", b"fileURLWithPath:", ctypes.c_void_p,
            (ctypes.c_void_p,), "object",
        )
        native._send.assert_any_call(
            "object", b"noteNewRecentDocumentURL:", None,
            (ctypes.c_void_p,), "object",
        )

    def test_native_clear_uses_document_controller(self) -> None:
        native = object.__new__(recent_documents._MacRecentDocuments)
        native._objc = mock.Mock()
        native._send = mock.Mock(return_value="object")
        native.clear()
        native._send.assert_any_call(
            "object", b"clearRecentDocuments:", None, (ctypes.c_void_p,), None,
        )


if __name__ == "__main__":
    unittest.main()
