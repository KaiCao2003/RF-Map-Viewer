"""Exercise native window chrome on the macOS release runtime."""

import ctypes
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from gui_test_support import tk_test_root
from rfmapping_viewer.tk_support import macos_window_pointer, set_macos_welcome_chrome, tk
from rfmapping_viewer.welcome import WelcomeFrame, welcome_size


@unittest.skipUnless(sys.platform == "darwin", "requires native macOS Tk")
class MacOSWelcomeChromeTests(unittest.TestCase):
    def test_welcome_chrome_before_mapping_and_document_restoration(self):
        root = tk_test_root()
        if root.tk.call("tk", "windowingsystem") != "aqua":
            self.skipTest("requires Aqua")
        if int(str(root.tk.call("package", "present", "Tk")).split(".")[0]) < 9:
            self.skipTest("requires Tk 9")
        window = tk.Toplevel(root)
        window.withdraw()
        self.addCleanup(window.destroy)
        width, height = welcome_size(window)
        window.geometry(f"{width}x{height}")
        window.minsize(width, height)
        window.resizable(False, False)
        opener, recent_opener = Mock(), Mock()
        frame = WelcomeFrame(window, open_document=opener, open_recent=recent_opener)
        frame.pack(fill="both", expand=True)
        window.title("Welcome to RF Map Viewer")

        # Match startup: the helper must work before deiconify or update.
        self.assertTrue(set_macos_welcome_chrome(window, True))
        saved = window._rfm_welcome_chrome
        native = macos_window_pointer(window)
        self.assertTrue(native)
        objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        objc.sel_registerName.argtypes = (ctypes.c_char_p,)
        objc.sel_registerName.restype = ctypes.c_void_p
        selector = objc.sel_registerName
        address = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
        get_integer = ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p)(address)
        get_boolean = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(address)
        get_button = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong)(address)

        def buttons_hidden():
            buttons = [get_button(native, selector(b"standardWindowButton:"), index) for index in range(3)]
            return tuple(not button or get_boolean(button, selector(b"isHidden")) for button in buttons)

        window.deiconify()
        window.update()
        welcome_mask = window.tk.splitlist(window.attributes("-stylemask"))
        self.assertEqual(set(welcome_mask), set(window.tk.splitlist(saved["stylemask"])) | {"fullsizecontentview"})
        self.assertIn("closable", welcome_mask)
        self.assertIn("miniaturizable", welcome_mask)
        self.assertEqual(get_integer(native, selector(b"titleVisibility")), 1)
        self.assertEqual(buttons_hidden(), (False, False, False))
        self.assertTrue(frame._empty.winfo_ismapped())
        self.assertEqual(window.tk.call(str(frame._history_image), "cget", "-source"), "RFMapViewer.symbol.clock")
        self.assertTrue(window.tk.getboolean(window.tk.call(str(frame._history_image), "cget", "-template")))
        self.assertEqual(frame._history_image.height(), 25)
        self.assertFalse(frame.recent_list.winfo_ismapped())
        self.assertLess(frame.open_button.winfo_rootx() + frame.open_button.winfo_width(),
                        frame._empty.winfo_rootx())
        frame.open_button.invoke()
        opener.assert_called_once_with()

        path = Path("/recordings/m23/261019/261019_1/data/rfmapping/ProbeB/regular_261019_1.rfmap")
        frame.refresh_recent_documents((path,))
        window.update()
        self.assertFalse(frame._empty.winfo_ismapped())
        self.assertTrue(frame.recent_list.winfo_ismapped())
        drawn = [frame.recent_list.itemcget(item, "text") for item in frame.recent_list.find_all()
                 if frame.recent_list.type(item) == "text"]
        self.assertIn(path.name, drawn)
        self.assertIn("m23  ·  261019_1  ·  ProbeB", drawn)
        frame.recent_list.open_selected()
        recent_opener.assert_called_once_with(path)
        # A machine may have registered .rfmap already. Exercise a missing
        # Launch Services type explicitly and verify the native SF document symbol.
        unknown = path.with_suffix(".unregisteredtype")
        with patch.object(tk, "Image", side_effect=tk.TclError("Unrecognized file type.")) as image:
            frame.refresh_recent_documents((unknown,))
            frame.refresh_recent_documents((unknown,))
            image.assert_called_once()
        self.assertEqual(frame.recent_list.selected_path, unknown)
        document = str(frame.recent_list._document_icon)
        self.assertEqual(window.tk.call(document, "cget", "-source"), "RFMapViewer.symbol.doc")
        drawn_icons = [frame.recent_list.itemcget(i, "image") for i in frame.recent_list.find_all()
                       if frame.recent_list.type(i) == "image"]
        self.assertEqual(drawn_icons, [document])
        frame.refresh_recent_documents(())
        window.update()
        self.assertTrue(frame._empty.winfo_ismapped())
        self.assertFalse(frame.recent_list.winfo_ismapped())
        self.assertTrue(set_macos_welcome_chrome(window, False))
        self.assertEqual(window.attributes("-stylemask"), saved["stylemask"])
        self.assertEqual(get_integer(native, selector(b"titleVisibility")), saved["title_visibility"])
        self.assertEqual(buttons_hidden(), saved["buttons"])
        window.resizable(True, True)
        window.update()
        mask = window.tk.splitlist(window.attributes("-stylemask"))
        self.assertIn("resizable", mask)
        self.assertNotIn("fullsizecontentview", mask)
