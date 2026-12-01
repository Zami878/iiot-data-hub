# ADR-018: Real-photo defect detection with PatchCore (VisA circuit boards, MVTec metal parts)

Status: accepted
Date: 2026-11-30
Decision owner: project owner (chose the datasets: VisA as the main result, MVTec AD as a
personal learning benchmark only)
Guide refs: D10, section 1 ("AI vision for automatic quality analysis"); revisits ADR-015

## Context

ADR-015's vision model is trained and tested on images our own code draws: grey textured
squares with drawn scratches, spots and cracks. Its 99.8 % accuracy shows that it learned our
generator. It says nothing about real defects. ADR-015 named the trigger for revisiting it:
"real camera images arrive". Public datasets of real industrial photos are the closest we can
get.

Datasets (both checked 2026-11-30):
- **VisA** (Amazon, Zou et al. 2022): 10,821 real photos of 12 objects. We use the 4 printed
  circuit boards (pcb1 to pcb4). The licence is CC BY 4.0 according to Amazon's official repository
  (`LICENSE-DATASET` in the archive), so commercial use is allowed with attribution. Anomalib's
  docs list it as CC BY-NC-SA, so we follow the licence file that ships with the data.
- **MVTec AD** (Bergmann et al.): real photos of 15 objects. We use screw, metal nut, cable
  and transistor. The licence is CC BY-NC-SA 4.0 ("not allowed to use the dataset for commercial
  purposes"). We use it only as a personal learning benchmark: it is downloaded, never committed,
  never shipped, and its results are labelled. Open question for the mentor: may Incedo use it
  internally?

Concepts:
- **One-class anomaly detection**: train on good parts only, flag anything that looks different.
  This matches factories, where defects are rare and new defect types keep appearing.
- **PatchCore** (Roth et al., CVPR 2022): a pretrained network describes every small patch of an
  image. The descriptors of good parts are stored in a memory bank, thinned with a greedy
  coreset. A new patch's distance to its nearest stored patch is its anomaly score, which also
  gives a heatmap of where the defect is.
- **AUROC**: the chance a random defective image scores above a random good one.

## Options considered

| | Option | Pros | Cons |
|---|---|---|---|
| Best-quality | Anomalib library with PatchCore plus newer models (EfficientAD, foundation-model methods), GPU training, OpenVINO export | State of the art, many models to compare | Large dependency tree (Lightning and more), and a GPU is useful for the newer models |
| **Balanced (chosen)** | **Our own ~250-line PatchCore** on PyTorch **CPU-only**, with a pretrained WideResNet-50 | Readable end to end (the owner is rebuilding coding skills); no GPU needed, since nothing is trained; one well-known method that matches the paper's numbers | Only one method; we maintain the code ourselves |
| Simplest | Keep the hand-made features + LightGBM from ADR-015 and retrain them on real photos | No new dependencies | Hand-made features don't separate real defects on complex textures; no heatmaps |

## Decision

- `ml/src/ml_training/patchcore.py`:
  - WideResNet-50 layer2+layer3 features, 3×3 local averaging, 512 numbers per patch;
  - 196 random patches per good image, then a greedy coreset of 10,000 patches;
  - Gaussian-smoothed heatmaps.
- Evaluation:
  - **official test splits**;
  - image and pixel AUROC;
  - **an operating point**: the pass/fail threshold is the 99th percentile of scores on held-out
    *good training* images, never tuned on the test set. At that threshold we report the share
    of defects caught and of false alarms.
- PyTorch is added as a `vision` dependency group, CPU wheels only (from
  download.pytorch.org/whl/cpu). It is installed for development and CI, never in service
  images (they install a single package with `--no-dev`).
- `make benchmark-vision` (VisA: download 1.9 GB, hash-checked, keep the 4 boards) and
  `make benchmark-mvtec`. Data lives in the gitignored `data/`. Results are committed in
  `ml/benchmarks/vision-visa/` and `ml/benchmarks/vision-mvtec/`.

## Results

See `ml/benchmarks/vision-visa/README.md` and `ml/benchmarks/vision-mvtec/README.md`; the
summary is in docs/STATUS.md.

## Why this, and not the alternatives

- Not anomalib: it would hide the method behind a framework. Our version is short enough to
  explain line by line, and it reproduces the paper's numbers.
- Not the ADR-015 features: they were designed for our generator's defects.
- No GPU: PatchCore trains nothing. Fitting is one forward pass per good image, which takes a
  few minutes per category on a laptop CPU.

## When to revisit

- Serving: the live vision-service still uses ADR-015. The next step is to export
  `PatchFeatures` to ONNX and serve it with onnxruntime plus the memory bank, replaying VisA test
  photos as the "camera", with a heatmap in the dashboard. That keeps PyTorch out of the image.
- If a category's false-alarm rate matters more than AUROC, tune the threshold quantile per line.
- Real customer images: fit a memory bank on that line's good parts. The method doesn't change.

## Consequences

- Good: honest numbers on real photos, with a reference from the papers next to each one.
- Bad: about 700 MB of PyTorch in the dev environment and CI. The VisA download is 1.9 GB.
- The pretrained weights come from torchvision (BSD-3-Clause code). They were trained on
  ImageNet, whose own terms are research-oriented. That's acceptable for a prototype, but worth a
  check before any product use.

## References

- Roth et al., "Towards Total Recall in Industrial Anomaly Detection", CVPR 2022,
  arXiv:2106.08265 (Tables S1, S2).
- Zou et al., "SPot-the-Difference Self-Supervised Pre-training for Anomaly Detection and
  Segmentation", ECCV 2022, arXiv:2207.14315 (VisA; Tables 6, 7).
- VisA data and licence: https://github.com/amazon-science/spot-diff
- MVTec AD and licence: https://www.mvtec.com/research-teaching/datasets/mvtec-ad
- PyTorch CPU wheels: https://download.pytorch.org/whl/cpu
