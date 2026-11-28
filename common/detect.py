"""Object detection overlay for the live camera windows (#cameraview, #trainrun). Display only: nothing here is
recorded or given to the ACT model.

YOLO-World is open-vocabulary: it looks only for the objects it is given by name, here the keys of OBJECTS (the
task objects, plus a few desk things and the hand/arm so those don't get called "box"). Edit the list freely.
Only boxes scoring at least MIN_SCORE are drawn.

The names are turned into the model's text form once and saved in models/; changing them makes a new one.
"""

import hashlib
import os
from pathlib import Path

import cv2

# what the model is told to look for -> the label shown. Plain names ("bottle cap") barely register on our
# objects; describing their look does (tested on the live cameras 2026-11-22). Add entries freely.
OBJECTS = {
    "yellow glue stick": "glue stick",             # task objects
    "red lid": "bottle cap",
    "white cardboard box": "box",
    "cup": "cup", "bottle": "bottle", "pen": "pen", "scissors": "scissors", "tape": "tape", "phone": "phone",
    "hand": "hand", "robot arm": "robot arm",      # decoys: so the arm and hands aren't labelled as an object above
}
MIN_SCORE = 0.1                                    # only boxes this sure or more are drawn (#cameraview: + / -)
MODELS = Path(__file__).resolve().parent.parent / "models"
WEIGHTS = MODELS / "yolov8s-worldv2.pt"            # downloaded on first use
COLORS = [(80, 255, 80), (80, 200, 255), (255, 160, 80), (255, 80, 255), (80, 255, 255), (255, 255, 80)]   # BGR


def vocabulary() -> list[str]:
    return list(OBJECTS)


def label(name: str) -> str:
    return OBJECTS.get(name, name)


class Detector:
    def __init__(self, min_score=MIN_SCORE):
        os.environ.setdefault("YOLO_AUTOINSTALL", "false")     # never pip-install anything behind our back
        from ultralytics import YOLOWorld
        MODELS.mkdir(exist_ok=True)
        self.objects = vocabulary()
        cached = MODELS / f"yolo-world-{hashlib.sha1('|'.join(self.objects).encode()).hexdigest()[:8]}.pt"
        if cached.exists():
            self.model = YOLOWorld(str(cached))
        else:
            print(f"Preparing object detection for {len(self.objects)} kinds of objects (once)...", flush=True)
            if not WEIGHTS.exists():
                cwd = os.getcwd()
                os.chdir(MODELS)                   # the first download lands in the working folder
                try:
                    YOLOWorld(WEIGHTS.name)
                finally:
                    os.chdir(cwd)
            self.model = YOLOWorld(str(WEIGHTS))
            self.model.set_classes(self.objects)
            self.model.save(str(cached))
        self.min_score = min_score

    def detect(self, bgr):
        """-> list of (label, score, (x1, y1, x2, y2)) with score >= min_score, best first."""
        r = self.model.predict(bgr, conf=self.min_score, verbose=False, imgsz=640)[0]
        out = [(self.objects[int(c)], float(s), tuple(int(v) for v in xyxy))
               for c, s, xyxy in zip(r.boxes.cls.tolist(), r.boxes.conf.tolist(), r.boxes.xyxy.tolist())]
        return sorted(out, key=lambda d: -d[1])

    def draw(self, bgr):
        """Detect and draw boxes + 'name 0.72' on the picture (in place). Returns the detections."""
        dets = self.detect(bgr)
        for name, score, (x1, y1, x2, y2) in dets:
            col = COLORS[self.objects.index(name) % len(COLORS)]
            cv2.rectangle(bgr, (x1, y1), (x2, y2), col, 2)
            txt = f"{label(name)} {score:.2f}"
            (tw, th), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 2)
            ty = max(y1, th + 6)
            cv2.rectangle(bgr, (x1, ty - th - 6), (x1 + tw + 6, ty), col, -1)
            cv2.putText(bgr, txt, (x1 + 3, ty - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 2)
        return [(label(n), s, b) for n, s, b in dets]
