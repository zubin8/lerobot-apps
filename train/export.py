"""Turn every recorded take into its own nicely named video you can watch, plus a thumbnail.

    python -m train.export        (run automatically after recording and after deleting a take)

LeRobot stores many takes back-to-back inside one AV1 video file; this cuts out each take and re-encodes it as
ordinary H.264 MP4 (a task's cameras side by side, world camera first) into ~/Videos/Robot training/<task>/, e.g.  "Glue stick - take 07 - Sat 21 Nov, 14.32 - 11s.mp4".
Only new or changed takes are encoded; renamed ones are just renamed. Writes .index.json for the viewer.
"""

import json
import subprocess

from train import config as C


def _times():
    try:
        return json.loads(C.TIMES_FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def takes():
    """-> list of dicts per take: take (1-based), src video, start, end, seconds, recorded"""
    if not (C.DATA_ROOT / "meta" / "info.json").exists():
        return []
    from lerobot.datasets.lerobot_dataset import LeRobotDatasetMetadata
    meta = LeRobotDatasetMetadata(C.REPO_ID, root=C.DATA_ROOT)
    if meta.total_episodes == 0 or meta.episodes is None:
        return []
    order = {f"observation.images.{n}": k for k, n in enumerate(C.CAMERAS)}     # world first, then wrist
    keys = sorted(meta.video_keys, key=lambda k: order.get(k, len(order)))
    times = _times()
    out = []
    for ep in meta.episodes:
        i = ep["episode_index"]
        cams = []
        for key in keys:
            src = C.DATA_ROOT / meta.video_path.format(video_key=key, chunk_index=ep[f"videos/{key}/chunk_index"],
                                                       file_index=ep[f"videos/{key}/file_index"])
            cams.append((str(src), ep[f"videos/{key}/from_timestamp"], ep[f"videos/{key}/to_timestamp"]))
        src, a, b = cams[0]
        out.append({"take": i + 1, "src": src, "start": a, "end": b, "seconds": round(b - a, 1), "cams": cams,
                    "recorded": times[i] if i < len(times) and times[i] else ""})
    return out


def encode_cmd(t, dst) -> list:
    """ffmpeg command cutting one take out of each camera's video; several cameras go side by side."""
    cmd = ["ffmpeg", "-y", "-v", "error"]
    for src, a, b in t["cams"]:
        cmd += ["-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", src]
    n = len(t["cams"])
    if n > 1:
        scaled = "".join(f"[{k}:v]scale=-2:480,setsar=1[v{k}];" for k in range(n))
        cmd += ["-filter_complex", scaled + "".join(f"[v{k}]" for k in range(n)) + f"hstack=inputs={n}:shortest=1[out]",
                "-map", "[out]"]
    return cmd + ["-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
                  "-movflags", "+faststart", str(dst)]


def name_for(t, n_total):
    width = max(2, len(str(n_total)))
    when = f" - {t['recorded'].replace(':', '.')}" if t["recorded"] else ""
    return f"{C.TASK_NAME} - take {t['take']:0{width}d}{when} - {t['seconds']:.0f}s.mp4"


def export() -> list:
    C.VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
    thumbs = C.VIDEOS_DIR / ".thumbs"
    thumbs.mkdir(exist_ok=True)
    try:
        old = {e["key"]: e for e in json.loads(C.INDEX_FILE.read_text())}
    except (FileNotFoundError, json.JSONDecodeError):
        old = {}
    all_takes = takes()
    index, keep = [], set()
    # a take is identified by where it sits in the source video (stable while new takes are appended;
    # deleting a take rewrites the videos, so train.session wipes the exports first)
    for t in all_takes:
        key = f"{t['src']}|{t['start']:.3f}|{t['end']:.3f}"
        name = name_for(t, len(all_takes))
        dst = C.VIDEOS_DIR / name
        thumb = thumbs / (name[:-4] + ".jpg")
        prev = old.get(key)
        if prev and (C.VIDEOS_DIR / prev["file"]).exists():
            if prev["file"] != name:
                (C.VIDEOS_DIR / prev["file"]).rename(dst)
            pt = thumbs / prev["thumb"]
            if pt.exists() and pt != thumb:
                pt.rename(thumb)
        if not dst.exists():
            print(f"  encoding {name}", flush=True)
            subprocess.run(encode_cmd(t, dst), check=True)
        if not thumb.exists():
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{min(t['seconds'] / 2, 3):.2f}", "-i", str(dst),
                            "-frames:v", "1", "-vf", "scale=-2:150", str(thumb)], check=True)
        keep.update({dst.name, thumb.name})
        index.append({"key": key, "take": t["take"], "file": name, "thumb": thumb.name, "seconds": t["seconds"],
                      "recorded": t["recorded"]})
    for f in list(C.VIDEOS_DIR.glob("*.mp4")) + list(thumbs.glob("*.jpg")):
        if f.name not in keep:                 # deleted takes
            f.unlink()
    C.INDEX_FILE.write_text(json.dumps(index, indent=1))
    return index


if __name__ == "__main__":
    idx = export()
    print(f"{len(idx)} take video(s) in {C.VIDEOS_DIR}")
