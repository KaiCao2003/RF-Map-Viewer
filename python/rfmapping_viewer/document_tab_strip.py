"""Draw and hit-test the document tabs in a single window-coordinate space."""

from __future__ import annotations

from rfmapping_viewer.macos_style import configure_workspace_styles
from rfmapping_viewer.tk_support import TK_AVAILABLE, tk


GROUP_COLORS = {
    "Blue": "#3769b3", "Green": "#29734f", "Purple": "#8055a4",
    "Orange": "#a75826", "Rose": "#a64167", "Gray": "#606873",
}


class DocumentTabStrip(tk.Canvas if TK_AVAILABLE else object):
    HEIGHT = 39

    def __init__(self, master, *, select, close, toggle_group, context, new_tab, overflow, reorder):
        super().__init__(master, height=self.HEIGHT, width=1, highlightthickness=0,
                         borderwidth=0, takefocus=False)
        from tkinter import font

        self.left_inset = 9
        self.titlebar_window = None
        self._window_drag = None
        self._select = select
        self._close = close
        self._toggle_group = toggle_group
        self._context = context
        self._new_tab = new_tab
        self._overflow = overflow
        self._reorder = reorder
        self._font = font.nametofont("TkDefaultFont", root=self).copy()
        self._font.configure(size=-13)
        self._chip_font = self._font.copy()
        self._chip_font.configure(size=-12, weight="bold")
        self._aqua = self.tk.call("tk", "windowingsystem") == "aqua"
        colors = configure_workspace_styles(self)
        self._base, self._surface = colors.tab_strip, colors.field
        self._hover_fill, self._button_fill = colors.hover, colors.button_hover
        self._ink, self._muted, self._line = colors.foreground, colors.secondary, colors.line
        self.configure(background=self._base)
        self.hit_regions = []
        self._tokens = []
        self._active = None
        self._membership = {}
        self._title = None
        self._offset = 0
        self._limit = 0
        self._hover = None
        self._pressed = None
        self._down_x = 0
        self._drag_delta = 0
        self._dragging = False

        self.bind("<Configure>", lambda _event: self._draw(reveal=True))
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", self._leave)
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Button-3>", self._popup)
        if self._aqua:
            self.bind("<Button-2>", self._popup)
            self.bind("<Control-Button-1>", self._popup)
        self.bind("<MouseWheel>", self._wheel)
        self.bind("<Shift-MouseWheel>", self._wheel)
        if self.tk.call("info", "commands", "tk::PreciseScrollDeltas"):
            self.bind("<TouchpadScroll>", self._trackpad)
        if self.tk.call("tk", "windowingsystem") == "x11":
            self.bind("<Button-4>", lambda event: self._scroll(-70))
            self.bind("<Button-5>", lambda event: self._scroll(70))

    def render(self, pages, active, membership, title):
        self._active = active
        self._membership = membership
        self._title = title
        self._tokens = []
        previous_group = None
        for page in pages:
            group = membership.get(page)
            if group is not None and group is not previous_group:
                self._tokens.append(("group", group))
            previous_group = group
            if group is None or not group.collapsed:
                self._tokens.append(("tab", page))
        self._draw(reveal=True)

    def _draw(self, *, reveal=False):
        width = self.winfo_width()
        self.delete("all")
        self.hit_regions = []
        self._viewport_end = max(self.left_inset, width - 77)
        viewport = self._viewport_end - self.left_inset
        chip_widths = {
            group: min(134, 32 + self._chip_font.measure(group.name))
            for kind, group in self._tokens if kind == "group"
        }
        n_tabs = sum(kind == "tab" for kind, _ in self._tokens)
        tab_width = max(90, min(214, (viewport - sum(chip_widths.values())) // max(1, n_tabs)))
        content = sum(chip_widths.values()) + n_tabs * tab_width
        self._limit = max(0, content - viewport)
        self._offset = min(self._limit, self._offset)
        group = self._membership.get(self._active)
        selected_token = ("group", group) if group and group.collapsed else ("tab", self._active)

        positions = []
        left = 0
        for kind, target in self._tokens:
            right = left + (chip_widths[target] if kind == "group" else tab_width)
            positions.append((kind, target, left, right))
            if reveal and (kind, target) == selected_token:
                self._offset = max(0, min(left, max(self._offset, right - viewport)))
            left = right

        visible = []
        for kind, target, left, right in positions:
            x = self.left_inset + left - self._offset
            end = self.left_inset + right - self._offset
            if end <= self.left_inset or x >= self._viewport_end:
                continue
            visible.append((kind, target, x, end))
            self.hit_regions.append((kind, target, max(self.left_inset, x), 3,
                                     min(self._viewport_end, end), self.HEIGHT))
        # Paint the active tab last so its foot curves meet the content surface cleanly.
        active_geometry = None
        for kind, target, x, end in visible:
            if kind == "group":
                self._group_chip(target, x, end)
            elif target is self._active:
                active_geometry = (target, x, end)
            else:
                self._tab(target, x, end, active=False)
        if active_geometry and not self._dragging:
            self._tab(*active_geometry, active=True)

        if self._dragging and self._pressed and self._pressed[0] == "tab":
            for kind, target, x, end in visible:
                if kind == "tab" and target is self._pressed[1]:
                    dx = self._drag_delta
                    self._tab(target, x + dx, end + dx, active=True, ghost=True)
                    break

        # Mask partially visible tabs at the ends without scrolling the fixed controls.
        self.create_rectangle(0, 0, self.left_inset - 1, self.HEIGHT, fill=self._base, outline="")
        self.create_rectangle(self._viewport_end, 0, width, self.HEIGHT, fill=self._base, outline="")
        plus_x = min(self._viewport_end, self.left_inset + content - self._offset) + 3
        self._icon_button("new", plus_x, plus_x + 28)
        self._icon_button("overflow", width - 34, width - 6)
        self.create_line(0, self.HEIGHT - 1, width, self.HEIGHT - 1, fill=self._surface)

    def _group_chip(self, group, x, end):
        color = GROUP_COLORS[group.color]
        left, right = x + 3, end - 3
        self._round_rect(left, 9, right, 30, 6, color)
        label = self._truncate(group.name, self._chip_font, max(0, right - left - 21))
        self.create_text(left + 6, 19, text=label, font=self._chip_font, fill="white", anchor="w")
        cx = right - 7
        chevron = (cx - 2, 16, cx + 1, 19, cx - 2, 22) if group.collapsed else (
            cx - 3, 18, cx, 21, cx + 3, 18)
        self.create_line(*chevron, fill="white", width=1.5, capstyle="round", joinstyle="round")
        if not group.collapsed:
            self.create_line(x + 5, 36, end + 1, 36, fill=color, width=3)

    def _tab(self, page, x, end, *, active, ghost=False):
        hover = self._hover in (("tab", page), ("close", page))
        if active:
            # The convex shoulders turn back out at the bottom, as in a Chrome tab.
            top, bottom = 4, self.HEIGHT
            points = [
                (x - 6, bottom), (x - 1, bottom - 1), (x + 1, bottom - 4), (x + 2, bottom - 7),
                (x + 2, top + 9), (x + 3, top + 5), (x + 6, top + 2), (x + 10, top + 1),
                (end - 10, top + 1), (end - 6, top + 2), (end - 3, top + 5), (end - 2, top + 9),
                (end - 2, bottom - 7), (end - 1, bottom - 4), (end + 1, bottom - 1), (end + 6, bottom),
            ]
            self.create_polygon(points, fill=self._surface, outline="")
        elif hover:
            self._round_rect(x + 2, 6, end - 2, 34, 8, self._hover_fill)
        else:
            self.create_line(end, 11, end, 28, fill=self._line)

        ink = self._ink if active else self._muted
        text_x = x + 12
        if end - x >= 115:
            # Small folded sheet identifies each recording as an open document.
            icon = x + 12
            self.create_line(icon, 12, icon + 7, 12, icon + 11, 16, icon + 11, 26,
                             icon, 26, icon, 12, fill=ink, width=1, joinstyle="round")
            self.create_line(icon + 7, 12, icon + 7, 16, icon + 11, 16, fill=ink)
            text_x += 19
        show_close = active or hover or end - x >= 145
        close_x = end - 16
        text_end = close_x - 10 if show_close else end - 6
        label = self._truncate(self._title(page), self._font, max(0, text_end - text_x))
        self.create_text(text_x, 20, text=label, font=self._font, fill=ink, anchor="w")
        if show_close:
            if self._hover == ("close", page) and not ghost:
                self.create_oval(close_x - 8, 12, close_x + 8, 28, fill=self._button_fill, outline="")
            self.create_line(close_x - 3, 17, close_x + 3, 23, fill=ink, width=1.5, capstyle="round")
            self.create_line(close_x - 3, 23, close_x + 3, 17, fill=ink, width=1.5, capstyle="round")
            left, right = max(self.left_inset, close_x - 10), min(self._viewport_end, close_x + 10)
            if left < right and not ghost:
                self.hit_regions.append(("close", page, left, 8, right, 32))
        group = self._membership.get(page)
        if group:
            self.create_line(x, 36, end, 36, fill=GROUP_COLORS[group.color], width=3)

    def _icon_button(self, kind, left, right):
        center = (left + right) / 2
        hover = self._hover == (kind, None)
        if kind == "overflow" or hover:
            self._round_rect(left + 1, 6, right - 1, 33, 8,
                             self._button_fill if hover else self._hover_fill)
        if kind == "new":
            self.create_line(center - 5, 20, center + 5, 20, fill=self._ink, width=1.7, capstyle="round")
            self.create_line(center, 15, center, 25, fill=self._ink, width=1.7, capstyle="round")
        else:
            self.create_line(center - 4, 18, center, 22, center + 4, 18,
                             fill=self._ink, width=1.7, capstyle="round", joinstyle="round")
        self.hit_regions.append((kind, None, left, 3, right, 37))

    def _round_rect(self, l, t, r, b, radius, color):
        self.create_polygon(l + radius, t, r - radius, t, r, t, r, t + radius,
                            r, b - radius, r, b, r - radius, b, l + radius, b,
                            l, b, l, b - radius, l, t + radius, l, t,
                            smooth=True, splinesteps=12, fill=color, outline="")

    @staticmethod
    def _truncate(text, font, width):
        if font.measure(text) <= width:
            return text
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if font.measure(text[:mid] + "…") <= width:
                lo = mid
            else:
                hi = mid - 1
        return text[:lo] + "…"

    def _hit(self, event):
        for kind, target, left, top, right, bottom in reversed(self.hit_regions):
            if left <= event.x < right and top <= event.y < bottom:
                return kind, target
        return None

    def _motion(self, event):
        hover = self._hit(event)
        if hover != self._hover:
            self._hover = hover
            self._draw()

    def _leave(self, _event):
        if self._hover is not None:
            self._hover = None
            self._draw()

    def _press(self, event):
        self._motion(event)
        self._pressed = self._hit(event)
        if self._pressed is None and self.titlebar_window is not None:
            origin = self.titlebar_window.frame().origin
            self._window_drag = (event.x_root, event.y_root, origin.x, origin.y)
        self._down_x = event.x
        self._dragging = False
        self._drag_delta = 0
        if self._pressed and self._pressed[0] == "tab":
            self._select(self._pressed[1])
        return "break"

    def _drag(self, event):
        if self._window_drag is not None:
            start_x, start_y, left, bottom = self._window_drag
            self.titlebar_window.setFrameOrigin_((left + event.x_root - start_x, bottom - event.y_root + start_y))
            return "break"
        if not self._pressed or self._pressed[0] != "tab":
            return "break"
        delta = event.x - self._down_x
        if not self._dragging and abs(delta) < 5:
            return "break"
        self._dragging = True
        self._drag_delta = delta
        if event.x < self.left_inset + 10 or event.x > self._viewport_end - 10:
            self._offset = max(0, min(self._limit, self._offset + (18 if delta > 0 else -18)))
        self._draw()
        return "break"

    def _release(self, event):
        self._window_drag = None
        pressed, self._pressed = self._pressed, None
        dragged, self._dragging = self._dragging, False
        self._drag_delta = 0
        hit = self._hit(event)
        if dragged:
            self._hover = hit
            self._draw()
            if hit and hit[0] in ("tab", "close") and hit[1] is not pressed[1]:
                self._reorder(pressed[1], hit[1])
        elif hit and hit == pressed:
            kind, target = hit
            if kind == "close":
                self._close(target)
            elif kind == "group":
                self._toggle_group(target)
            elif kind == "new":
                self._new_tab()
            elif kind == "overflow":
                self._overflow(self.winfo_rootx() + self.winfo_width() - 34,
                               self.winfo_rooty() + self.HEIGHT)
        return "break"

    def _popup(self, event):
        self._pressed = None
        hit = self._hit(event)
        page = hit[1] if hit and hit[0] in ("tab", "close") else None
        group = hit[1] if hit and hit[0] == "group" else None
        self._context(page, group, event.x_root, event.y_root)
        return "break"

    def _wheel(self, event):
        if event.delta:
            return self._scroll(-70 if event.delta > 0 else 70)

    def _trackpad(self, event):
        dx, dy = self.tk.splitlist(self.tk.call("tk::PreciseScrollDeltas", event.delta))
        delta = dx if self.tk.getdouble(dx) else dy
        pixels = self.tk.getdouble(self.tk.call("tk::ScaleNum", delta))
        return self._scroll(-pixels)

    def _scroll(self, delta):
        self._offset = max(0, min(self._limit, self._offset + delta))
        self._draw()
        return "break"
