"""python -m pick.go '{"shoulder_lift": -14, ...}' [speed] [tip_clear]  -> sends a move, waits, prints status."""
import json, sys, time
from pathlib import Path
RUN = Path(__file__).resolve().parent / "run"
pose = json.loads(sys.argv[1])
cmd = {"id": time.time(), "pose": pose}
if len(sys.argv) > 2: cmd["speed"] = float(sys.argv[2])
if len(sys.argv) > 3: cmd["tip_clear"] = float(sys.argv[3])
(RUN / "cmd.tmp").write_text(json.dumps(cmd)); (RUN / "cmd.tmp").replace(RUN / "cmd.json")
time.sleep(0.5)
t0 = time.time()
while time.time() - t0 < 40:
    s = json.loads((RUN / "status.json").read_text())
    if s["last_id"] == cmd["id"] and (s["msg"].startswith("REJECTED") or not s["moving"]):
        break
    time.sleep(0.3)
time.sleep(0.6)
s = json.loads((RUN / "status.json").read_text())
print(s["msg"]); print("pose", s["pose"]); print("tip", s["tip_xyz"], "heights", s["heights"])
