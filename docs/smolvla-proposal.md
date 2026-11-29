# Proposal: trial SmolVLA alongside ACT

Status: draft, 2026-11-29. Nothing described here has been built or installed.

## Summary

Run a limited trial of [SmolVLA](https://huggingface.co/docs/lerobot/smolvla), but keep ACT as the default model until SmolVLA beats it on this arm.

The first step is a memory test that takes no new data and moves no arm. It shows whether SmolVLA can be trained on the laptop's GPU (RTX 4060, 8 GB). After that, record about 50 takes of one task, train both models on them, and compare them over 20 tries each.

More takes are worth recording whatever happens with SmolVLA: the current dataset has 14, and the target in this repo is 50.

**Decision needed:** approve the memory test (phase 1). Each later phase has its own stopping point.

## Background

### What SmolVLA is

SmolVLA is a 450M-parameter model that turns camera images, joint positions and a written instruction into arm motion. It is meant to be fine-tuned from a pretrained checkpoint, `lerobot/smolvla_base` (Apache 2.0). ACT, which the repo uses now, is trained from scratch on each task and takes no instruction.

The base checkpoint takes 6 joint values in and gives 6 out, which matches the SO-101.

### Where the repo stands

| | Current state |
|---|---|
| Task | One: "Pick up the glue stick and put it in the box" |
| Data | 14 takes, 7,425 frames at 30 fps, wrist camera only |
| Model | ACT, stopped at step 25,000 of 30,000 |
| Test results | 3 successes in 15 tries: 12 failures, then 3 successes with the same checkpoint |
| LeRobot | 0.7.0, which includes the SmolVLA code but not its extra packages (`transformers`, `num2words`) |

The run of successes after a run of failures, with no change to the model, suggests that something in the test conditions changed. The comparison below is designed around that.

## Evidence

### SmolVLA against ACT on real arms

| Source | Setting | ACT | SmolVLA |
|---|---|---|---|
| [Independent benchmark](https://arxiv.org/html/2606.08881v1) | SO-101, 4 tasks, 100 demonstrations and 20 trials per task | 33.75% | 32.5% |
| [SmolVLA paper](https://arxiv.org/html/2506.01844v1), Table 4 | SO-101, 1 task, positions seen in training | 70 | 90 |
| SmolVLA paper, Table 4 | SO-101, 1 task, new positions | 40 | 50 |
| SmolVLA paper, Table 3 | SO-100, 3 tasks; ACT trained per task, SmolVLA on all tasks together | 48.3 | 78.3 |

How to read these:

- The independent benchmark treats the two as close to tied and notes its small number of trials.
- The paper was written by SmolVLA's authors, and its real-arm scores give partial credit (for example, 0.5 for the grasp and 0.5 for the placement). The sections checked give no trial count for the real-arm results.
- In the paper's SO-100 tests, SmolVLA without pretraining on robot data scored 40 when trained on one task, below ACT's 48.3. Its 78.3 came with both pretraining and several tasks in one model.

This repo has one task with one instruction, so the multi-task result does not apply to it yet.

### Amount of data

LeRobot recommends [about 50 episodes](https://huggingface.co/docs/lerobot/smolvla) to start, in its example 10 at each of 5 object positions. It reports that a similar 25-episode dataset gave "bad performance".

### Memory and training time

LeRobot's [hardware guide](https://huggingface.co/docs/lerobot/hardware_guide) lists about 10–16 GB for SmolVLA and 2–6 GB for ACT, both at batch size 8. The guide says memory scales roughly linearly with batch size, so a smaller batch may fit in 8 GB. No source found confirms it.

Running the trained model should fit, since the weights take about 0.9 GB. Its speed on this GPU has not been measured.

The guide suggests 5–10 passes over the data. At the current average of about 530 frames per take, 50 takes is about 26,500 frames. Ten passes is then about 33,000 steps at batch size 8, or 66,000 at batch size 4. The SmolVLA page's own example (batch 64, 20,000 steps) would be about 48 passes, so the two pages disagree and the step count needs tuning.

## Plan

### Phase 1: memory test

In a separate environment outside the repo's `.venv`, run about 50 SmolVLA training steps on the existing takes at batch sizes 1, 2 and 4. Record peak memory and seconds per step.

The run takes place in a visible terminal. It downloads several GB and uses neither the arms nor the cameras.

**Continue locally if** batch size 2 or 4 fits with about 0.5 GB to spare and the projected training time is under 12 hours. **Otherwise** choose between a rented GPU and stopping here. Renting means uploading the dataset, which currently stays on this computer.

### Phase 2: record about 50 takes

- Create a new task with the `world` and `wrist` cameras. The existing dataset cannot gain a camera, and its takes cannot be mixed in.
- Record 10 takes at each of 5 marked object positions.
- Leave the world camera fixed until the comparison is finished.

### Phase 3: ACT baseline

Train ACT on the new takes with the current settings (about 1.5 hours).

### Phase 4: SmolVLA

Make the code changes below and fine-tune SmolVLA on the same takes.

### Phase 5: comparison

- 20 tries per model, 4 at each of the 5 positions.
- Alternate the models try by try, so that lighting, calibration and setup affect both equally. `test` only runs the newest model today, so it must first accept a chosen model.
- Count a try as a success only if the whole task is completed. Note the stage of each failure (reach, grasp, move, place).

**Adopt SmolVLA if** it succeeds at least 6 more times out of 20. Treat a smaller gap as a tie and keep ACT, which needs less memory and is already set up. Twenty tries cannot show a small difference reliably.

## Code changes (phase 4)

| Where | Change |
|---|---|
| [pyproject.toml](../pyproject.toml) | Add LeRobot's `smolvla` extra. Keep the override that leaves out `opencv-python-headless`. |
| [train/session.py:333](../train/session.py#L333) | Choose the model type instead of always passing `--policy.type=act`. SmolVLA uses `--policy.path=lerobot/smolvla_base`. |
| [train/session.py:332](../train/session.py#L332), [:386](../train/session.py#L386) | Pass `--rename_map` when training and when running the model: `world` to `camera1`, `wrist` to `camera2`. The base model expects `camera1` to `camera3`. |
| [train/config.py:43](../train/config.py#L43) | Separate batch size and step count per model type, and set the learning-rate decay steps to match. |
| [train/session.py:319](../train/session.py#L319), [:329](../train/session.py#L329) | Replace time estimates that assume ACT's speed. |
| [train/session.py:287](../train/session.py#L287), [:351](../train/session.py#L351) | Make "unfinished run" and "newest model" aware of the model type. Read it from the saved model's config and keep the folder names, because `RUN_GLOB` only matches `<slug>_<date>`. |
| [train/session.py:364](../train/session.py#L364) | Let `test` run a chosen model, as phase 5 needs. |
| [train/session.py:386](../train/session.py#L386) | If motion pauses between action chunks, try `--inference.type=rtc`, which LeRobot suggests for slow inference. |

## Risks

| Risk | Response |
|---|---|
| Training does not fit in 8 GB | Phase 1 finds out before any recording or code change |
| SmolVLA is no better than ACT | ACT is trained first on the same takes, so the data is not wasted |
| Pauses or jerky motion while the model computes | Measure inference time before running on the arm; try `rtc` |
| `rtc` takes a different path through LeRobot than the code this repo patches | Check the patches in `train/session.py` and `train/preview.py` with stand-ins before any arm run |
| New packages disturb the working setup | Test in a separate environment first; keep the change on a branch |

Every run that moves the arm needs approval at the time, as in [CLAUDE.md](../CLAUDE.md).

## Alternatives

- **ACT only, with 50 takes.** The cheapest option, and contained in this plan: stop after phase 3 if ACT is good enough.
- **A larger model.** π0.5 (56.25%) and Wall-X (51.25%) scored higher in the independent benchmark. One paper says [full fine-tuning of π0.5 exceeds 24 GB](https://arxiv.org/html/2606.00253), without giving a measurement. Wall-X's memory needs were not checked.
- **Several tasks in one SmolVLA model.** This is where the paper reports its largest gain, and LeRobot has a tool to merge datasets. It needs more tasks recorded first.

## Open questions

1. Does fine-tuning fit on this GPU, and how long does it take? (Phase 1)
2. What changed between the 12 failed ACT tries and the 3 successes?
3. Which task should the 50 takes cover: the glue stick again, or a new one?
4. Is uploading the dataset to a rented GPU acceptable if local training does not fit?
