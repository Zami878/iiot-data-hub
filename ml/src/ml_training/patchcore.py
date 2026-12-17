"""PatchCore anomaly detection on real industrial photos, CPU only (ADR-018).

    uv run ml-patchcore visa                    # VisA circuit boards pcb1..pcb4
    uv run ml-patchcore mvtec --root data/mvtec # MVTec AD screw, metal_nut, cable, transistor

How PatchCore works (Roth et al. 2022, "Towards Total Recall in Industrial Anomaly Detection"):
1. A network pretrained on ImageNet turns every image into a grid of patch descriptors
   ("what this small region looks like"). We never train the network.
2. Fit = remember the descriptors of GOOD parts only, in a memory bank. A greedy coreset keeps
   a small, representative subset so lookups stay fast.
3. Score = for each patch of a new image, the distance to its nearest neighbour in the memory
   bank. Defects look unlike anything seen on good parts, so they are far away. The largest
   patch distance is the image's anomaly score, and the patch distances form a heatmap.

Evaluation (no peeking at the test set):
- AUROC on the official test split: the chance a random defective image scores higher than a
  random good one (1.0 perfect, 0.5 guessing). Image-level and pixel-level.
- An operating point a factory would use: the pass/fail threshold is set on held-out GOOD
  training images only (their 99th percentile score), then we count missed defects and false
  alarms on the test set.
"""

import argparse
import csv
import json
import random
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import torch
import torch.nn.functional as F  # noqa: N812 - conventional alias
import torchvision
from PIL import Image
from sklearn.metrics import roc_auc_score
from torch import Tensor, nn

ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = ROOT / "ml" / "benchmarks"

RESIZE, CROP = 256, 224
MEAN, STD = (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)  # ImageNet statistics
EMBED_DIM = 512  # descriptors are averaged down to this many numbers to save memory
PATCHES_PER_IMAGE = 196  # random patches kept per training image before the coreset
CORESET_SIZE = 10_000
THRESHOLD_QUANTILE = 0.99
SEED = 7

DATASETS = {
    "visa": ("pcb1", "pcb2", "pcb3", "pcb4"),
    "mvtec": ("screw", "metal_nut", "cable", "transistor"),
}


# ---------------------------------------------------------------- data


@dataclass(frozen=True)
class Sample:
    image: Path
    anomalous: bool
    mask: Path | None  # pixel-level ground truth for defective images


@dataclass(frozen=True)
class Split:
    train: list[Sample]  # good parts only
    test: list[Sample]


def visa_split(root: Path, category: str) -> Split:
    """VisA's official one-class split (split_csv/1cls.csv): train = good parts only."""
    train: list[Sample] = []
    test: list[Sample] = []
    with (root / "split_csv" / "1cls.csv").open() as f:
        for row in csv.DictReader(f):
            if row["object"] != category:
                continue
            anomalous = row["label"] == "anomaly"
            mask = root / row["mask"] if anomalous and row.get("mask") else None
            sample = Sample(root / row["image"], anomalous, mask)
            (train if row["split"] == "train" else test).append(sample)
    return Split(train, test)


def mvtec_split(root: Path, category: str) -> Split:
    """MVTec AD folder layout: train/good, test/<good|defect type>, ground_truth/<type>."""
    base = root / category
    train = [Sample(p, False, None) for p in sorted((base / "train" / "good").glob("*.png"))]
    test = []
    for p in sorted((base / "test").glob("*/*.png")):
        defect = p.parent.name
        mask = None
        if defect != "good":
            mask = base / "ground_truth" / defect / f"{p.stem}_mask.png"
        test.append(Sample(p, defect != "good", mask))
    return Split(train, test)


SPLITTERS: dict[str, Callable[[Path, str], Split]] = {"visa": visa_split, "mvtec": mvtec_split}


def load_image(path: Path) -> Tensor:
    """Resize the short side to 256, centre-crop 224, normalise like ImageNet: (3, 224, 224)."""
    img = Image.open(path).convert("RGB")
    img = torchvision.transforms.functional.resize(img, RESIZE)
    img = torchvision.transforms.functional.center_crop(img, CROP)
    t = torchvision.transforms.functional.to_tensor(img)
    out: Tensor = torchvision.transforms.functional.normalize(t, MEAN, STD)
    return out


def load_mask(path: Path | None) -> Tensor:
    """Ground-truth defect mask with the same resize and crop as the image: (224, 224) of 0/1."""
    if path is None:
        return torch.zeros(CROP, CROP)
    m = Image.open(path).convert("L")
    m = torchvision.transforms.functional.resize(
        m, RESIZE, interpolation=torchvision.transforms.InterpolationMode.NEAREST
    )
    m = torchvision.transforms.functional.center_crop(m, CROP)
    out: Tensor = (torchvision.transforms.functional.to_tensor(m)[0] > 0).float()
    return out


