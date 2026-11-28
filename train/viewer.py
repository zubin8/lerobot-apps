"""Window listing every recorded take with a thumbnail: click Play to watch it, Delete to remove a bad one.

Opened by #trainvideos (and automatically after a recording session). Runs on the system Python (GTK);
the videos themselves are made by train.export (LeRobot venv) into ~/Videos/Robot training/<task>/.
"""

import json
import os
import subprocess
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, GLib, Gtk  # noqa: E402

from train import config as C  # noqa: E402


def load_index():
    try:
        return json.loads(C.INDEX_FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return []


class Viewer(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=f"Training recordings - {C.TASK_NAME}")
        self.set_default_size(720, 640)
        self.set_border_width(10)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.add(box)
        self.summary = Gtk.Label(xalign=0)
        box.pack_start(self.summary, False, False, 0)
        bar = Gtk.Box(spacing=6)
        self.checks = {}                 # take number -> its checkbox
        for label, fn in (("Select all", lambda *_: self.select(True)), ("Select none", lambda *_: self.select(False)),
                          ("Open folder", self.on_folder), ("Refresh", lambda *_: self.reload(export=True))):
            b = Gtk.Button(label=label)
            b.connect("clicked", fn)
            bar.pack_start(b, False, False, 0)
        self.del_btn = Gtk.Button()
        self.del_btn.get_style_context().add_class("destructive-action")
        self.del_btn.connect("clicked", self.on_delete_selected)
        bar.pack_end(self.del_btn, False, False, 0)
        self.status = Gtk.Label(xalign=0)
        bar.pack_start(self.status, True, True, 6)
        box.pack_start(bar, False, False, 0)
        sc = Gtk.ScrolledWindow()
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        sc.add(self.list)
        box.pack_start(sc, True, True, 0)
        self.reload()

    def reload(self, export=False):
        if export:
            self.status.set_text("Updating videos…")

            def work():
                subprocess.run([C.VENV_PY, "-m", "train.export"], cwd=C.APPS, capture_output=True)
                GLib.idle_add(self.reload)
            threading.Thread(target=work, daemon=True).start()
            return False
        self.status.set_text("")
        for row in self.list.get_children():
            self.list.remove(row)
        self.checks = {}
        idx = load_index()
        total = sum(t["seconds"] for t in idx)
        self.summary.set_markup(
            f"<b>{len(idx)} take{'s' if len(idx) != 1 else ''}</b> of “{C.TASK}”  ·  {total / 60:.1f} min in total"
            f"  ·  aim for {C.TARGET_TAKES} before training\n"
            "Watch each take; delete any where the grab failed, the arm hesitated a lot, or something else "
            "went wrong.\nThe model copies what it sees, so a few bad takes hurt more than fewer good ones.")
        if not idx:
            self.list.add(Gtk.Label(label="No takes yet - record some with #trainrecord.", margin=20))
        for t in reversed(idx):                       # newest first
            row = Gtk.Box(spacing=12, margin=6)
            chk = Gtk.CheckButton()
            chk.connect("toggled", lambda *_: self.update_count())
            self.checks[t["take"]] = chk
            row.pack_start(chk, False, False, 0)
            thumb = C.VIDEOS_DIR / ".thumbs" / t["thumb"]
            if thumb.exists():
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(thumb), -1, 110, True)
                row.pack_start(Gtk.Image.new_from_pixbuf(pb), False, False, 0)
            text = Gtk.Label(xalign=0)
            text.set_markup(f"<b><big>Take {t['take']}</big></b>\n{t['seconds']:.1f} s"
                            + (f"  ·  recorded {GLib.markup_escape_text(t['recorded'])}" if t["recorded"] else "")
                            + f"\n<small>{GLib.markup_escape_text(t['file'])}</small>")
            text.set_line_wrap(True)
            row.pack_start(text, True, True, 0)
            play = Gtk.Button(label="▶ Play")
            play.connect("clicked", self.on_play, t)
            dele = Gtk.Button(label="Delete")
            dele.connect("clicked", lambda _b, n=t["take"]: self.delete([n]))
            btns = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.CENTER)
            btns.pack_start(play, False, False, 0)
            btns.pack_start(dele, False, False, 0)
            row.pack_end(btns, False, False, 0)
            self.list.add(row)
        self.list.show_all()
        self.update_count()
        return False

    def selected(self):
        return sorted(n for n, c in self.checks.items() if c.get_active())

    def select(self, on):
        for c in self.checks.values():
            c.set_active(on)

    def update_count(self):
        n = len(self.selected())
        self.del_btn.set_label(f"Delete selected ({n})")
        self.del_btn.set_sensitive(n > 0)

    def on_delete_selected(self, *_):
        if self.selected():
            self.delete(self.selected())

    def on_play(self, _b, t):
        path = str(C.VIDEOS_DIR / t["file"])
        # ffplay: small built-in player. Space pauses, Left/Right seek, q or closing the window ends it.
        subprocess.Popen(["ffplay", "-autoexit", "-loglevel", "quiet", "-window_title", f"Take {t['take']}",
                          "-x", "480", path], start_new_session=True, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)

    def on_folder(self, *_):
        subprocess.Popen(["xdg-open", str(C.VIDEOS_DIR)], start_new_session=True)

    def delete(self, takes):
        what = f"take {takes[0]}" if len(takes) == 1 else f"{len(takes)} takes ({', '.join(map(str, takes))})"
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.WARNING,
                              buttons=Gtk.ButtonsType.OK_CANCEL, text=f"Delete {what} from the training data?")
        d.format_secondary_text("They are removed from the dataset and their videos are deleted. The remaining "
                                "takes are renumbered. (LeRobot keeps one backup copy of the dataset before this "
                                "delete.)")
        ok = d.run() == Gtk.ResponseType.OK
        d.destroy()
        if not ok:
            return
        self.status.set_text(f"Deleting {what} and updating videos…")
        self.set_sensitive(False)

        def work():
            r = subprocess.run([C.VENV_PY, "-m", "train.session", "delete", *map(str, takes)], cwd=C.APPS,
                               capture_output=True, text=True)
            msg = (r.stdout + r.stderr).strip().splitlines()
            GLib.idle_add(self.after_delete, msg[-1] if msg else "")
        threading.Thread(target=work, daemon=True).start()

    def after_delete(self, msg):
        self.set_sensitive(True)
        self.reload()
        self.status.set_text(msg)
        return False


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="local.lerobot.train.viewer" + (".test" if C._sandbox else ""))

    def do_activate(self):
        win = self.props.active_window
        if win:
            win.reload()
        else:
            win = Viewer(self)
        win.show_all()
        win.present()
        snap = os.environ.get("ARMCTL_PANEL_SNAPSHOT")   # test aid: save a PNG of the window
        if snap:
            def save():
                from gi.repository import Gdk
                gw = win.get_window()
                Gdk.pixbuf_get_from_window(gw, 0, 0, gw.get_width(), gw.get_height()).savev(snap, "png", [], [])
                return False
            GLib.timeout_add(1500, save)


if __name__ == "__main__":
    App().run([])
