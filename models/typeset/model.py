"""RGB center detector with a stride-four feature pyramid for movable-type spreads."""

from __future__ import annotations

import torch
from torch import nn
from torch.nn import functional as F
from torchvision.models import ResNet18_Weights, resnet18

ROLES = ("main", "warichu", "ruby", "header", "mark")
CHARACTER = len(ROLES)
STRIDE = 4
PITCH = 22.0
TARGET_PITCH = 30.0
FORMAT = "typeset-v2"


def conv(inputs: int, outputs: int) -> nn.Sequential:
    return nn.Sequential(
        nn.Conv2d(inputs, outputs, 3, padding=1, bias=False),
        nn.BatchNorm2d(outputs),
        nn.SiLU(),
    )


class Detector(nn.Module):
    """Fuse C2 through C5 at P2. Inputs are float RGB in [0, 1]."""

    def __init__(self, *, pretrained: bool = False) -> None:
        super().__init__()
        net = resnet18(weights=ResNet18_Weights.IMAGENET1K_V1 if pretrained else None)
        self.register_buffer("mean", torch.tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1))
        self.register_buffer("std", torch.tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1))
        self.backbone = nn.ModuleList(
            [
                nn.Sequential(net.conv1, net.bn1, net.relu, net.maxpool, net.layer1),
                net.layer2,
                net.layer3,
                net.layer4,
            ]
        )
        self.lateral = nn.ModuleList(nn.Conv2d(c, 64, 1) for c in (64, 128, 256, 512))
        self.output = nn.Sequential(conv(64, 64), conv(64, 64), nn.Conv2d(64, 5 + len(ROLES), 1))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = (x - self.mean) / self.std
        levels = []
        for block, lateral in zip(self.backbone, self.lateral, strict=True):
            x = block(x)
            levels.append(lateral(x))
        pyramid = levels.pop()
        for local in reversed(levels):
            pyramid = local + F.interpolate(pyramid, size=local.shape[2:], mode="nearest")
        out = self.output(pyramid).float()
        return torch.cat([out[:, :3], F.softplus(out[:, 3:5]), out[:, 5:]], 1)
