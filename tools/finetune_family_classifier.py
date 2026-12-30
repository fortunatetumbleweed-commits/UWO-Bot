#!/usr/bin/env python
"""Retrain the family classifier from the model in use, and compare the two.

The set is `data/models/family_classifier_set.npz` (gitignored, like the models): 224x224
pictures, each with its family and the run it came from. It was made on 2026-12-29 from the
original labelled pictures plus world maps, ports, dialogs and lock screens from later runs, after
the map over Arabia was taken for a port 17 times.

One run in five is held back, WHOLE: frames of one run look alike, so a split by frame would test
the model on pictures it has nearly seen.

The new model is written BESIDE the one in use. Put it in place by hand, once it is better where
it was meant to be and no worse anywhere else (`tools.measure_family_classifier` measures both).

`data/reference/family_added.jsonl` names more pictures, from the recorded runs: the screens the model
in use gets wrong. The checkpoint's `trained_on` lists every run a picture came from, and `started_from`
the model it began as. `data/reference/family_set_fixes.jsonl` puts right labels in the set itself, by
picture number: the "City / Entering" screen and the arrival card are no port.

    python -m tools.finetune_family_classifier
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from torch import nn

from tools.frame_index import HERE, checkouts, held_back
from tools.train_family_classifier import _device, build_model

MODELS = Path("data/models")
SET = MODELS / "family_classifier_set.npz"
ADDED = HERE / "data/reference/family_added.jsonl"
FIXES = HERE / "data/reference/family_set_fixes.jsonl"
IN_USE = MODELS / "family_classifier.pt"
OUT = MODELS / "family_classifier.new.pt"

# Low, and with the batch statistics frozen: from ImageNet, or at the usual rate, the building
# screens got worse (97 of 131 right, against 118) while the maps got better.
LEARNING_RATE, EPOCHS, BATCH = 5e-5, 5, 32
TRUSTED = 0.7       # brain.perceive._FAMILY_TRUST_FLOOR


def corrected(families: np.ndarray) -> list[str]:
    """The set's families, with the labels found to be wrong put right."""
    families = [str(f) for f in families]
    for fix in map(json.loads, FIXES.open()):
        for i in fix["pictures"]:
            if families[i] != fix["was"]:
                raise SystemExit(f"picture {i} is {families[i]}, not {fix['was']}: this is another set")
            families[i] = fix["family"]
    return families


def added() -> tuple[np.ndarray, list[str], list[str]]:
    """(pictures, families, runs) of the added frames, sized as the bot sizes them."""
    pictures, families, runs = [], [], []
    roots = checkouts()
    for line in ADDED.open():
        a = json.loads(line)
        if held_back(a["run"]):
            raise SystemExit(f"{a['run']} is kept for testing")
        folder = next(d for d in (r / "data/sessions" / a["run"] for r in roots) if d.is_dir())
        for name in a["frames"]:
            pictures.append(np.asarray(Image.open(folder / name).convert("RGB")
                                       .resize((224, 224), Image.BILINEAR)))
            families.append(a["family"])
            runs.append(a["run"])
    return np.stack(pictures), families, runs


def _load(checkpoint: dict, device: str) -> nn.Module:
    model = build_model()
    model.classifier[-1] = nn.Linear(model.classifier[-1].in_features, len(checkpoint["classes"]))
    model.load_state_dict(checkpoint["state_dict"])
    return model.to(device)


def _normalise(x: torch.Tensor) -> torch.Tensor:
    mean = torch.tensor([.485, .456, .406], device=x.device).view(1, 3, 1, 1)
    std = torch.tensor([.229, .224, .225], device=x.device).view(1, 3, 1, 1)
    return (x - mean) / std


def _jitter(x: torch.Tensor) -> torch.Tensor:
    """Brightness and contrast, for the hours of the day."""
    by = lambda: torch.rand(len(x), 1, 1, 1, device=x.device) * .4 + .8
    x = (x * by()).clamp(0, 1)
    mean = x.mean((1, 2, 3), keepdim=True)
    return ((x - mean) * by() + mean).clamp(0, 1)


def _report(name: str, model: nn.Module, x: torch.Tensor, y: torch.Tensor, classes, device) -> None:
    model.train(False)
    with torch.no_grad():
        p = torch.cat([torch.softmax(model(_normalise(x[i:i + 64].to(device).float() / 255)), 1).cpu()
                       for i in range(0, len(x), 64)])
    right = p.argmax(1) == y
    n, ok = Counter(y.tolist()), Counter(y[right].tolist())
    print(f"{name}: " + ", ".join(f"{classes[c]} {ok[c]}/{n[c]}" for c in sorted(n))
          + f", wrong and trusted {int((~right & (p.max(1)[0] >= TRUSTED)).sum())}")


def main() -> int:
    data = np.load(SET)
    old = torch.load(IN_USE, map_location="cpu", weights_only=False)
    classes, device = old["classes"], _device()
    x = torch.from_numpy(data["images"]).permute(0, 3, 1, 2).contiguous()
    y = torch.tensor([classes.index(f) for f in corrected(data["families"])])
    test = torch.tensor([held_back(str(r)) for r in data["runs"]])
    more, families, runs = added()
    train_x = torch.cat([x[~test], torch.from_numpy(more).permute(0, 3, 1, 2)])
    train_y = torch.cat([y[~test], torch.tensor([classes.index(f) for f in families])])
    trained_on = sorted({str(r) for r in data["runs"] if not held_back(str(r))} | set(runs))
    print(f"training on {len(train_x)} from {len(trained_on)} runs, holding back {int(test.sum())}")

    torch.manual_seed(1)
    model = _load(old, device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=LEARNING_RATE)
    criterion = nn.CrossEntropyLoss()
    for _ in range(EPOCHS):
        model.train(True)
        for m in model.modules():
            if isinstance(m, nn.BatchNorm2d):
                m.eval()
        for batch in torch.randperm(len(train_x)).split(BATCH):
            images = _jitter(train_x[batch].to(device).float() / 255)
            loss = criterion(model(_normalise(images)), train_y[batch].to(device))
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()

    _report("in use", _load(old, device), x[test], y[test], classes, device)
    _report("new   ", model, x[test], y[test], classes, device)
    torch.save({**old, "state_dict": {k: v.cpu() for k, v in model.state_dict().items()},
                "trained_on": trained_on, "saved_at": datetime.now().isoformat(timespec="seconds"),
                "started_from": {k: old.get(k) for k in ("saved_at", "trained_on")}}, OUT)
    print(f"written to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
