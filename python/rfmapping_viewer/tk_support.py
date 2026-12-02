"""Tk availability and native window integration."""

from __future__ import annotations

import ctypes
import sys

from rfmapping_viewer.constants import MACOS_FULLSCREEN_MAX_SIZE


try:
    from tkinter import filedialog, messagebox, ttk
    import tkinter as tk
    TK_AVAILABLE = True
except ModuleNotFoundError:
    filedialog = messagebox = ttk = None
    TK_AVAILABLE = False

    class _MissingTk:
        Tk = object
        Toplevel = object
        Frame = object
        Misc = object
        TclError = ValueError

    tk = _MissingTk()


class _NSSize(ctypes.Structure):
    _fields_ = (("width", ctypes.c_double), ("height", ctypes.c_double))


def scrollable_form(canvas: tk.Canvas, style: str, padding=0):
    """Fill the viewport with the form surface and let longer contents scroll."""
    surface = ttk.Frame(canvas, style=style)
    surface.columnconfigure(0, weight=1)
    form = ttk.Frame(surface, style=style, padding=padding)
    form.grid(row=0, column=0, sticky="nsew")
    item = canvas.create_window(0, 0, anchor="nw", window=surface)

    def size_viewport(event):
        surface.rowconfigure(0, minsize=event.height)
        canvas.itemconfigure(item, width=event.width)

    canvas.bind("<Configure>", size_viewport)
    surface.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox(item)))
    return form


def scroll_canvas_precise(canvas: tk.Canvas, delta: int) -> None:
    """Move a Canvas vertically by Tk 9's scaled trackpad pixel delta."""

    _delta_x, delta_y = canvas.tk.splitlist(canvas.tk.call("tk::PreciseScrollDeltas", delta))
    pixels = canvas.tk.getdouble(canvas.tk.call("tk::ScaleNum", -canvas.tk.getdouble(delta_y)))
    if not pixels or canvas.yview() == (0.0, 1.0):
        return
    _left, top, _right, bottom = canvas.tk.splitlist(canvas.cget("scrollregion"))
    height = canvas.tk.getdouble(bottom) - canvas.tk.getdouble(top)
    # Canvas supports moveto fractions, but has no pixel scroll unit.
    canvas.yview_moveto(canvas.yview()[0] + pixels / height)


def macos_window_pointer(window: tk.Misc) -> int:
    """Return Tk's borrowed NSWindow pointer, or zero for an unrealized or non-Aqua window."""
    if sys.platform != "darwin" or window.tk.call("tk", "windowingsystem") != "aqua":
        return 0
    import _tkinter

    # In a frozen app Tk's bridge is visible through _tkinter's dependencies.
    library = ctypes.CDLL(_tkinter.__file__)
    get_window = library.Tk_MacOSXGetNSWindowForDrawable
    get_window.argtypes = (ctypes.c_void_p,)
    get_window.restype = ctypes.c_void_p
    return get_window(window.winfo_id()) or 0


def macos_window(window: tk.Misc):
    """Borrow the realized AppKit window while Tk continues to own its lifecycle."""
    import objc

    pointer = macos_window_pointer(window)
    if not pointer:
        raise RuntimeError("Tk did not create a native macOS window.")
    return objc.objc_object(c_void_p=pointer)


