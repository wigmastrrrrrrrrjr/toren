"""Constraint-based layout helpers shared by widgets and the HTML/CSS engine."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Size:
    width: int = 0
    height: int = 0

    def clamp(self, min_w: int = 0, max_w: int | None = None) -> "Size":
        w = max(min_w, self.width)
        if max_w is not None:
            w = min(w, max_w)
        return Size(max(0, w), max(0, self.height))

    def __add__(self, other: "Size") -> "Size":
        return Size(self.width + other.width, self.height + other.height)


@dataclass(frozen=True, slots=True)
class Constraints:
    """Available space handed down the layout tree."""

    max_width: int
    max_height: int | None = None
    min_width: int = 0

    @property
    def width(self) -> int:
        return max(self.min_width, self.max_width)

    def loosen(self) -> "Constraints":
        return Constraints(max(0, self.max_width), self.max_height, 0)


def clamp_int(value: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, value))


def flex_sizes(
    available: int,
    items: list[int],
    *,
    grow: list[float] | None = None,
    shrink: list[float] | None = None,
    gap: int = 0,
    min_sizes: list[int] | None = None,
) -> list[int]:
    """Distribute *available* cells among items like CSS flexbox.

    ``items`` are the base (hypothetical main) sizes. ``grow`` weights absorb
    positive free space, ``shrink`` weights absorb negative free space. The
    returned sizes never go below ``min_sizes`` and always sum to at most the
    available space (unless minimums force it).
    """
    count = len(items)
    if count == 0:
        return []
    available = max(0, available)
    fills = gap * (count - 1)
    grow = list(grow) if grow is not None else [0.0] * count
    shrink = list(shrink) if shrink is not None else [1.0] * count
    floors = (
        [max(0, int(v)) for v in min_sizes]
        if min_sizes is not None
        else [0] * count
    )
    sizes = [max(floors[i], max(0, int(items[i]))) for i in range(count)]
    total = sum(sizes) + fills
    free = available - total

    if free > 0:
        weights = [max(0.0, float(w)) for w in grow]
        total_weight = sum(weights)
        if total_weight > 0:
            remaining = free
            for index in sorted(
                range(count), key=lambda i: weights[i], reverse=True
            ):
                if weights[index] <= 0:
                    continue
                share = int(free * weights[index] / total_weight)
                share = min(share, remaining)
                sizes[index] += share
                remaining -= share
            if remaining > 0:
                order = [i for i in range(count) if weights[i] > 0]
                if order:
                    sizes[order[0]] += remaining
    elif free < 0:
        overflow = -free
        weights = [max(0.0, float(w)) for w in shrink]
        # Only items above their floor can give back space.
        eligible = [i for i in range(count) if sizes[i] > floors[i]]
        while overflow > 0 and eligible:
            total_weight = sum(weights[i] for i in eligible) or float(len(eligible))
            progress = 0
            next_eligible: list[int] = []
            for i in eligible:
                weight = weights[i] if sum(weights[i] for i in eligible) else 1.0
                cut = max(1, int(overflow * weight / total_weight))
                room = sizes[i] - floors[i]
                cut = min(cut, room)
                sizes[i] -= cut
                progress += cut
                if sizes[i] > floors[i]:
                    next_eligible.append(i)
            if progress == 0:
                break
            overflow -= progress
            eligible = next_eligible
    return sizes


def split_axis(
    total: int,
    weights: list[float],
    *,
    gap: int = 0,
    min_sizes: list[int] | None = None,
) -> list[int]:
    """Split *total* cells along an axis by flex weights."""
    available = max(0, total - gap * max(0, len(weights) - 1))
    return flex_sizes(
        available,
        [0] * len(weights),
        grow=weights,
        gap=gap,
        min_sizes=min_sizes,
    )


def align_offset(container: int, item: int, align: str = "start") -> int:
    """Offset of an item inside a container for start/center/end alignment."""
    if item >= container:
        return 0
    gap = container - item
    if align in ("center", "centre"):
        return gap // 2
    if align == "end":
        return gap
    return 0


def distribute_gaps(total_free: int, count: int, mode: str = "start") -> tuple[int, int]:
    """Return (leading, between) spacing for justify-content values."""
    if count <= 0:
        return (0, 0)
    free = max(0, total_free)
    if mode == "center":
        return (free // 2, 0)
    if mode == "end":
        return (free, 0)
    if mode == "space-between" and count > 1:
        return (0, free // (count - 1))
    if mode == "space-around":
        each = free // (count * 2)
        return (each, each * 2)
    if mode == "space-evenly":
        each = free // (count + 1)
        return (each, each)
    return (0, 0)


__all__ = [
    "Size",
    "Constraints",
    "clamp_int",
    "flex_sizes",
    "split_axis",
    "align_offset",
    "distribute_gaps",
]
