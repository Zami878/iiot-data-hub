"""PatchCore logic with a small untrained backbone and generated images (no downloads)."""

from pathlib import Path

import numpy as np
import torch
import torchvision
from PIL import Image

from ml_training.patchcore import (
    EMBED_DIM,
    PatchCore,
    PatchFeatures,
    Sample,
    blur,
    greedy_coreset,
    load_image,
    load_mask,
    mvtec_split,
    nearest_distance,
    visa_split,
)


def small_features() -> PatchFeatures:
    torch.manual_seed(0)
    return PatchFeatures(torchvision.models.resnet18(weights=None))


def texture(path: Path, seed: int, defect: bool = False) -> Path:
    """A noisy grey texture; a defect is a bright square in the middle."""
    rng = np.random.default_rng(seed)
    img = (128 + rng.normal(0, 10, (256, 256, 3))).clip(0, 255)
    if defect:
        img[100:156, 100:156] = 255
    Image.fromarray(img.astype(np.uint8)).save(path)
    return path


def test_features_are_one_descriptor_per_patch() -> None:
    f = small_features()(torch.zeros(2, 3, 224, 224))
    assert f.shape == (2, EMBED_DIM, 28, 28)


def test_coreset_covers_spread_out_clusters() -> None:
    gen = torch.Generator().manual_seed(1)
    centres = torch.tensor([[0.0, 0.0], [100.0, 0.0], [0.0, 100.0]])
    points = torch.cat([c + torch.randn(200, 2, generator=gen) for c in centres])
    picked = points[greedy_coreset(points, 3)]
    # Farthest-point picking lands one sample near each cluster.
    assert (torch.cdist(centres, picked).min(dim=1).values < 10).all()


def test_coreset_keeps_everything_when_small() -> None:
    assert len(greedy_coreset(torch.randn(5, 4), 10)) == 5


def test_nearest_distance_matches_brute_force() -> None:
    a, b = torch.randn(50, 8), torch.randn(30, 8)
    expected = torch.cdist(a, b).min(dim=1).values
    assert torch.allclose(nearest_distance(a, b, chunk=7), expected)


def test_blur_keeps_a_flat_map_flat() -> None:
    m = torch.full((1, 32, 32), 3.0)
    assert torch.allclose(blur(m, sigma=2), m, atol=1e-5)


def test_defect_scores_higher_than_good_and_heatmap_points_at_it(tmp_path: Path) -> None:
    good = [Sample(texture(tmp_path / f"g{i}.png", i), False, None) for i in range(6)]
    model = PatchCore.fit(small_features(), good)
    x = torch.stack(
        [
            load_image(texture(tmp_path / "ok.png", 99)),
            load_image(texture(tmp_path / "bad.png", 98, defect=True)),
        ]
    )
    scores, maps = model.score(x)
    assert scores[1] > scores[0]
    assert maps.shape == (2, 224, 224)
    peak = divmod(int(maps[1].argmax()), 224)
    assert 60 <= peak[0] <= 164 and 60 <= peak[1] <= 164  # in the centre, where the square is


def test_visa_split_reads_the_official_csv(tmp_path: Path) -> None:
    (tmp_path / "split_csv").mkdir()
    (tmp_path / "split_csv" / "1cls.csv").write_text(
        "object,split,label,image,mask\n"
        "pcb1,train,normal,pcb1/Data/Images/Normal/0.JPG,\n"
        "pcb1,test,anomaly,pcb1/Data/Images/Anomaly/1.JPG,pcb1/Data/Masks/Anomaly/1.png\n"
        "pcb2,train,normal,pcb2/Data/Images/Normal/0.JPG,\n"
    )
    split = visa_split(tmp_path, "pcb1")
    assert [s.anomalous for s in split.train] == [False]
    assert split.test[0].anomalous
    assert split.test[0].mask == tmp_path / "pcb1/Data/Masks/Anomaly/1.png"


def test_mvtec_split_reads_the_folder_layout(tmp_path: Path) -> None:
    for rel in ("screw/train/good/000.png", "screw/test/good/000.png", "screw/test/thread/001.png"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        texture(tmp_path / rel, 0)
    split = mvtec_split(tmp_path, "screw")
    assert len(split.train) == 1
    by_name = {s.image.parent.name: s for s in split.test}
    assert not by_name["good"].anomalous and by_name["good"].mask is None
    assert by_name["thread"].mask == tmp_path / "screw/ground_truth/thread/001_mask.png"


def test_mask_matches_image_crop(tmp_path: Path) -> None:
    m = np.zeros((512, 512), dtype=np.uint8)
    m[:, 256:] = 255  # right half is defective
    Image.fromarray(m).save(tmp_path / "m.png")
    mask = load_mask(tmp_path / "m.png")
    assert mask.shape == (224, 224)
    assert mask[:, :100].sum() == 0 and mask[:, 124:].min() == 1
    assert load_mask(None).sum() == 0