def set_macos_content_titlebar(window: tk.Misc, enabled: bool) -> bool:
    """Extend Tk 9 window content through the native titlebar, then restore it."""

    if sys.platform != "darwin" or window.tk.call("tk", "windowingsystem") != "aqua":
        return False
    if int(str(window.tk.call("package", "present", "Tk")).split(".")[0]) < 9:
        return False
    saved = getattr(window, "_rfm_welcome_chrome", None)
    if enabled and saved is not None:
        return True
    if not enabled and saved is None:
        return False

    try:
        # The Tk attribute query realizes the native window without pumping
        # Python callbacks through update(), which could open a document here.
        stylemask = window.tk.call("wm", "attributes", window._w, "-stylemask")
        native_window = macos_window_pointer(window)
        if not native_window:
            raise RuntimeError("Tk did not create a native welcome window")
        objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        objc.sel_registerName.argtypes = (ctypes.c_char_p,)
        objc.sel_registerName.restype = ctypes.c_void_p
        address = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
        if not address:
            raise RuntimeError("Objective-C window messaging is unavailable")
        selector = objc.sel_registerName
        get_integer = ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p)(address)
        get_boolean = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(address)
        set_integer = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long)(address)
        set_boolean = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool)(address)
        get_button = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong)(address)

        if enabled:
            saved = {
                "stylemask": stylemask,
                "title_visibility": get_integer(native_window, selector(b"titleVisibility")),
                "movable": get_boolean(native_window, selector(b"isMovableByWindowBackground")),
                "buttons": tuple(
                    get_boolean(get_button(native_window, selector(b"standardWindowButton:"), index), selector(b"isHidden"))
                    for index in range(3)
                ),
                "background": window.cget("background"),
            }
        # Keep Tk's native window controls while extending the welcome content
        # into the titlebar; Tk must own the style change to update its geometry.
        mask = (*window.tk.splitlist(saved["stylemask"]), "fullsizecontentview") if enabled else saved["stylemask"]
        window.tk.call("wm", "attributes", window._w, "-stylemask", mask)
        set_integer(native_window, selector(b"setTitleVisibility:"), 1 if enabled else saved["title_visibility"])
        set_boolean(native_window, selector(b"setMovableByWindowBackground:"), enabled or saved["movable"])
        for index in range(3):
            button = get_button(native_window, selector(b"standardWindowButton:"), index)
            set_boolean(button, selector(b"setHidden:"), False if enabled else saved["buttons"][index])
        window.configure(background="white" if enabled else saved["background"])
        if enabled:
            window._rfm_welcome_chrome = saved
        else:
            del window._rfm_welcome_chrome
    except (AttributeError, OSError, TypeError, tk.TclError) as error:
        raise RuntimeError("Could not configure the native welcome window") from error
    return True


set_macos_welcome_chrome = set_macos_content_titlebar


def allow_macos_fullscreen_resize(window: tk.Misc) -> bool:
    """Remove Tk's initial-display size cap from native full screen."""

    if sys.platform != "darwin":
        return False
    try:
        window.update_idletasks()
        native_window = macos_window_pointer(window)
        if not native_window:
            return False

        objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        objc.sel_registerName.argtypes = (ctypes.c_char_p,)
        objc.sel_registerName.restype = ctypes.c_void_p
        message_address = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
        if not message_address:
            return False
        send_size = ctypes.CFUNCTYPE(
            None,
            ctypes.c_void_p,
            ctypes.c_void_p,
            _NSSize,
        )(message_address)
        selector = objc.sel_registerName(b"setMaxFullScreenContentSize:")
        maximum = MACOS_FULLSCREEN_MAX_SIZE
        send_size(native_window, selector, _NSSize(maximum, maximum))
    except (AttributeError, OSError, TypeError, tk.TclError):
        return False
    return True


def draw_unit_tooltip(canvas: tk.Canvas, event: tk.Event, unit) -> None:
    pointer_x, pointer_y = canvas.canvasx(event.x), canvas.canvasy(event.y)
    text = canvas.create_text(
        pointer_x + 12, pointer_y + 12, anchor="nw", tags=("hover",),
        text=f"Unit ID: {unit.unit_id}\nx: {unit.x_um:g} µm\ny: {unit.y_um:g} µm",
        fill="#1d1d1f", font=("TkDefaultFont", 11),
    )
    left, top, right, bottom = canvas.bbox(text)
    dx = min(0, canvas.canvasx(canvas.winfo_width()) - right - 8)
    dy = min(0, canvas.canvasy(canvas.winfo_height()) - bottom - 8)
    canvas.move(text, dx, dy)
    left, top, right, bottom = canvas.bbox(text)
    background = canvas.create_rectangle(
        left - 5, top - 4, right + 5, bottom + 4,
        fill="white", outline="#98a2b3", tags=("hover",),
    )
    canvas.tag_lower(background, text)
