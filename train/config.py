"""Settings for training the follower on one camera task (shared by the # commands, the export and the viewer).

Stdlib only: imported by both the LeRobot venv and the system-Python GTK viewer.
"""

import os
from pathlib import Path

TASK_NAME = "Glue stick"                                       # used in window titles and video names
TASK = "Pick up the glue stick and put it in the box"          # the instruction stored with every take
REPO_ID = "local/gluestick_2cam"                               # local only, never uploaded
# Cameras recorded with every take: wrist + overhead (2026-11-22). The 14 wrist-only takes stay in local/gluestick,
# untouched; a dataset can't mix 1- and 2-camera takes, so 2-camera takes start a new dataset.
CAMERAS = ("wrist", "overhead")
MODEL_PREFIX = "gluestick2cam_"                                # training run folders: <prefix><stamp>

# You decide when takes end: SPACE ends a take, SPACE again (after putting the glue stick back) starts the next.
# These are only safety caps in case you walk away.
EPISODE_S = 600         # max length of one take
RESET_S = 600           # max time between takes (the leader still drives the follower)
TAKES_PER_SESSION = 100 # takes per #trainrecord run - stop whenever you like with q
TARGET_TAKES = 50       # how many good takes to collect before training

TRAIN_STEPS = 30_000
BATCH_SIZE = 8
TEST_TAKES = 5          # tries per #trainrun
TEST_EPISODE_S = 20

APPS = Path(__file__).resolve().parent.parent
_hf = Path(os.environ.get("HF_LEROBOT_HOME", Path(os.environ.get("HF_HOME", "~/.cache/huggingface")) / "lerobot"))
DATA_ROOT = _hf.expanduser() / REPO_ID                         # the LeRobot dataset itself
MODELS_DIR = APPS / "outputs" / "train"                        # one folder per training run
LATEST_MODEL = MODELS_DIR / f"{MODEL_PREFIX}latest"          # symlink to the newest finished training run
TEST_ROOT = APPS / "outputs" / "test_runs"
VIDEOS_DIR = Path.home() / "Videos" / "Robot training" / f"{TASK_NAME} (2 cameras)"
INDEX_FILE = VIDEOS_DIR / ".index.json"                        # written by train.export, read by the viewer
TIMES_FILE = APPS / "train" / f"take_times_{REPO_ID.split('/')[-1]}.json"  # when each take was recorded (list, by take)
LOG_DIR = APPS / "train" / "logs"
_sandbox = os.environ.get("TRAIN_SANDBOX")                     # test aid: keep data/videos in a scratch folder
if _sandbox:
    DATA_ROOT = Path(_sandbox) / "data"
    VIDEOS_DIR = Path(_sandbox) / "videos"
    INDEX_FILE = VIDEOS_DIR / ".index.json"
    TIMES_FILE = Path(_sandbox) / "take_times.json"
VENV_PY = str(Path.home() / "lerobot/.venv/bin/python")
