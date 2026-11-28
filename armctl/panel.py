"""Clickable control panel for the robot-arm # commands. Opened by #showallcommands (or: /usr/bin/python3 -m armctl.panel).

Runs on the system Python (GTK). Each button sends exactly what typing the command would, through armctl.hook
(run with the LeRobot venv), so names, renames and safety checks are identical. Refreshes every second.
"""

import json
import subprocess
import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from armctl.hook import ACTIONS, load_names, running_now  # noqa: E402  (stdlib-only imports)

APPS = Path(__file__).resolve().parent.parent
VENV_PY = str(Path.home() / "lerobot/.venv/bin/python")
BUTTON_ACTIONS = [a for a in ACTIONS if a not in ("show", "rename", "sequence", "train-stop", "camera-off",
                                                  "task-new", "task-use")]       # these need typed arguments
# a running command's row gets a Stop button that runs this command
STOP_WITH = {"camera-view": "camera-off", "leader-on": "leader-off", "recording-on": "recording-off", "train-record": "train-stop",
             "train-run": "train-stop", "train-model": "train-stop"}
SEQ_FILE = APPS / "armctl" / "last_sequence.json"


def takes_count() -> int:
    """takes of the active task, read fresh each time (the active task can change while the panel is open)"""
    from train import tasks
    try:
        reg = tasks.load()
        return tasks.takes(reg["tasks"][reg["active"]], reg["active"])
    except (OSError, ValueError, KeyError):
        return 0


def send(prompt: str) -> str:
    env = dict(__import__("os").environ, ARMCTL_FROM_PANEL="1")
    r = subprocess.run([VENV_PY, "-m", "armctl.hook"], cwd=APPS, env=env, input=json.dumps({"prompt": prompt}),
                       capture_output=True, text=True)
    try:
        return json.loads(r.stdout)["reason"]
    except (json.JSONDecodeError, KeyError):
        return (r.stdout + r.stderr).strip() or "(no response)"