def batches(samples: list[Sample], size: int = 16) -> Iterator[tuple[list[Sample], Tensor]]:
    for i in range(0, len(samples), size):
        chunk = samples[i : i + size]
        yield chunk, torch.stack([load_image(s.image) for s in chunk])


# ---------------------------------------------------------------- model


class PatchFeatures(nn.Module):
    """Pretrained WideResNet-50 up to layer3 -> one descriptor per 8x8-pixel patch.

    layer2 sees small details, layer3 more context; both are averaged over a 3x3 neighbourhood
    (so each patch knows its surroundings), layer3 is upsampled to layer2's 28x28 grid, and
    the two are concatenated and averaged down to EMBED_DIM numbers per patch.
    Output: (batch, EMBED_DIM, 28, 28). This module is what gets exported to ONNX for serving.
    """

    def __init__(self, backbone: Any = None) -> None:  # a torchvision ResNet (untyped)
        super().__init__()
        if backbone is None:
            weights = torchvision.models.Wide_ResNet50_2_Weights.IMAGENET1K_V1
            backbone = torchvision.models.wide_resnet50_2(weights=weights)
        self.stem = nn.Sequential(
            backbone.conv1, backbone.bn1, backbone.relu, backbone.maxpool, backbone.layer1
        )
        self.layer2: nn.Module = backbone.layer2
        self.layer3: nn.Module = backbone.layer3
        self.eval()

    def forward(self, x: Tensor) -> Tensor:
        f2 = self.layer2(self.stem(x))
        f3 = self.layer3(f2)
        f2 = F.avg_pool2d(f2, 3, stride=1, padding=1)
        f3 = F.avg_pool2d(f3, 3, stride=1, padding=1)
        f3 = F.interpolate(f3, size=f2.shape[-2:], mode="bilinear", align_corners=False)
        f = torch.cat([f2, f3], dim=1)  # (b, c, h, w)
        b, c, h, w = f.shape
        # Average groups of channels down to EMBED_DIM (same as adaptive pooling over channels).
        f = f.permute(0, 2, 3, 1).reshape(b * h * w, 1, c)
        f = F.adaptive_avg_pool1d(f, EMBED_DIM)
        return f.reshape(b, h, w, EMBED_DIM).permute(0, 3, 1, 2)


def greedy_coreset(features: Tensor, size: int, seed: int = SEED) -> Tensor:
    """Pick `size` rows that cover the whole set well: repeatedly take the row farthest from
    everything picked so far. Distances use a random 128-d projection, as in the paper, which
    keeps the ranking but is much cheaper. Returns the picked row indices."""
    n = features.shape[0]
    if n <= size:
        return torch.arange(n)
    gen = torch.Generator().manual_seed(seed)
    proj = features @ torch.randn(features.shape[1], 128, generator=gen)
    picked = [int(torch.randint(n, (1,), generator=gen))]
    nearest = torch.cdist(proj, proj[picked]).squeeze(1)
    for _ in range(size - 1):
        i = int(torch.argmax(nearest))
        picked.append(i)
        nearest = torch.minimum(nearest, torch.cdist(proj, proj[i : i + 1]).squeeze(1))
    return torch.tensor(picked)


def nearest_distance(patches: Tensor, bank: Tensor, chunk: int = 4096) -> Tensor:
    """Distance from each patch to its nearest memory-bank entry, in chunks to bound memory."""
    out = [
        torch.cdist(patches[i : i + chunk], bank).min(dim=1).values
        for i in range(0, len(patches), chunk)
    ]
    return torch.cat(out)


def blur(maps: Tensor, sigma: float = 4.0) -> Tensor:
    """Gaussian smoothing of (b, h, w) heatmaps, as in the paper."""
    radius = int(3 * sigma)
    x = torch.arange(-radius, radius + 1, dtype=torch.float32)
    k = torch.exp(-(x**2) / (2 * sigma**2))
    k = k / k.sum()
    m = maps.unsqueeze(1)
    m = F.conv2d(F.pad(m, (radius, radius, 0, 0), mode="reflect"), k.view(1, 1, 1, -1))
    m = F.conv2d(F.pad(m, (0, 0, radius, radius), mode="reflect"), k.view(1, 1, -1, 1))
    return m.squeeze(1)


