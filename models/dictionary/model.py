"""Center and role network shared by training and prediction."""

import torch
from torch import nn
from torch.nn import functional as F

from .dataset import ROLES

STRIDE = 4


def conv(inputs, outputs, stride=1):
    return nn.Sequential(
        nn.Conv2d(inputs, outputs, 3, stride, padding=1, bias=False), nn.BatchNorm2d(outputs), nn.SiLU()
    )


class Detector(nn.Module):
    """Per cell: center score, offset, size, role logits."""

    def __init__(self):
        super().__init__()
        self.encoder = nn.Sequential(
            conv(1, 16, 2), conv(16, 24), conv(24, 32, 2), conv(32, 48), conv(48, 48)
        )
        self.context = nn.Sequential(conv(48, 64, 2), conv(64, 64), conv(64, 64), conv(64, 48))
        self.output = nn.Sequential(conv(96, 64), conv(64, 48), nn.Conv2d(48, 5 + len(ROLES), 1))

    def forward(self, x):
        local = self.encoder(x)
        wide = F.interpolate(self.context(local), size=local.shape[2:], mode="nearest")
        out = self.output(torch.cat([local, wide], 1)).float()
        return torch.cat([out[:, :3], F.softplus(out[:, 3:5]), out[:, 5:]], 1)
