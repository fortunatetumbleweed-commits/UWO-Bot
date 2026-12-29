#!/usr/bin/env python
"""Retrain the family classifier from the model in use, and compare the two.

The set is `data/models/family_classifier_set.npz` (gitignored, like the models): 224x224
pictures, each with its family and the run it came from. It was made on 2026-12-29 from the
original labelled pictures plus world maps, ports, dialogs and lock screens from later runs, after
the map over Arabia was taken for a port 17 times.

One run in five is held back, WHOLE: frames of one run look alike, so a split by frame would test
the model on pictures it has nearly seen.

The new model is written BESIDE the one in use. Put it in place by hand, once it is better where
it was meant to be and no worse anywhere else.

    python -m tools.finetune_family_classifier
"""
from __future__ import annotations

import hashlib
from collections import Counter
from pathlib import Path

import numpy as np
import torch
from torch import nn

from tools.train_family_classifier import _device, build_model

MODELS = Path("data/models")
SET = MODELS / "family_classifier_set.npz"
IN_USE = MODELS / "family_classifier.pt"
OUT = MODELS / "family_classifier.new.pt"

# Low, and with the batch statistics frozen: from ImageNet, or at the usual rate, the building
# screens got worse (97 of 131 right, against 118) while the maps got better.
LEARNING_RATE, EPOCHS, BATCH = 5e-5, 5, 32
TRUSTED = 0.7       # brain.perceive._FAMILY_TRUST_FLOOR


def held_back(run: str) -> bool:
    return int(hashlib.md5(run.encode()).hexdigest(), 16) % 5 == 0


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
    y = torch.tensor([classes.index(f) for f in data["families"]])
    test = torch.tensor([held_back(str(r)) for r in data["runs"]])
    train_x, train_y = x[~test], y[~test]
    print(f"training on {len(train_x)}, holding back {int(test.sum())}")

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
    torch.save({**old, "state_dict": {k: v.cpu() for k, v in model.state_dict().items()}}, OUT)
    print(f"written to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
