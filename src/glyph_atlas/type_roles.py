"""Which of the type detector's roles the layout of a page bears out.

The detector names each box `main`, `warichu`, `ruby` or `header`. On a blurred scan it takes ruby and
running text for a split note, and along a page frame it finds ruby in the rule. A role is kept where the
boxes around it stand as that role does; any other box is left without one.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from .schema import UnitRole

# All distances are in units of the page's text size: the median longer side of its `main` boxes.
RUBY_MAX = 0.75  # the longest side of a ruby kana
RUBY_GAP = (-0.5, 0.25)  # between a ruby box and the side of the character it stands beside
RUBY_REACH = 0.75  # how far a long reading runs above or below its character
MAIN_MIN = 0.6
LINE_MIN = 0.3  # a crop cut from a transcribed line, whose box is drawn close to the ink of even a small kana
NOTE_MAX = 0.9  # on a page with split notes, a smaller crop of a transcribed line may be in one
LINE = "line"  # what stands for a detected role in a crop cut from a transcribed line
COLUMN = (0.4, 1.6)  # across and along: a box this near to running text stands in its column
# The two halves of a split note, in units of the box itself.
PAIR_ACROSS = (0.6, 1.35)
PAIR_ALONG = 0.5
PAIR_SIZE = 0.35
PAIR_NEXT = 1.8  # a box with no partner belongs to the note of the box above or below it
PAGE_HELD = 0.8  # a page whose split notes lack their other half more often than this was misread
MIN_TEXT = 12  # a page with fewer boxes of running text gives no scale


def _beside(ruby: np.ndarray, text: np.ndarray, size: float) -> np.ndarray:
    """Whether each ruby box stands at the right or left of a text box."""
    found = np.zeros(len(ruby), bool)
    middle = ruby[:, 1] + ruby[:, 3] / 2
    for i, (x, _, w, _) in enumerate(ruby):
        level = (middle[i] > text[:, 1] - RUBY_REACH * size) & (
            middle[i] < text[:, 1] + text[:, 3] + RUBY_REACH * size
        )
        right = (x - text[:, 0] - text[:, 2]) / size
        left = (text[:, 0] - x - w) / size
        near = [(gap >= RUBY_GAP[0]) & (gap <= RUBY_GAP[1]) for gap in (right, left)]
        found[i] = bool((level & (near[0] | near[1])).any())
    return found


def _paired(notes: np.ndarray) -> np.ndarray:
    """Whether each box is in a split note: beside its other half, or in a column with a box that is."""
    centre = notes[:, :2] + notes[:, 2:] / 2
    side = notes[:, 2:].max(1)
    paired = np.zeros(len(notes), bool)
    for i in range(len(notes)):
        across, along = np.abs(centre - centre[i]).T / side[i]
        paired[i] = bool(
            (
                (across > PAIR_ACROSS[0])
                & (across < PAIR_ACROSS[1])
                & (along < PAIR_ALONG)
                & (np.abs(side / side[i] - 1) < PAIR_SIZE)
            ).any()
        )
    held = paired.copy()
    for i in np.flatnonzero(~paired):
        across, along = np.abs(centre - centre[i]).T / side[i]
        held[i] = bool((paired & (across < 0.35) & (along < PAIR_NEXT)).any())
    return held


def settle(
    boxes: Sequence[tuple[float, float, float, float]], detected: Sequence[str | None]
) -> list[UnitRole | None]:
    """The role of each `(x, y, w, h)` box of a page, or None where the layout does not bear it out.

    `detected` holds the detector's role, or `LINE` for a crop cut from a transcribed line, which is running
    text where it is as large as that. A crop of neither gets no role, and counts as text a ruby may stand
    beside.
    """
    out: list[UnitRole | None] = [None] * len(boxes)
    if not boxes:
        return out
    box = np.asarray(boxes, float)
    role = np.array([r or "" for r in detected])
    side = box[:, 2:].max(1)
    main = np.flatnonzero(role == "main")
    if len(main) < MIN_TEXT:
        return out
    size = float(np.median(side[main]))
    running = box[np.isin(role, ("main", LINE))]
    for i in np.flatnonzero(role == "header"):
        across, along = np.abs(running[:, :2] + running[:, 2:] / 2 - box[i, :2] - box[i, 2:] / 2).T / size
        if not ((across < COLUMN[0]) & (along < COLUMN[1])).any():
            out[i] = UnitRole.HEADER
    for i in main[side[main] >= MAIN_MIN * size]:
        out[i] = UnitRole.MAIN
    text = box[np.isin(role, ("main", "warichu", LINE, "")) & (side >= MAIN_MIN * size)]
    ruby = np.flatnonzero((role == "ruby") & (side <= RUBY_MAX * size))
    if len(ruby):
        for i in ruby[_beside(box[ruby], text, size)]:
            out[i] = UnitRole.RUBY
    notes = np.flatnonzero(role == "warichu")
    if len(notes):
        held = _paired(box[notes])
        if held.mean() >= PAGE_HELD:
            for i in notes[held]:
                out[i] = UnitRole.WARICHU
    least = NOTE_MAX if UnitRole.WARICHU in out else LINE_MIN
    for i in np.flatnonzero((role == LINE) & (side >= least * size)):
        out[i] = UnitRole.MAIN
    return out
