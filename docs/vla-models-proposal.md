# Proposal: trial small VLA models alongside ACT

Status: draft, 2026-11-29. Nothing described here has been built or installed.

This proposal covers small vision-language-action (VLA) models that can drive the arm from this laptop, which has an RTX 4060 with 8 GB of GPU memory. Larger models are out of scope and are summarized at the end.

## Summary

Record about 50 takes of one task and train ACT on them as the baseline. Then compare ACT with the small VLAs that phase 1 shows can be trained on the laptop, in this order.

| Order | Model | Reason |
|---|---|---|
| 1 | SmolVLA | Two independent tests on an SO-101 include it. The installed LeRobot supports it and freezes its vision encoder by default. |
| 2 | NAT VLA | SO-100/101 data is 30% of its pretraining mix. No SO-101 success rate was found, and it needs a newer LeRobot. |
| 3 | Evo-1 | It needs 2.3 GB to run. LeRobot starts it without SO-101 pretraining. |

ACT stays the default until one of them beats it on this arm. All three models should run on the laptop. No measurement was found of whether they can be trained on it. Phase 1 makes one.

The decision needed now is whether to approve phase 1. Phase 1 moves no arm and records nothing.

## Background

A VLA takes camera images, joint positions and a written instruction, and outputs arm motion. It is fine-tuned from a large pretrained checkpoint. The repo uses ACT now. ACT is trained from scratch on each task and takes no instruction.

| | Current state |
|---|---|
| Task | There is one task, "Pick up the glue stick and put it in the box". |
| Data | There are 14 takes with 7,425 frames at 30 fps, from the wrist camera only. The repo's target is 50 takes. |
| Model | ACT stopped at step 25,000 of 30,000. |
| Test results | The model succeeded in 3 of 15 tries. It failed the first 12, then succeeded on the last 3 with the same checkpoint. |
| LeRobot | Version 0.7.0 is installed. It includes the SmolVLA and Evo-1 code but not their extra packages. |

The model did not change between the failures and the successes, so the test conditions may have. The comparison below alternates models to control for that.

## Evidence on the SO-101

Two independent tests with real SO-101 arms include both ACT and SmolVLA.

