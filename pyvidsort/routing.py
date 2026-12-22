"""Deterministic, clip-level routing for the two local Gemma vision models."""

import hashlib
import json
from itertools import combinations

from . import mlx_runtime

AUTO = "gemma4-auto"
FAST = "gemma4-fast"
SLOW = "gemma4"
LEGACY_POLICY = "clip-disagreement-v1"
COVERAGE_POLICY = "clip-coverage-v2"
EVIDENCE_POLICY = "clip-evidence-v3"
TERRAIN_POLICY = "clip-terrain-v4"
COMBINED_POLICY = "clip-combined-v5"
COMBINED_PROMPT = "visible-mlx-v3+v4"
RIDER_VIEW = frozenset({"bicycle", "cycling", "point of view"})
POLICY = EVIDENCE_POLICY
POLICIES = (EVIDENCE_POLICY, COMBINED_POLICY, TERRAIN_POLICY, COVERAGE_POLICY, LEGACY_POLICY)
LEGACY_REASONS = ("missing_category", "actions", "shot_type", "low_overlap")
COVERAGE_REASONS = ("sparse_context", "motion_scale_only")
REASONS = LEGACY_REASONS + COVERAGE_REASONS
GENERIC_SETTINGS = {"indoors", "outdoors"}
MOTION_ACTIONS = {
    "walking",
    "running",
    "swimming",
    "cycling",
    "flying",
    "sailing",
    "driving",
    "hiking",
    "skiing",
    "surfing",
}
SCALE_SHOTS = {"wide shot", "medium shot", "close up"}


def resolve_policy(policy):
    if policy is None:
        return POLICY
    if policy not in POLICIES:
        raise ValueError(f"Unknown auto tagging policy: {policy!r}.")
    return policy


def prompt_version(policy):
    policy = resolve_policy(policy)
    if policy == COMBINED_POLICY:
        return COMBINED_PROMPT
    if policy == TERRAIN_POLICY:
        return mlx_runtime.TERRAIN_PROMPT_VERSION
    if policy == EVIDENCE_POLICY:
        return mlx_runtime.EVIDENCE_PROMPT_VERSION
    return mlx_runtime.PROMPT_VERSION


def needs_terrain(labels):
    """Check only a final producer's frames with a route, vista or shoreline cue."""
    return bool(
        {
            "landscape",
            "coast",
            "beach",
            "lake",
            "river",
            "harbor",
            "waves",
            "bridge",
            "trail",
        }.intersection(labels)
        or ({"cycling", "outdoors", "point of view"}.issubset(labels) and "street" not in labels)
    )


def combine_frame(primary, terrain):
    """Keep the source prompt for every proposed term at this exact moment."""
    merged = {}
    for label, category in primary.items():
        if label == "landscape":
            if label in terrain and not RIDER_VIEW.issubset(primary):
                merged[label] = (category, COMBINED_PROMPT)
        else:
            merged[label] = (category, mlx_runtime.EVIDENCE_PROMPT_VERSION)
    for label in ("water", "trail"):
        if label in terrain and label not in primary:
            merged[label] = (terrain[label], mlx_runtime.TERRAIN_PROMPT_VERSION)
    return merged


def reasons(predictions, *, policy=None):
    """Explain which observable signals warrant a second opinion on this clip."""
    policy = resolve_policy(policy)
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
    clip_actions = set().union(*actions)
    if len(clip_actions) > 1 or any(words != actions[0] for words in actions):
        flags.append("actions")
    shots = terms("shot_type")
    if any(words != shots[0] for words in shots):
        flags.append("shot_type")
    if any(
        2 * len(a.keys() & b.keys()) < len(a.keys() | b.keys())
        for a, b in combinations(predictions, 2)
    ):
        flags.append("low_overlap")
    if flags or policy == LEGACY_POLICY:
        return flags

    words = set().union(*predictions)
    settings = set().union(*terms("setting"))
    if len(words) <= 5 and (clip_actions or settings <= GENERIC_SETTINGS):
        return ["sparse_context"]
    if clip_actions & MOTION_ACTIONS and shots[0] <= SCALE_SHOTS:
        return ["motion_scale_only"]
    return []


def digest(digests, *, policy=None):
    """Bind both local model identities, even when the second worker can be skipped."""
    if digests[FAST] == digests[SLOW]:
        raise ValueError("Auto tagging requires two distinct local model identities.")
    resolved = resolve_policy(policy)
    payload = [resolved, prompt_version(policy), digests[FAST], digests[SLOW]]
    if resolved == COMBINED_POLICY:
        payload.extend([mlx_runtime.EVIDENCE_PROMPT_VERSION, mlx_runtime.TERRAIN_PROMPT_VERSION])
    return hashlib.sha256(json.dumps(payload).encode()).hexdigest()
