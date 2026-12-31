"""Minimal pitch-black Islamic ornament and clean SVG icon buttons."""
import math
import time
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk


def rounded_rectangle(context, width, height, radius=12):
    context.new_sub_path()
    context.arc(width - radius, radius, radius, -math.pi / 2, 0)
    context.arc(width - radius, height - radius, radius, 0, math.pi / 2)
    context.arc(radius, height - radius, radius, math.pi / 2, math.pi)
    context.arc(radius, radius, radius, math.pi, 3 * math.pi / 2)
    context.close_path()


def make_svg_image(svg_body, color="#cbd5e1", size=18, stroke_width=1.7, filled=False):
    fill = color if filled else "none"
    stroke = "none" if filled else color
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
        f'viewBox="0 0 24 24" fill="{fill}" stroke="{stroke}" '
        f'stroke-width="{stroke_width}" stroke-linecap="round" stroke-linejoin="round">'
        f'{svg_body}</svg>'
    )
    loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
    loader.write(svg.encode("utf-8"))
    loader.close()
    return Gtk.Image.new_from_pixbuf(loader.get_pixbuf())


class IslamicDivider(Gtk.DrawingArea):
    def __init__(self):
        super().__init__()
        self.set_size_request(-1, 22)
        self.connect("draw", self.paint)

    def paint(self, widget, context):
        x, y = self.get_allocated_width() / 2, self.get_allocated_height() / 2
        # Subtle diamond ornament with hairline wings
        context.set_source_rgba(0.063, 0.725, 0.506, 0.48)
        context.set_line_width(1.1)
        r = 5.5
        context.move_to(x, y - r)
        context.line_to(x + r, y)
        context.line_to(x, y + r)
        context.line_to(x - r, y)
        context.close_path()
        context.stroke()

        context.set_source_rgba(1.0, 1.0, 1.0, 0.14)
        context.set_line_width(1.0)
        for direction in (-1, 1):
            context.move_to(x + direction * 16, y)
            context.line_to(x + direction * 78, y)
        context.stroke()
        return False


class HoverFill:
    def initialize_hover(self):
        self.hover_progress = 0.0
        self.hover_timer = None
        self.add_events(Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.connect("enter-notify-event", self.on_pointer_enter)
        self.connect("leave-notify-event", self.on_pointer_leave)
        self.connect("destroy", self.cancel_hover)

    def on_pointer_enter(self, *_):
        if self.get_sensitive():
            window = self.get_event_window()
            if window:
                window.set_cursor(Gdk.Cursor.new_from_name(self.get_display(), "pointer"))
            self.set_hover(True)
        return False

    def on_pointer_leave(self, *_):
        window = self.get_event_window()
        if window:
            window.set_cursor(None)
        self.set_hover(False)
        return False

    def cancel_hover(self, *_):
        if self.hover_timer:
            GLib.source_remove(self.hover_timer)
            self.hover_timer = None

    def set_hover(self, hovered):
        self.cancel_hover()
        start = time.monotonic()
        initial = self.hover_progress
        target = 1.0 if hovered and self.get_sensitive() else 0.0
        settings = Gtk.Settings.get_default()
        if not settings.get_property("gtk-enable-animations"):
            self.hover_progress = target
            self.queue_draw()
            return

        def tick():
            progress = min(1.0, (time.monotonic() - start) / 0.18)
            eased = 1 - (1 - progress) ** 3
            self.hover_progress = initial + (target - initial) * eased
            self.queue_draw()
            if progress == 1:
                self.hover_timer = None
                return False
            return True

        self.hover_timer = GLib.timeout_add(16, tick)

    def paint_fill(self, context):
        return


class FillButton(Gtk.Button, HoverFill):
    def __init__(self, label):
        super().__init__(label=label)
        self.initialize_hover()


class IconButton(FillButton):
    ICONS = {
        "read": ('<polyline points="20 6 9 17 4 12"/>', False, 2.2),
        "snooze": ('<circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 1.5"/><path d="M5 3L2 6"/><path d="M22 6l-3-3"/>', False, 1.7),
        "next": ('<line x1="19" y1="12" x2="5" y2="12"/><polyline points="11 18 5 12 11 6"/>', False, 1.7),
        "book": ('<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/>', False, 1.7),
        "play": ('<path d="M8.5 5.5v13l10-6.5z"/>', True, 1.0),
        "pause": ('<rect x="6.5" y="5.5" width="3.5" height="13" rx="1"/><rect x="14" y="5.5" width="3.5" height="13" rx="1"/>', True, 1.0),
        "loading": ('<circle cx="12" cy="12" r="8" stroke-dasharray="18 32"/>', False, 2.0),
        "copy": ('<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>', False, 1.7),
        "check": ('<polyline points="20 6 9 17 4 12"/>', False, 2.2),
        "settings": ('<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09c-.66 0-1.25.4-1.51 1z"/>', False, 1.65),
        "moon": ('<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>', False, 1.7),
        "sun": ('<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>', False, 1.7),
        "refresh": ('<path d="M21 2v6h-6"/><path d="M3 12a9 9 0 0 1 15-6.7L21 8"/><path d="M3 22v-6h6"/><path d="M21 12a9 9 0 0 1-15 6.7L3 16"/>', False, 1.7),
        "radio": ('<circle cx="12" cy="12" r="2"/><path d="M16.24 7.76a6 6 0 0 1 0 8.49m-8.48-.01a6 6 0 0 1 0-8.49m11.31-2.82a10 10 0 0 1 0 14.14m-14.14 0a10 10 0 0 1 0-14.14"/>', False, 1.7),
    }

    def __init__(self, icon, description, color="#a8b0b8", size=18):
        super().__init__(label="")
        self._color = color
        self._size = size
        self.set_icon(icon)
        self.set_tooltip_text(description)
        self.get_accessible().set_name(description)
        self.get_style_context().add_class("icon-action")

    def set_icon(self, icon, color=None, stroke_width=None):
        if color is not None:
            self._color = color
        body, filled, default_stroke = self.ICONS[icon]
        sw = default_stroke if stroke_width is None else stroke_width
        child = self.get_child()
        if child:
            self.remove(child)
        img = make_svg_image(body, color=self._color, size=self._size, stroke_width=sw, filled=filled)
        self.add(img)
        img.show()