class Panel(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Robot arm commands")
        self.set_default_size(620, -1)
        self.set_border_width(12)
        self.busy = False
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.add(box)
        hint = Gtk.Label(xalign=0)
        hint.set_markup("<b>Click a command to run it.</b>  Same as typing it in Claude Code.")
        box.pack_start(hint, False, False, 0)

        grid = Gtk.Grid(column_spacing=12, row_spacing=6)
        box.pack_start(grid, False, False, 0)
        self.rows = {}
        i = 0
        for a in BUTTON_ACTIONS:
            if a == "train-record":           # section heading before the training commands
                head = Gtk.Label(xalign=0)
                head.set_markup("\n<b>Training the arm with the camera</b>  (record → watch → train → test)")
                grid.attach(head, 0, i, 3, 1)
                i += 1
            btn = Gtk.Button()
            btn.connect("clicked", self.on_click, a)
            state = Gtk.Box(spacing=6)
            state.label = Gtk.Label(xalign=0)
            state.pack_start(state.label, False, False, 0)
            if a in STOP_WITH:
                state.stop = Gtk.Button(label="■ Stop")
                state.stop.connect("clicked", self.on_click, STOP_WITH[a])
                state.stop.set_no_show_all(True)
                state.pack_start(state.stop, False, False, 0)
            desc = Gtk.Label(label=ACTIONS[a][1], xalign=0)
            desc.set_line_wrap(True)
            desc.set_max_width_chars(60)
            grid.attach(btn, 0, i, 1, 1)
            grid.attach(state, 1, i, 1, 1)
            grid.attach(desc, 2, i, 1, 1)
            self.rows[a] = (btn, state)
            i += 1

        rename = Gtk.Button(label="Rename a command…")
        rename.connect("clicked", self.on_rename)
        box.pack_start(rename, False, False, 0)
        self.seq_btn = Gtk.Button()
        self.seq_btn.connect("clicked", self.on_sequence)
        box.pack_start(self.seq_btn, False, False, 0)
        self.review_btn = Gtk.Button()
        self.review_btn.connect("clicked", self.on_click, "train-videos")
        box.pack_start(self.review_btn, False, False, 0)

        self.others = Gtk.Label(xalign=0)
        box.pack_start(self.others, False, False, 0)
        frame = Gtk.Frame(label="Last result")
        self.result = Gtk.Label(label="—", xalign=0, yalign=0, selectable=True)
        self.result.set_line_wrap(True)
        self.result.set_max_width_chars(80)
        self.result.set_margin_start(8); self.result.set_margin_end(8)
        self.result.set_margin_top(4); self.result.set_margin_bottom(6)
        frame.add(self.result)
        box.pack_start(frame, True, True, 0)
        self.refresh()
        GLib.timeout_add_seconds(1, self.refresh)

    def refresh(self):
        names = load_names()
        actions, others = running_now()
        for a, (btn, state) in self.rows.items():
            btn.set_label(names[a])
            btn.set_sensitive(not self.busy)
            paused = a == "train-model" and (APPS / "train" / "logs" / ".training_paused").exists()
            state.label.set_markup('<span foreground="#c07800"><b>⏸ PAUSED</b></span>' if a in actions and paused
                                   else '<span foreground="#2e9e44"><b>▶ RUNNING</b></span>' if a in actions else "")
            if hasattr(state, "stop"):
                state.stop.set_visible(a in actions)
                state.stop.set_sensitive(not self.busy)
        self.seq_btn.set_label(f"Run a sequence of commands…   ({names['sequence']})")
        self.seq_btn.set_sensitive(not self.busy)
        self.review_btn.set_label(f"Review all training recordings…   ({takes_count()} takes, {names['train-videos']})")
        self.review_btn.set_sensitive(not self.busy)
        self.others.set_text(("Also using the arms: " + "; ".join(others)) if others else "")
        return True

    def on_click(self, _btn, action):
        name = load_names()[action]
        self.busy = True
        self.result.set_text(f"{name} … working")
        self.refresh()

        def work():
            out = send(name)
            GLib.idle_add(self.done, f"{name}\n{out}")

        threading.Thread(target=work, daemon=True).start()

    def done(self, text):
        self.busy = False
        self.result.set_text(text)
        self.refresh()
        return False

    def on_rename(self, _btn):
        names = load_names()
        d = Gtk.Dialog(title="Rename a command", transient_for=self, modal=True)
        d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Rename", Gtk.ResponseType.OK)
        area = d.get_content_area(); area.set_spacing(6); area.set_border_width(10)
        combo = Gtk.ComboBoxText()
        for a in ACTIONS:
            combo.append(a, names[a])
        combo.set_active(0)
        entry = Gtk.Entry(placeholder_text="new name, e.g. #drive")
        entry.set_activates_default(True)
        d.set_default_response(Gtk.ResponseType.OK)
        area.add(Gtk.Label(label="Command:", xalign=0)); area.add(combo)
        area.add(Gtk.Label(label="New name:", xalign=0)); area.add(entry)
        d.show_all()
        if d.run() == Gtk.ResponseType.OK and entry.get_text().strip():
            old = names[combo.get_active_id()]
            out = send(f"{names['rename']} {old} {entry.get_text().strip()}")
            self.result.set_text(out.split("\n\n")[0])
        d.destroy()
        self.refresh()


    # ---- sequence builder -------------------------------------------------------------------------------------
    def on_sequence(self, _btn):
        names = load_names()
        try:
            steps = json.loads(SEQ_FILE.read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            steps = []
        d = Gtk.Dialog(title="Run a sequence of commands", transient_for=self, modal=True)
        d.set_default_size(420, 380)
        d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Run sequence", Gtk.ResponseType.OK)
        area = d.get_content_area(); area.set_spacing(6); area.set_border_width(10)
        area.add(Gtk.Label(label="Steps run top to bottom; each waits for the one before to finish.\n"
                                 "Stops at the first step that fails.", xalign=0))
        store = Gtk.ListStore(str)
        for st in steps:
            store.append([st])
        view = Gtk.TreeView(model=store, headers_visible=False, reorderable=True)
        view.append_column(Gtk.TreeViewColumn("step", Gtk.CellRendererText(), text=0))
        sc = Gtk.ScrolledWindow(); sc.set_min_content_height(170); sc.add(view)
        area.pack_start(sc, True, True, 0)

        row1 = Gtk.Box(spacing=6)
        combo = Gtk.ComboBoxText()
        for a in BUTTON_ACTIONS:
            combo.append(a, names[a])
        combo.set_active(0)
        add = Gtk.Button(label="Add command")
        add.connect("clicked", lambda *_: store.append([names[combo.get_active_id()]]))
        row1.pack_start(combo, True, True, 0); row1.pack_start(add, False, False, 0)
        area.add(row1)

        row2 = Gtk.Box(spacing=6)
        spin = Gtk.SpinButton.new_with_range(0.5, 600, 0.5); spin.set_value(2)
        addw = Gtk.Button(label="Add wait")
        addw.connect("clicked", lambda *_: store.append([f"wait {spin.get_value():g}s"]))
        row2.pack_start(Gtk.Label(label="seconds:"), False, False, 0)
        row2.pack_start(spin, False, False, 0); row2.pack_start(addw, False, False, 0)
        area.add(row2)

        row3 = Gtk.Box(spacing=6)
        def move(delta):
            m, it = view.get_selection().get_selected()
            if it is None: return
            other = m.iter_previous(it) if delta < 0 else m.iter_next(it)
            if other is not None: m.swap(it, other)
        for label, fn in (("Remove selected", lambda *_: (lambda m_it: m_it[1] and m_it[0].remove(m_it[1]))(
                              view.get_selection().get_selected())),
                          ("Move up", lambda *_: move(-1)), ("Move down", lambda *_: move(1)),
                          ("Clear", lambda *_: store.clear())):
            b = Gtk.Button(label=label); b.connect("clicked", fn); row3.pack_start(b, False, False, 0)
        area.add(row3)
        d.show_all()
        resp = d.run()
        tokens = [r[0].replace("wait ", "") for r in store]
        d.destroy()
        if resp == Gtk.ResponseType.OK and tokens:
            self.start_sequence(tokens)

    def start_sequence(self, tokens):
        self.busy = True
        self.result.set_text("Sequence starting…")
        self.refresh()

        def work():
            env = dict(__import__("os").environ, ARMCTL_FROM_PANEL="1")
            p = subprocess.Popen([VENV_PY, "-m", "armctl.hook", "--sequence", *tokens], cwd=APPS, env=env,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            buf, last = "", "(no response)"
            while True:
                ch = p.stdout.read(1)
                if not ch:
                    break
                if ch == "\x1e":
                    last = buf; buf = ""
                    GLib.idle_add(self.result.set_text, last)
                else:
                    buf += ch
            p.wait()
            GLib.idle_add(self.done, last)

        threading.Thread(target=work, daemon=True).start()


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="local.lerobot.armctl.panel")

    def do_activate(self):
        win = self.props.active_window or Panel(self)
        win.show_all()
        win.present()
        snap = __import__("os").environ.get("ARMCTL_PANEL_SNAPSHOT")   # test aid: save a PNG of the window
        if snap:
            def save():
                from gi.repository import Gdk
                gw = win.get_window()
                Gdk.pixbuf_get_from_window(gw, 0, 0, gw.get_width(), gw.get_height()).savev(snap, "png", [], [])
                return False
            GLib.timeout_add(1500, save)


if __name__ == "__main__":
    App().run([])
