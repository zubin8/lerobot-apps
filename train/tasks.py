"""Manage the desk tasks in train/tasks.json (used by #tasks, #tasknew, #taskuse).

    python -m train.tasks list
    python -m train.tasks new <name> | <instruction> | world        (or world+wrist)
    python -m train.tasks use <name>

Stdlib only (runs from the hook's Python as well as the LeRobot venv).
"""

import json
import os
import re
import sys
from pathlib import Path

APPS = Path(__file__).resolve().parent.parent
TASKS_FILE = APPS / "train" / "tasks.json"
CAMERA_SETS = {"world": ["world"], "world+wrist": ["world", "wrist"]}
_hf = Path(os.environ.get("HF_LEROBOT_HOME", Path(os.environ.get("HF_HOME", "~/.cache/huggingface")) / "lerobot"))


def load() -> dict:
    return json.loads(TASKS_FILE.read_text())


def save(reg: dict):
    tmp = TASKS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(reg, indent=1, ensure_ascii=False) + "\n")
    tmp.replace(TASKS_FILE)


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def find(reg: dict, name: str):
    """task slug matching a slug or a display name (any case), or None"""
    key = slugify(name)
    for slug, t in reg["tasks"].items():
        if key in (slug, slugify(t["name"])):
            return slug
    return None


def takes(task: dict, slug: str) -> int:
    info = _hf.expanduser() / task.get("repo_id", f"local/{slug}") / "meta" / "info.json"
    try:
        return json.loads(info.read_text())["total_episodes"]
    except (FileNotFoundError, ValueError, KeyError):
        return 0


def models(slug: str) -> int:
    pat = re.compile(rf"^{re.escape(slug)}_\d{{4}}-\d\d-\d\d_\d+$")
    d = APPS / "outputs" / "train"
    return sum(1 for p in d.iterdir() if pat.match(p.name) and p.is_dir() and not p.is_symlink()) if d.exists() else 0


def listing(reg=None) -> str:
    reg = reg or load()
    lines = ["Desk tasks (▶ = active, used by the training commands):", ""]
    for slug, t in reg["tasks"].items():
        mark = "▶" if slug == reg["active"] else " "
        cams = " + ".join(t["cameras"])
        lines.append(f" {mark} {t['name']}  [{cams}]  {takes(t, slug)} take(s), {models(slug)} model(s)")
        lines.append(f"     \"{t['instruction']}\"")
    return "\n".join(lines)


def new(text: str) -> str:
    usage = ("Usage: #tasknew <name> | <instruction> | world   (or world+wrist)\n"
             "e.g.  #tasknew Pen in cup | Put the pen in the cup | world+wrist")
    parts = [p.strip() for p in text.split("|")]
    if len(parts) != 3 or not all(parts):
        return usage
    name, instruction, cams = parts
    cams = cams.lower().replace(" ", "")
    if cams not in CAMERA_SETS:
        return f"Cameras must be 'world' or 'world+wrist', not '{parts[2]}'.\n{usage}"
    reg = load()
    slug = slugify(name)
    if not slug:
        return "The name needs at least one letter or number."
    if find(reg, name):
        return f"There is already a task called {name}. Pick another name, or switch to it with #taskuse."
    reg["tasks"][slug] = {"name": name, "instruction": instruction, "cameras": CAMERA_SETS[cams],
                          "repo_id": f"local/{slug}"}
    reg["active"] = slug
    save(reg)
    return f"Created task {name} [{' + '.join(CAMERA_SETS[cams])}] and made it active.\n\n" + listing(reg)


def use(name: str) -> str:
    reg = load()
    slug = find(reg, name)
    if slug is None:
        return f"No task called {name}.\n\n" + listing(reg)
    reg["active"] = slug
    save(reg)
    return f"Active task: {reg['tasks'][slug]['name']}.\n\n" + listing(reg)


def main():
    cmd, rest = (sys.argv[1] if len(sys.argv) > 1 else ""), " ".join(sys.argv[2:])
    if cmd == "list":
        print(listing())
    elif cmd == "new":
        print(new(rest))
    elif cmd == "use" and rest:
        print(use(rest))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