@dataclass
class PatchCore:
    features: PatchFeatures
    bank: Tensor  # (CORESET_SIZE, EMBED_DIM) descriptors of good parts
    threshold: float = float("nan")

    @classmethod
    def fit(cls, features: PatchFeatures, good: list[Sample], seed: int = SEED) -> PatchCore:
        gen = torch.Generator().manual_seed(seed)
        kept = []
        with torch.inference_mode():
            for _, x in batches(good):
                f = features(x).permute(0, 2, 3, 1).reshape(x.shape[0], -1, EMBED_DIM)
                for per_image in f:  # a random subset of each image's 784 patches
                    idx = torch.randperm(per_image.shape[0], generator=gen)[:PATCHES_PER_IMAGE]
                    kept.append(per_image[idx])
        pool = torch.cat(kept)
        bank = pool[greedy_coreset(pool, CORESET_SIZE, seed)].clone()
        return cls(features, bank)

    def score(self, x: Tensor) -> tuple[Tensor, Tensor]:
        """(image scores (b,), heatmaps (b, 224, 224)) for a batch of images."""
        with torch.inference_mode():
            f = self.features(x)
            b, _, h, w = f.shape
            patches = f.permute(0, 2, 3, 1).reshape(-1, EMBED_DIM)
            dist = nearest_distance(patches, self.bank).reshape(b, h, w)
            maps = F.interpolate(dist.unsqueeze(1), size=(CROP, CROP), mode="bilinear")
            maps = blur(maps.squeeze(1))
            return dist.flatten(1).max(dim=1).values, maps


# ---------------------------------------------------------------- evaluation


