"""Settings for training the follower on desk tasks (shared by the # commands, the export and the viewer).

Every task lives in train/tasks.json: its name, instruction, cameras ("world", optionally "wrist") and dataset.
The "active" task is the one #trainrecord / #trainvideos / #trainmodel / #trainrun work on; change it with
#taskuse (or `python -m train.tasks use <name>`). Each task has its own dataset, videos and models. A dataset
can't change cameras later, so pick a task's cameras when you create it.

Stdlib only: imported by both the LeRobot venv and the system-Python GTK viewer.
"""

import json
import os
from pathlib import Path

from common.env import VENV_PY  # noqa: F401  (used as C.VENV_PY)

APPS = Path(__file__).resolve().parent.parent
TASKS_FILE = APPS / "train" / "tasks.json"


def load_tasks() -> dict:
    return json.loads(TASKS_FILE.read_text())


_reg = load_tasks()
TASK_SLUG = os.environ.get("TRAIN_TASK") or _reg["active"]    # TRAIN_TASK: run one command on another task
os.environ.setdefault("TRAIN_TASK", TASK_SLUG)                 # programs started from here stay on this task
_task = _reg["tasks"][TASK_SLUG]
TASK_NAME = _task["name"]                                      # used in window titles and video names
TASK = _task["instruction"]                                    # the instruction stored with every take
CAMERAS = tuple(_task["cameras"])                              # camera keys recorded with every take
REPO_ID = _task.get("repo_id", f"local/{TASK_SLUG}")           # local only, never uploaded
MODEL_PREFIX = f"{TASK_SLUG}_"                                 # training run folders: <prefix><YYYY-MM-DD_HHMM>
RUN_GLOB = MODEL_PREFIX + "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]_*"   # only this task's runs

# You decide when takes end: SPACE ends a take, SPACE again (after putting the glue stick back) starts the next.
# These are only safety caps in case you walk away.
EPISODE_S = 600         # max length of one take
RESET_S = 600           # max time between takes (the leader still drives the follower)
TAKES_PER_SESSION = 100 # takes per #trainrecord run - stop whenever you like with q
TARGET_TAKES = 50       # how many good takes to collect before training

TRAIN_STEPS = _task.get("train_steps", 30_000)   # per task in tasks.json, else 30k
BATCH_SIZE = 8
SAVE_FREQ = 10_000 if TRAIN_STEPS > 40_000 else 5_000   # checkpoint every N steps (~600 MB each)
TEST_TAKES = 5          # tries per #trainrun
TEST_EPISODE_S = 300  # a try ends at this limit, or earlier when SPACE is pressed

_hf = Path(os.environ.get("HF_LEROBOT_HOME", Path(os.environ.get("HF_HOME", "~/.cache/huggingface")) / "lerobot"))
DATA_ROOT = _hf.expanduser() / REPO_ID                         # the LeRobot dataset itself
MODELS_DIR = APPS / "outputs" / "train"                        # one folder per training run
LATEST_MODEL = MODELS_DIR / f"{MODEL_PREFIX}latest"               # symlink to the newest finished training run
TEST_ROOT = APPS / "outputs" / "test_runs"
VIDEOS_DIR = Path.home() / "Videos" / "Robot training" / TASK_NAME
INDEX_FILE = VIDEOS_DIR / ".index.json"                        # written by train.export, read by the viewer
TIMES_FILE = APPS / "train" / f"take_times_{TASK_SLUG}.json"             # when each take was recorded (list, by take)
LOG_DIR = APPS / "train" / "logs"
_sandbox = os.environ.get("TRAIN_SANDBOX")                     # test aid: keep data/videos in a scratch folder
if _sandbox:
    DATA_ROOT = Path(_sandbox) / "data"
    VIDEOS_DIR = Path(_sandbox) / "videos"
    INDEX_FILE = VIDEOS_DIR / ".index.json"
    TIMES_FILE = Path(_sandbox) / "take_times.json"
