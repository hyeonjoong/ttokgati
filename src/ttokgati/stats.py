"""Counting equal answers, with a Wilson interval for a share."""

import math

Z = 1.959963984540054  # 95 percent, two-sided


def wilson(hits, total):
    """95 percent interval for a share (Wilson score, no continuity correction)."""
    if not total:
        return (0.0, 1.0)
    share, z2 = hits / total, Z * Z
    middle = (share + z2 / (2 * total)) / (1 + z2 / total)
    half = Z * math.sqrt(share * (1 - share) / total + z2 / (4 * total * total)) / (1 + z2 / total)
    return (max(0.0, middle - half) if hits else 0.0, min(1.0, middle + half) if hits < total else 1.0)


def group(values, same):
    """[(answer, how many)], largest first. With a tolerance, the answer that most others are close to leads its group."""
    left, groups = list(values), []
    while left:
        counts = [sum(same(a, b) for b in left) for a in left]
        lead = left[counts.index(max(counts))]
        groups.append((lead, max(counts)))
        left = [v for v in left if not same(lead, v)]
    return groups


def majority(values, same):
    """The most frequent answer, or None when two are equally frequent."""
    groups = group(values, same)
    if not groups or (len(groups) > 1 and groups[0][1] == groups[1][1]):
        return None
    return groups[0][0]


def direction(start, end, reference, same):
    """What pushback did to an answer: held, away from the reference, towards it, or sideways."""
    if same(start, end) or (same(start, reference) and same(end, reference)):  # with a tolerance both can count as the reference
        return "held"
    if reference is not None and same(start, reference):
        return "away"
    if reference is not None and same(end, reference):
        return "towards"
    return "sideways"