def pixel_auroc(maps: list[Tensor], masks: list[Tensor], seed: int = SEED) -> float:
    """Pixel AUROC over defective test images only, on a random 10 % of pixels to bound memory.

    Not the papers' definition (they include good test images, whose pixels are all negatives),
    so the reports mark it with * and compare only image AUROC with published numbers.
    """
    scores = torch.cat([m.flatten() for m in maps])
    truth = torch.cat([m.flatten() for m in masks])
    keep = torch.randperm(len(scores), generator=torch.Generator().manual_seed(seed))
    keep = keep[: len(scores) // 10]
    return float(roc_auc_score(truth[keep].numpy(), scores[keep].numpy()))


def run_category(
    dataset: str, root: Path, category: str, features: PatchFeatures
) -> dict[str, Any]:
    split = SPLITTERS[dataset](root, category)
    if not split.train or not split.test:
        raise FileNotFoundError(f"no images for {dataset}/{category} under {root}")
    good = list(split.train)
    random.Random(SEED).shuffle(good)  # noqa: S311 - reproducible split, not crypto
    n_val = max(10, len(good) // 10)
    fit_set, val_set = good[n_val:], good[:n_val]

    t0 = time.perf_counter()
    model = PatchCore.fit(features, fit_set)
    fit_s = time.perf_counter() - t0

    val_scores = torch.cat([model.score(x)[0] for _, x in batches(val_set)])
    model.threshold = float(torch.quantile(val_scores, THRESHOLD_QUANTILE))

    labels, scores, defect_maps, defect_masks = [], [], [], []
    t0 = time.perf_counter()
    for chunk, x in batches(split.test):
        s, maps = model.score(x)
        for sample, score, heat in zip(chunk, s, maps, strict=True):
            labels.append(sample.anomalous)
            scores.append(float(score))
            if sample.anomalous:
                defect_maps.append(heat)
                defect_masks.append(load_mask(sample.mask))
    per_image_ms = (time.perf_counter() - t0) / len(split.test) * 1000

    y = np.array(labels)
    s_arr = np.array(scores)
    flagged = s_arr > model.threshold
    return {
        "dataset": dataset,
        "category": category,
        "train_good": len(fit_set),
        "threshold_good": len(val_set),
        "test_good": int((~y).sum()),
        "test_defective": int(y.sum()),
        "image_auroc": round(float(roc_auc_score(y, s_arr)), 4),
        "pixel_auroc": round(pixel_auroc(defect_maps, defect_masks), 4),
        "defects_caught": round(float(flagged[y].mean()), 4),
        "false_alarms": round(float(flagged[~y].mean()), 4),
        "fit_seconds": round(fit_s, 1),
        "ms_per_image_cpu": round(per_image_ms, 1),
        "model": model,
    }


# Published references (read from the papers, 2026-11-30).
# MVTec AD: Roth et al. 2022 (arXiv:2106.08265), PatchCore-10 %, Tables S1 (image AUROC) and
# S2 (pixel AUROC), per category.
PUBLISHED_MVTEC = {
    "screw": (0.970, 0.994),
    "metal_nut": (1.000, 0.984),
    "cable": (0.994, 0.985),
    "transistor": (1.000, 0.964),
}
# VisA: Zou et al. 2022 (arXiv:2207.14315). PatchCore is reported only as the mean over all 12
# VisA categories (Table 6: image 0.924, pixel 0.984). Per circuit board, the paper gives
# PaDiM with a supervised ResNet-50 (Table 7, image AUROC), a weaker method.
PUBLISHED_VISA_PATCHCORE_MEAN = (0.924, 0.984)
PUBLISHED_VISA_PADIM = {"pcb1": 0.920, "pcb2": 0.891, "pcb3": 0.878, "pcb4": 0.985}


def published_section(dataset: str, results: list[dict[str, Any]]) -> list[str]:
    if dataset == "mvtec":
        lines = [
            "## Published PatchCore (Roth et al. 2022, PatchCore-10 %, Tables S1/S2)",
            "",
            "| Category | Ours image / pixel* AUROC | Paper image / pixel AUROC |",
            "|---|---|---|",
        ]
        for r in results:
            img, pix = PUBLISHED_MVTEC[r["category"]]
            lines.append(
                f"| {r['category']} | {r['image_auroc']:.3f} / {r['pixel_auroc']:.3f} "
                f"| {img:.3f} / {pix:.3f} |"
            )
        return [*lines, ""]
    img, pix = PUBLISHED_VISA_PATCHCORE_MEAN
    lines = [
        "## Published results (Zou et al. 2022, the VisA paper)",
        "",
        f"- PatchCore, mean over all 12 VisA categories (Table 6): image {img:.3f}, "
        f"pixel {pix:.3f}.",
        "  The paper doesn't give PatchCore per circuit board.",
        "- PaDiM (a weaker method), image AUROC per board (Table 7):",
        "",
        "| Category | Ours (PatchCore) | Paper (PaDiM) |",
        "|---|---|---|",
    ]
    for r in results:
        lines.append(
            f"| {r['category']} | {r['image_auroc']:.3f} "
            f"| {PUBLISHED_VISA_PADIM[r['category']]:.3f} |"
        )
    return [*lines, ""]


def report(dataset: str, results: list[dict[str, Any]]) -> str:
    name = {"visa": "VisA (Amazon, CC BY 4.0)", "mvtec": "MVTec AD (non-commercial)"}[dataset]
    lines = [
        f"# PatchCore on real photos: {name}",
        "",
        f"Generated by `make benchmark-{'vision' if dataset == 'visa' else 'mvtec'}` "
        "(`ml/src/ml_training/patchcore.py`); see ADR-018.",
        "WideResNet-50 features, 10,000-patch memory bank, CPU only. The pass/fail threshold is",
        "set on held-out GOOD training images (99th percentile), never on the test set.",
        "",
        "| Category | Test good / defective | Image AUROC | Pixel AUROC* | Defects caught | "
        "False alarms | Fit time | ms per image (CPU) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        lines.append(
            f"| {r['category']} | {r['test_good']} / {r['test_defective']} "
            f"| **{r['image_auroc']:.3f}** | {r['pixel_auroc']:.3f} "
            f"| {r['defects_caught']:.1%} | {r['false_alarms']:.1%} "
            f"| {r['fit_seconds']:.0f} s | {r['ms_per_image_cpu']:.0f} |"
        )
    mean_auc = np.mean([r["image_auroc"] for r in results])
    lines += [
        "",
        f"Mean image AUROC: **{mean_auc:.3f}**.",
        "",
        "- AUROC: chance a random defective image scores above a random good one (1.0 perfect).",
        "- Defects caught / false alarms: at the fixed threshold, the share of defective test",
        "  images flagged, and the share of good test images wrongly flagged.",
        "- Pixel AUROC*: computed over the defective test images only (good images are left",
        "  out). The papers compute it over all test images, so only image AUROC compares",
        "  like for like.",
        "",
        *published_section(dataset, results),
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dataset", choices=sorted(DATASETS))
    parser.add_argument("--root", type=Path, help="dataset folder (default data/<dataset>)")
    parser.add_argument("--categories", nargs="+")
    parser.add_argument("--save-model", type=Path, help="also save each category's model here")
    parser.add_argument("--report-only", action="store_true", help="rewrite README from results")
    args = parser.parse_args()
    out = OUT_DIR / f"vision-{args.dataset}"
    if args.report_only:
        saved = json.loads((out / "results.json").read_text())
        (out / "README.md").write_text(report(args.dataset, saved))
        return
    root = args.root or ROOT / "data" / args.dataset
    torch.manual_seed(SEED)
    features = PatchFeatures()
    results = []
    for category in args.categories or DATASETS[args.dataset]:
        r = run_category(args.dataset, root, category, features)
        model: PatchCore = r.pop("model")
        if args.save_model:
            save(model, args.save_model / category)
        print(json.dumps(r))
        results.append(r)
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    (out / "README.md").write_text(report(args.dataset, results))
    print(f"wrote {out / 'README.md'}")


def save(model: PatchCore, out: Path) -> None:
    """Placeholder until the serving export lands (ONNX backbone + memory bank)."""
    out.mkdir(parents=True, exist_ok=True)
    np.save(out / "memory_bank.npy", model.bank.numpy())
    (out / "threshold.json").write_text(json.dumps({"threshold": model.threshold}) + "\n")


if __name__ == "__main__":
    main()
