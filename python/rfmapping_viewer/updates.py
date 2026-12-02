"""Desktop update controls shared by the welcome screen and document windows."""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Callable, Literal

from rfmapping_viewer.settings import load_viewer_settings, save_viewer_settings
from rfmapping_viewer.tk_support import messagebox, tk, ttk


def packaged_updater() -> tuple[Path, Path] | None:
    if not getattr(sys, "frozen", False):
        return None
    executable = Path(sys.executable)
    if sys.platform == "darwin":
        return executable.with_name("RFMapUpdater"), executable.parents[2]
    if sys.platform == "win32":
        return executable.with_name("RFMapUpdater.exe"), executable.parents[1]
    return None


class DesktopUpdates:
    def __init__(self, root: tk.Tk, restart: Callable[[], None], closed: Callable[[], None]):
        self.root = root
        self.restart = restart
        self.closed = closed
        self.package = packaged_updater()
        self.enabled = tk.BooleanVar(root, value=root._rfm_settings.auto_update)
        self.check_label = tk.StringVar(root, value="Check for Updates…")
        self.worker: subprocess.Popen | None = None
        self.dialog: tk.Toplevel | None = None
        self.pending = ""
        self.install_choice: Literal["automatic", "on_quit"] | None = None
        self.manual_requested = False
        if self.package and self.enabled.get():
            root.after_idle(self.check)

    def toggle(self) -> None:
        settings = self.root._rfm_settings
        updated = replace(settings, auto_update=self.enabled.get())
        try:
            save_viewer_settings(updated, self.root._rfm_settings_path)
        except OSError as exc:
            self.enabled.set(settings.auto_update)
            messagebox.showerror("Auto Update", str(exc), parent=self.root)
            return
        self.root._rfm_settings = updated
        if self.enabled.get():
            self.check()
        else:
            self.install_choice = None
            self.pending = ""
            self._dismiss()

    def add_menu_items(self, menu: tk.Menu, *, refresh_on_post: bool = True) -> None:
        if self.package:
            menu.add_separator()
            menu.add_checkbutton(label="Auto Update", variable=self.enabled, command=self.toggle)
            menu.add_command(label=self.check_label.get(), command=lambda: self.check(manual=True))
            if refresh_on_post:
                index = menu.index("end")
                menu.configure(postcommand=lambda: menu.entryconfigure(index, label=self.check_label.get()))

    def _start(self, action: str, *args: str, capture: bool = False) -> subprocess.Popen:
        helper, app = self.package
        return subprocess.Popen(
            [helper, action, app, *args], stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
            stderr=subprocess.STDOUT if capture else subprocess.DEVNULL,
            encoding="utf-8", errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )

    def check(self, *, manual: bool = False) -> None:
        if not self.package or (not manual and not self.enabled.get()):
            return
        if self.dialog is not None:
            self.dialog.lift()
            return
        if self.worker is not None:
            self.manual_requested |= manual
            return
        try:
            self.worker = self._start("manual" if manual else "check", capture=True)
        except OSError as exc:
            if manual:
                messagebox.showerror("Check for Updates", str(exc), parent=self.root)
            return
        self.check_label.set("Checking for Updates…")
        self.root.after(120, lambda: self._poll(manual))

    def _poll(self, manual: bool) -> None:
        process = self.worker
        if process.poll() is None:
            self.root.after(120, lambda: self._poll(manual))
            return
        output = process.communicate()[0].strip()
        self.worker = None
        self.check_label.set("Check for Updates…")
        requested, self.manual_requested = self.manual_requested, False
        if requested and not manual and process.returncode != 2 and not (process.returncode == 0 and output):
            self.check(manual=True)
            return
        manual |= requested
        if not manual and not self.enabled.get():
            return
        if process.returncode:
            if manual or process.returncode == 2:
                messagebox.showerror("Software Update", output, parent=self.root)
        elif output:
            self._offer(output, automatic=not manual)
        elif manual:
            messagebox.showinfo("Software Update", "RF Map Viewer is up to date.", parent=self.root)

    def _dismiss(self) -> None:
        if self.dialog is not None:
            self.dialog.destroy()
            self.dialog = None
            self.root.after_idle(self.closed)

    def _offer(self, version: str, *, automatic: bool) -> None:
        if self.pending != version:
            self.install_choice = None
        if automatic and self.install_choice is None:
            self.install_choice = "automatic"
        self.pending = version
        dialog = self.dialog = tk.Toplevel(self.root)
        dialog.title("Software Update")
        dialog.resizable(False, False)
        box = ttk.Frame(dialog, padding=16)
        box.pack()
        ttk.Label(box, text=f"RF Map Viewer {version} is ready to install.").pack(anchor="w")
        if self.install_choice:
            ttk.Label(box, text="The update will install when you quit.").pack(anchor="w")
        buttons = ttk.Frame(box)
        buttons.pack(anchor="e", pady=(12, 0))

        def skip() -> None:
            try:
                process = self._start("skip", version, capture=True)
            except OSError as exc:
                messagebox.showerror("Skip This Version", str(exc), parent=dialog)
                return
            self.pending = ""
            self.install_choice = None
            self._dismiss()
            self._finish_skip(process)

        def later() -> None:
            self.install_choice = "on_quit"
            self._dismiss()

        ttk.Button(buttons, text="Skip This Version", command=skip).pack(side="left")
        ttk.Button(buttons, text="Update on Quit", command=later).pack(side="left", padx=5)
        ttk.Button(buttons, text="Update Now", command=self.restart).pack(side="left")
        dialog.protocol("WM_DELETE_WINDOW", self._dismiss)

    def _finish_skip(self, process: subprocess.Popen) -> None:
        if process.poll() is None:
            self.root.after(120, lambda: self._finish_skip(process))
            return
        output = process.communicate()[0]
        if process.returncode:
            messagebox.showerror("Skip This Version", output.strip(), parent=self.root)

    def install_on_exit(self, restart: bool) -> None:
        if not self.pending:
            return
        if not restart and self.install_choice != "on_quit":
            # Another Windows viewer can turn automatic updates off before this one exits.
            if self.install_choice != "automatic" or not load_viewer_settings(self.root._rfm_settings_path).auto_update:
                return
        self._start("install", self.pending, str(os.getpid()), "restart" if restart else "quit")
