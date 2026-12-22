import hashlib
import unittest
from unittest.mock import patch

from pyvidsort import local_model, mlx_runtime, routing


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
        self.assertEqual(actual, ["actions", "shot_type"])
        self.assertEqual(routing.reasons([first, self.frame]), ["actions"])
        self.assertEqual(routing.reasons([dict(first, swimming="actions")]), ["actions"])

    def test_compare_all_frame_pairs_and_use_strict_half_threshold(self):
        base = dict(self.frame, water="subjects")
        other = dict(self.frame, sky="subjects", tree="subjects")
        self.assertEqual(routing.reasons([base, other]), [])
        distant = dict(other, bird="subjects")
        self.assertEqual(routing.reasons([base, self.frame, distant]), ["low_overlap"])

    def test_sparse_active_clip_counts_distinct_words_across_frames(self):
        five = dict(self.frame, sitting="actions", water="subjects")
        other_five = dict(self.frame, sitting="actions", sky="subjects")
        for frames in ([five], [five] * 2, [five] * 3):
            self.assertEqual(routing.reasons(frames), ["sparse_context"])
        self.assertEqual(routing.reasons([five, five, other_five]), [])

    def test_sparse_generic_setting_without_action(self):
        indoors = {"person": "subjects", "indoors": "setting", "medium shot": "shot_type"}
        generic = dict(indoors, outdoors="setting", crowd="subjects")
        self.assertEqual(routing.reasons([indoors, generic]), ["sparse_context"])
        self.assertEqual(routing.reasons([indoors, dict(indoors, garden="setting")]), [])
        self.assertEqual(routing.reasons([dict(generic, boat="subjects")]), [])

    def test_motion_requires_only_scale_terms(self):
        detailed = dict(self.frame, sky="subjects", water="subjects")
        verbs = (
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
        )
        for verb in verbs:
            with self.subTest(verb=verb):
                active = {**detailed, verb: "actions"}
                self.assertEqual(routing.reasons([active, active]), ["motion_scale_only"])
                self.assertEqual(
                    routing.reasons([dict(active, **{"point of view": "shot_type"})]), []
                )
        scales = dict(
            detailed,
            walking="actions",
            **{"medium shot": "shot_type", "close up": "shot_type"},
        )
        self.assertEqual(routing.reasons([scales]), ["motion_scale_only"])
        self.assertEqual(routing.reasons([dict(detailed, sitting="actions")]), [])

    def test_sparse_context_takes_priority_over_motion_scale(self):
        self.assertEqual(routing.reasons([dict(self.frame, sailing="actions")]), ["sparse_context"])

    def test_legacy_reason_takes_priority_over_coverage(self):
        active = dict(self.frame, sailing="actions")
        self.assertEqual(routing.reasons([active, dict(active, aerial="shot_type")]), ["shot_type"])

    def test_explicit_legacy_policy_only_routes_original_signals(self):
        sparse = dict(self.frame, sailing="actions")
        motion = dict(sparse, sky="subjects", water="subjects")
        self.assertEqual(routing.reasons([sparse], policy=routing.LEGACY_POLICY), [])
        self.assertEqual(routing.reasons([motion], policy=routing.LEGACY_POLICY), [])
        disagreement = [sparse, dict(sparse, swimming="actions", aerial="shot_type")]
        self.assertEqual(
            routing.reasons(disagreement, policy=routing.LEGACY_POLICY), ["actions", "shot_type"]
        )
        self.assertEqual(routing.reasons([sparse], policy=routing.POLICY), ["sparse_context"])

    def test_unknown_policy_cannot_route_frames(self):
        with self.assertRaisesRegex(ValueError, "Unknown auto tagging policy"):
            routing.reasons([self.frame], policy="unknown")

    def test_legacy_fingerprint_preserves_the_archived_recipe(self):
        ids = {routing.FAST: "a" * 64, routing.SLOW: "b" * 64}
        with patch.object(routing.mlx_runtime, "PROMPT_VERSION", "visible-mlx-v2"):
            legacy = routing.digest(ids, policy="clip-disagreement-v1")
            self.assertEqual(
                legacy,
                "403ddc71282261ac53eef2004f74e65e933c7da028756ae82c21ce5ec78bcb7b",
            )
            self.assertNotEqual(legacy, routing.digest(ids))
            self.assertEqual(
                routing.digest(ids, policy="clip-coverage-v2"),
                "b08edb6079256f68198076b40a5d34ef54589aec0800ff28487f45b2fc9fc069",
            )
        with self.assertRaises(ValueError):
            routing.digest(ids, policy="unknown")
        with self.assertRaises(ValueError):
            routing.digest(dict.fromkeys(ids, "a" * 64), policy="clip-disagreement-v1")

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
        for policy, version in (
            ("clip-evidence-v3", "EVIDENCE_PROMPT_VERSION"),
            ("clip-terrain-v4", "TERRAIN_PROMPT_VERSION"),
        ):
            original = routing.digest(ids, policy=policy)
            with self.subTest(policy=policy), patch.object(mlx_runtime, version, "future"):
                self.assertNotEqual(routing.digest(ids, policy=policy), original)
        with patch.object(mlx_runtime, "PROMPT_VERSION", "future"):
            self.assertEqual(value, routing.digest(ids))

    def test_evidence_policy_preserves_coverage_rules_with_a_distinct_prompt(self):
        ids = {routing.FAST: "a" * 64, routing.SLOW: "b" * 64}
        self.assertEqual(routing.resolve_policy(None), "clip-evidence-v3")
        self.assertEqual(routing.prompt_version("clip-evidence-v3"), "visible-mlx-v3")
        self.assertEqual(
            routing.digest(ids, policy="clip-evidence-v3"),
            "515cb859125d60e52af5df5e54169907905dd999c9bb72a2f35169a5a1af9514",
        )
        for policy in ("clip-coverage-v2", "clip-disagreement-v1"):
            self.assertEqual(routing.prompt_version(policy), "visible-mlx-v2")
        for frames in ([self.frame], [dict(self.frame, sailing="actions")], [self.frame, {}]):
            self.assertEqual(
                routing.reasons(frames, policy="clip-evidence-v3"),
                routing.reasons(frames, policy="clip-coverage-v2"),
            )
        with self.assertRaises(ValueError):
            routing.prompt_version("typo")

    def test_terrain_prompt_keeps_coverage_and_has_a_distinct_identity(self):
        policy = "clip-terrain-v4"
        self.assertEqual(routing.prompt_version(policy), "visible-mlx-v4")
        self.assertEqual(
            routing.digest({routing.FAST: "a" * 64, routing.SLOW: "b" * 64}, policy=policy),
            "11e2e14f85c3610621cf97bc6a4d3e5cc92e5a6a391aa35c0aec4f50ec1b4504",
        )
        text = mlx_runtime.prompt_text("visible-mlx-v4")
        self.assertTrue(text.startswith(mlx_runtime.PROMPT))
        instructions = text[len(mlx_runtime.PROMPT) :].casefold()
        for term in ("water", "trail", "landscape"):
            self.assertIn(term, instructions)
        for frames in ([self.frame], [self.frame, {}], [dict(self.frame, sailing="actions")]):
            self.assertEqual(
                routing.reasons(frames, policy=policy),
                routing.reasons(frames, policy="clip-evidence-v3"),
            )

    def test_prompt_lookup_preserves_schema_and_rejects_unknown_versions(self):
        self.assertEqual(mlx_runtime.prompt_text("visible-mlx-v2"), mlx_runtime.PROMPT)
        text = mlx_runtime.prompt_text("visible-mlx-v3")
        self.assertNotEqual(text, mlx_runtime.PROMPT)
        self.assertIn(local_model.PROMPT, text)
        for terms in local_model.VOCAB.values():
            for term in terms:
                self.assertIn(f'"{term}"', text)
        with self.assertRaises(ValueError):
            mlx_runtime.prompt_text("unknown")

    def test_published_prompt_versions_still_mean_the_same_instructions(self):
        # Reusing a version for different text would silently reuse old predictions.
        for version, checksum in (
            ("visible-mlx-v2", "33dd104419b867a21d99d355fa05548b28c7deecf4d00b1218c178597c081fc5"),
            ("visible-mlx-v3", "302701974066f58c93c5b14711a20261af0c7744308b3a2b4e4e9cde0f9227cb"),
            ("visible-mlx-v4", "21179aac40032e40dcb4c74f25a763918d36c81879af59387e5910879b7ae76a"),
        ):
            with self.subTest(version=version):
                text = mlx_runtime.prompt_text(version)
                self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), checksum)
