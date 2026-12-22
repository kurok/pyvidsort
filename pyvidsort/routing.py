"""Deterministic, clip-level routing for the two local Gemma vision models."""

import hashlib
import json
from itertools import combinations

from . import mlx_runtime

AUTO = "gemma4-auto"
FAST = "gemma4-fast"
SLOW = "gemma4"
POLICY = "clip-disagreement-v1"
REASONS = ("missing_category", "actions", "shot_type", "low_overlap")


def reasons(predictions):
    """Explain which observable signals warrant a second opinion on this clip."""
    if not predictions:
        raise ValueError("Tag routing requires at least one frame.")

    def terms(category):
        return [
            {word for word, group in frame.items() if group == category} for frame in predictions
        ]

    flags = []
    if any(not {"subjects", "setting", "shot_type"}.issubset(p.values()) for p in predictions):
        flags.append("missing_category")
    actions = terms("actions")
    if len(set().union(*actions)) > 1 or any(words != actions[0] for words in actions):
        flags.append("actions")
    shots = terms("shot_type")
    if any(words != shots[0] for words in shots):
        flags.append("shot_type")
    if any(
        2 * len(a.keys() & b.keys()) < len(a.keys() | b.keys())
        for a, b in combinations(predictions, 2)
    ):
        flags.append("low_overlap")
    return flags


def digest(digests):
    """Bind both local model identities, even when the second worker can be skipped."""
    if digests[FAST] == digests[SLOW]:
        raise ValueError("Auto tagging requires two distinct local model identities.")
    payload = [POLICY, mlx_runtime.PROMPT_VERSION, digests[FAST], digests[SLOW]]
    return hashlib.sha256(json.dumps(payload).encode()).hexdigest()
