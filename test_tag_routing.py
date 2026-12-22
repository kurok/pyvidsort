import unittest
from unittest.mock import patch

from pyvidsort import routing


class TagRoutingTests(unittest.TestCase):
    def setUp(self):
        self.frame = {"boat": "subjects", "coast": "setting", "wide shot": "shot_type"}

    def test_stable_frames_and_scenes_without_actions_stay_on_fast(self):
        frame = dict(self.frame, water="subjects")
        for frames in ([self.frame], [frame, self.frame], [frame] * 3):
            self.assertEqual(routing.reasons(frames), [])

    def test_missing_evidence_is_not_a_confident_result(self):
        for words in ({}, *(dict(self.frame, **{term: "actions"}) for term in self.frame)):
            self.assertIn("missing_category", routing.reasons([words]))
        with self.assertRaises(ValueError):
            routing.reasons([])

    def test_action_and_view_changes_are_order_independent(self):
        first = dict(self.frame, sailing="actions")
        second = dict(first, swimming="actions", aerial="shot_type")
        third = dict(self.frame, swimming="actions")
        actual = routing.reasons([first, second, third])
        self.assertEqual(actual, routing.reasons([third, second, first]))
        self.assertIn("actions", actual)
        self.assertIn("shot_type", actual)
        self.assertEqual(routing.reasons([first, self.frame]), ["actions"])
        self.assertEqual(routing.reasons([dict(first, swimming="actions")]), ["actions"])

    def test_compare_all_frame_pairs_and_use_strict_half_threshold(self):
        base = dict(self.frame, water="subjects")
        other = dict(self.frame, sky="subjects", tree="subjects")
        self.assertEqual(routing.reasons([base, other]), [])
        distant = dict(other, bird="subjects")
        self.assertEqual(routing.reasons([base, self.frame, distant]), ["low_overlap"])

    def test_fingerprint_binds_both_identities_prompt_and_policy(self):
        ids = {routing.FAST: "a" * 64, routing.SLOW: "b" * 64}
        with self.assertRaises(ValueError):
            routing.digest(dict.fromkeys(ids, "a" * 64))
        value = routing.digest(ids)
        self.assertRegex(value, "^[0-9a-f]{64}$")
        self.assertEqual(value, routing.digest(dict(reversed(list(ids.items())))))
        for model in ids:
            self.assertNotEqual(value, routing.digest({**ids, model: "c" * 64}))
        with patch.object(routing, "POLICY", "next"):
            self.assertNotEqual(value, routing.digest(ids))
        with patch.object(routing.mlx_runtime, "PROMPT_VERSION", "future"):
            self.assertNotEqual(value, routing.digest(ids))