| Test | Setup | ACT | SmolVLA | X-VLA |
|---|---|---|---|---|
| [VLA-REPLICA](https://arxiv.org/html/2605.20774v1), training setting | 10 tasks in one model, 50 demonstrations per task, 5 runs per task | 18% | 26% | 14% |
| VLA-REPLICA, new objects or repetition counts | 8 tasks | 7.5% | 30% | 7.5% |
| [Failure benchmark](https://arxiv.org/html/2606.08881v1) | 4 tasks, one model per task, 100 demonstrations per task, 20 trials per task | 33.75% | 32.5% | Not tested |

- SmolVLA scored higher than ACT when one model learned several tasks. Its largest lead was on new objects and repetition counts.
- SmolVLA and ACT scored within 1.25 points of each other when each model learned one task. This repo has one task, so that result is the closer match.
- VLA-REPLICA trained SmolVLA for 40,000 steps at batch size 128 on four A6000 Ada GPUs. This laptop cannot do that.
- Both tests have few runs per task.
- SmolVLA's own [paper](https://arxiv.org/html/2506.01844v1) reports 90 for SmolVLA and 70 for ACT on one SO-101 task. Its scores give partial credit.

No SO-101 success rate was found for NAT VLA or Evo-1.

## Candidates

### Comparison

| | SmolVLA | NAT VLA | Evo-1 |
|---|---|---|---|
| Parameters | 0.45B | 0.54B | 0.78B |
| Memory to run | 2.0 to 2.2 GB | Not found. The weights are about 1.1 GB. | 2.3 GB |
| Memory to train | 10 to 16 GB at batch size 8 | About 18 GB at batch size 16 | Not found |
| Ways to reduce training memory | Frozen vision encoder (default), LoRA | Smaller batch with gradient accumulation | A first stage that trains only the action part |
| Pretraining | Community robot data, none from an SO-101 | Seven robots, 30% SO-100/101 | A general vision-language model |
| In LeRobot 0.7.0 | Yes | No. It was added after 0.7.0. | Yes |
| License | Apache 2.0 | LFM 1.0, which limits commercial use by company revenue | "Other" on the LIBERO checkpoint. To be checked. |

The Evo-1 authors measured 2.0 GB for running SmolVLA and 2.3 GB for running Evo-1 on an RTX 4090D. An [independent test](https://arxiv.org/html/2609.14146v1) measured 2.2 GB for SmolVLA on an RTX 2060 with 6 GB. The training figures come from LeRobot's [hardware guide](https://huggingface.co/docs/lerobot/hardware_guide) and [NAT VLA guide](https://github.com/huggingface/lerobot/blob/main/docs/source/nat_vla.mdx).

### 1. SmolVLA

`lerobot/smolvla_base` is the latest official version. No SmolVLA 2 was found. The model expects cameras named `camera1` to `camera3`.

SmolVLA may make the arm pause between sets of actions. On the RTX 2060 it took about 0.9 s to compute one set, and 1.2 s in the slowest 1% of cases. A set is 50 actions, or 1.7 s of motion at 30 fps. `#trainrun` uses `--inference.type=sync`, which waits while the model computes. `--inference.type=rtc` computes the next set during motion. No measurement was found for an RTX 4060. Phase 1 makes one.

### 2. NAT VLA

[`ahad-j/nat-vla-450m`](https://huggingface.co/ahad-j/nat-vla-450m) was published on 2026-11-16. It sends the first actions before it finishes computing the set, which shortens the pause described above.

- Its [paper](https://arxiv.org/abs/2611.28873) reports 55% on a Trossen AI Solo arm, with 481 demonstrations and 10 trials on each of 4 tasks. Grape placing scored 20%. In failed trials the gripper did not go low enough.
- LeRobot's development version includes it, and 0.7.0 does not. This repo pins LeRobot and patches its internals, so NAT VLA should be tried in a separate environment until a release includes it.
- Training updates its vision encoder and language model, so it may need more memory than SmolVLA.

### 3. Evo-1

Its [paper](https://arxiv.org/html/2511.04555v2) reports 78% on an xArm6, and 50% for SmolVLA in the same tests. The Evo-1 authors ran those tests. The authors also published an SO-100 checkpoint, `MINT-SJTU/Evo1_SO100`. That checkpoint is not in LeRobot's format, has no description and uses two fixed cameras.

### Models left out

All four models below run in 8 GB.

| Model | Reason |
|---|---|
| X-VLA (0.88B) | LeRobot lists 24 to 40 GB to train it. It scored below ACT on the SO-101 in VLA-REPLICA's training setting. |
| TurboVLA (0.2B) | Its authors report 80% to 92.5% on four tasks with an AgileX Piper arm. LeRobot does not include it, and no SO-101 support was found. |
| SmolWAM (0.88B) | It has simulation results only and a non-commercial license. LeRobot does not include it. |
| CoTinyVLA (0.9B) | It has simulation results only. It takes 1.4 s to compute a set of 8 actions. |

## Plan

### Phase 1: memory and speed test

The test runs in a separate environment outside the repo's `.venv`.

- Make a scratch dataset with two cameras by copying the wrist video into a second camera. The current takes have one camera and would understate the memory needed.
- Run about 50 training steps of SmolVLA and of Evo-1 (stage 1) at batch sizes 1, 2 and 4. If none of them fits for SmolVLA, repeat with LoRA.
- Do the same for NAT VLA in a second environment with LeRobot's development version.
- Record peak memory, seconds per step, and the time to compute one set of actions.

The test runs in a visible terminal and downloads several GB. It uses neither the arms nor the cameras.

A model qualifies if it meets all of these conditions.

- Batch size 2 or 4 fits with about 0.5 GB to spare.
- The projected training time is under 12 hours.
- It computes actions faster than the arm uses them.

### Phase 2: record about 50 takes

- Create a new task with the `world` and `wrist` cameras. The existing dataset cannot gain a camera, and its takes cannot be mixed in.
- Record 10 takes at each of 5 marked object positions. LeRobot recommends [about 50](https://huggingface.co/docs/lerobot/smolvla) and reports that 25 was not enough in a similar test.
- Leave the world camera in place until every comparison is finished.

### Phase 3: ACT baseline

Train ACT on the new takes, which takes about 1.5 hours. Run 20 tries, 4 at each position.

Stop here if ACT succeeds 16 or more times out of 20.

### Phase 4: small VLAs, one at a time

Train the qualifying models in the order above. Compare each with ACT before starting the next, and stop when one is adopted. Keep NAT VLA in its own environment, and change the repo's LeRobot only if NAT VLA is adopted.

### Comparing models

- Run 20 tries per model, 4 at each of the 5 positions. Alternate with ACT try by try, so that lighting, calibration and setup affect both equally.
- Count a success only if the whole task is completed. Note the stage of each failure (reach, grasp, move or place).
- Fix the number of training passes before the comparison. LeRobot suggests 5 to 10 passes. Fifty takes is about 26,500 frames, so ten passes is about 66,000 steps at batch size 4.

Adopt a model if it succeeds at least 6 more times out of 20 than the ACT run alongside it, and succeeds more often than ACT again in a second round of 20. Testing several models raises the odds that one scores well by chance. The second round checks for that.

## Code changes for phase 4

| Where | Change |
|---|---|
| [train/config.py:43](../train/config.py#L43) | Add a table of model types with the checkpoint or policy type, batch size, steps, learning-rate decay, camera mapping and extra flags. |
| [pyproject.toml](../pyproject.toml) | Add LeRobot's `smolvla` and `evo1` extras as needed. Keep the override that leaves out `opencv-python-headless`. |
| [train/session.py:333](../train/session.py#L333) | Build the training command from the table. It always passes `--policy.type=act` now. |
| [train/session.py:332](../train/session.py#L332), [:386](../train/session.py#L386) | For SmolVLA, pass `--rename_map` in training and when running. Map `world` to `camera1` and `wrist` to `camera2`. Evo-1 trained by policy type uses the dataset's own names, and LeRobot rejects `--rename_map` there. |
| [train/session.py:319](../train/session.py#L319), [:329](../train/session.py#L329) | Replace the time estimates, which assume ACT's speed. |
| [train/session.py:287](../train/session.py#L287), [:351](../train/session.py#L351) | Make "unfinished run" and "newest model" check the model type in the saved model's config. Keep the folder names, because `RUN_GLOB` only matches `<slug>_<date>`. |
| [train/session.py:364](../train/session.py#L364) | Let `test` run a chosen model and alternate between two models. |
| [train/session.py:386](../train/session.py#L386) | Choose `--inference.type` per model. Use `sync` for ACT, and `rtc` where the arm would otherwise pause. |

## Risks

| Risk | Response |
|---|---|
| No small VLA trains in 8 GB | Phase 1 shows this before any recording or code change. ACT with more takes remains. |
| No model beats ACT on one task | ACT is trained first on the same takes, so the data is still used. |
| The arm pauses or moves unevenly while a model computes | Phase 1 measures the speed. Use `rtc`, or NAT VLA's early actions. |
| `rtc` takes a different path through LeRobot than the code this repo patches | Check the patches in `train/session.py` and `train/preview.py` with stand-ins before any arm run. |
| A newer LeRobot breaks those patches | Keep NAT VLA in a separate environment, and upgrade the repo's LeRobot only on purpose. |
| New packages break the working setup | Test in a separate environment. Keep changes on a branch from `main`. |

Every run that moves the arm needs approval at the time, as [CLAUDE.md](../CLAUDE.md) requires.

## Alternatives

- **ACT only, with 50 takes.** This costs the least and is part of the plan. Stop after phase 3.
- **Several tasks in one SmolVLA model.** VLA-REPLICA measured SmolVLA's advantage over ACT in this setting. LeRobot can merge datasets. More tasks must be recorded first.

## Out of scope: larger models

Larger models scored higher but need more memory than this laptop has.

- In the failure benchmark, π0.5 scored 56.25% and Wall-X scored 51.25%.
- In VLA-REPLICA's training setting, π0.5 scored 54% and π0 scored 34%.
- LeRobot lists 24 to 40 GB to train π0.5 and Wall-X. Their weights alone take roughly 7 GB (π0.5) and 8 GB (Wall-X) to run.
- G0.5 has an SO-101 checkpoint with a non-commercial license. Its weights alone take about 5.7 GB.

## Open questions

1. Which of the three models train in 8 GB with two cameras, and how fast do they run? Phase 1 answers this.
2. What changed between the 12 failed ACT tries and the 3 successes?
3. Should the 50 takes cover the glue stick task again, or a new task?
4. Will more tasks follow? If so, SmolVLA's advantage with several tasks in one model becomes relevant.
