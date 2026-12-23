"""Exercise the read-only roadmap checker with synthetic GitHub exports."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

CHECKER = Path(__file__).parents[1] / "tools" / "check_roadmap.py"
MILESTONE = "### [M1 · Synthetic](https://github.com/kurok/pyvidsort/milestone/1)"
CRITERIA = "### Acceptance criteria"


def issue(
    number,
    state="CLOSED",
    body=f"{CRITERIA}\n- [x] synthetic",
    milestone=1,
    reason=None,
):
    return {
        "number": number,
        "state": state,
        "stateReason": reason or ("COMPLETED" if state == "CLOSED" else ""),
        "body": body,
        "milestone": {"number": milestone} if milestone is not None else None,
    }


def tracker(rows, state="OPEN", reason=None):
    return issue(1, state, f"{MILESTONE}\n{rows}", None, reason)


def check(snapshot):
    return subprocess.run(
        [sys.executable, "-B", str(CHECKER)],
        input=snapshot if isinstance(snapshot, str) else json.dumps(snapshot),
        capture_output=True,
        text=True,
        check=False,
    )


class RoadmapTests(unittest.TestCase):
    def test_open_work_is_consistent_and_only_criteria_are_counted(self):
        result = check(
            [
                issue(
                    2,
                    "OPEN",
                    "### Questions for a real-footage trial\n"
                    "- [ ] synthetic\n- [X] synthetic\n"
                    "```md\n- [ ] example\n```\n"
                    "### Other section\n- [ ] unrelated\n",
                ),
                tracker("- [ ] #2\n- [x] #3\n### Notes\n- [ ] #4"),
                issue(3),
            ]
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn("Tracked issues: 2 (1 complete)", result.stdout)
        self.assertIn("Acceptance criteria: 2/3 checked", result.stdout)
        self.assertIn("#2: 1 unchecked", result.stdout)
        self.assertNotIn("synthetic", result.stdout)
        self.assertNotIn("#4", result.stdout)

    def test_counts_unreferenced_issues_without_milestones(self):
        result = check(
            [
                tracker("- [x] #2", state="CLOSED"),
                issue(2),
                issue(3, state="OPEN", body="hidden", milestone=None),
                issue(4, body="hidden", milestone=None),
            ]
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn("Tracked issues: 1 (1 complete)", result.stdout)
        self.assertIn("Untracked issues without a milestone: 2", result.stdout)
        self.assertIn("Acceptance criteria: 1/1 checked", result.stdout)
        self.assertNotIn("#3", result.stdout)
        self.assertNotIn("#4", result.stdout)
        self.assertNotIn("hidden", result.stdout)

    def test_rejects_tracked_issue_without_a_milestone(self):
        result = check([tracker("- [x] #2"), issue(2, milestone=None)])
        self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
        self.assertIn("#2 has a different milestone", result.stdout)

    def test_reports_roster_discrepancies_without_reproducing_input(self):
        result = check(
            [
                tracker("- [ ] #2\n- [x] #3\n- [x] #8\n- [x] #8"),
                issue(2, body=f"{CRITERIA}\n- [ ] hidden", milestone=2),
                issue(3, "OPEN", f"{CRITERIA}\n- [ ] hidden"),
                issue(4),
            ]
        )
        self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
        for diagnostic in (
            "duplicate reference #8",
            "missing issue #8",
            "untracked issue #4",
            "#2 has a different milestone",
            "closed issue #2 has unchecked criteria",
            "tracker mark for #2 disagrees with issue state",
            "tracker mark for #3 disagrees with issue state",
            "tracker marks #3 complete with unchecked criteria",
        ):
            self.assertIn(diagnostic, result.stdout)
        self.assertNotIn("hidden", result.stdout)
        self.assertNotIn("Synthetic", result.stdout)

    def test_missing_criteria_do_not_count_as_complete(self):
        result = check([tracker("- [x] #2"), issue(2, body="### Notes\n- [x] hidden")])
        self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
        self.assertIn("#2 has no acceptance checklist", result.stdout)
        self.assertIn("Tracked issues: 1 (0 complete)", result.stdout)

    def test_closed_tracker_cannot_have_open_children(self):
        result = check([tracker("- [ ] #2", state="CLOSED"), issue(2, state="OPEN")])
        self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
        self.assertIn("closed tracker #1 has open issues", result.stdout)

    def test_not_planned_issue_keeps_its_unchecked_criteria(self):
        body = f"{CRITERIA}\n- [x] synthetic\n- [ ] synthetic"
        for state, reason in (("OPEN", None), ("CLOSED", "NOT_PLANNED")):
            with self.subTest(tracker=state):
                result = check(
                    [
                        tracker("- [ ] #2\n- [x] #3", state, reason),
                        issue(2, body=body, reason="NOT_PLANNED"),
                        issue(3),
                    ]
                )
                self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
                self.assertIn("Tracked issues: 2 (1 complete)", result.stdout)
                self.assertIn("Acceptance criteria: 2/3 checked", result.stdout)
                self.assertIn("Closed without verification #2: 1 unchecked", result.stdout)
                self.assertNotIn("Open issue", result.stdout)

    def test_not_planned_issue_cannot_be_marked_complete(self):
        unchecked = f"{CRITERIA}\n- [ ] synthetic"
        for mark, body, diagnostics in (
            (
                "x",
                unchecked,
                (
                    "tracker mark for #2 disagrees with issue state",
                    "tracker marks #2 complete with unchecked criteria",
                ),
            ),
            (
                " ",
                f"{CRITERIA}\n- [x] synthetic",
                ("#2 is closed as not planned with every criterion checked",),
            ),
            (" ", "### Notes", ("#2 has no acceptance checklist",)),
        ):
            with self.subTest(mark=mark, body=body):
                result = check(
                    [tracker(f"- [{mark}] #2"), issue(2, body=body, reason="NOT_PLANNED")]
                )
                self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
                self.assertIn("Tracked issues: 1 (0 complete)", result.stdout)
                self.assertEqual(result.stdout.count("Inconsistency:"), len(diagnostics))
                for diagnostic in diagnostics:
                    self.assertIn(f"Inconsistency: {diagnostic}", result.stdout)

    def test_not_planned_issue_keeps_the_other_rules(self):
        malformed = f"{CRITERIA}\n- [x] synthetic\n- [?] synthetic"
        unchecked = f"{CRITERIA}\n- [ ] synthetic"
        for child, diagnostic in (
            (issue(2, body=malformed, reason="NOT_PLANNED"), "#2 has a malformed"),
            (issue(2, body=unchecked, milestone=2, reason="NOT_PLANNED"), "#2 has a different"),
        ):
            with self.subTest(diagnostic=diagnostic):
                result = check([tracker("- [ ] #2"), child])
                self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
                self.assertIn(f"Inconsistency: {diagnostic}", result.stdout)
                self.assertNotIn("every criterion checked", result.stdout)

    def test_completed_tracker_cannot_have_unverified_children(self):
        child = issue(2, body=f"{CRITERIA}\n- [ ] synthetic", reason="NOT_PLANNED")
        result = check([tracker("- [ ] #2", state="CLOSED"), child])
        self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
        self.assertIn("completed tracker #1 has unverified issues", result.stdout)

    def test_only_not_planned_excuses_unchecked_criteria(self):
        body = f"{CRITERIA}\n- [ ] synthetic"
        for reason in ("COMPLETED", "DUPLICATE"):
            with self.subTest(reason=reason):
                result = check([tracker("- [ ] #2"), issue(2, body=body, reason=reason)])
                self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
                self.assertIn("closed issue #2 has unchecked criteria", result.stdout)
                self.assertNotIn("without verification", result.stdout)

    def test_reopened_issue_is_open_work(self):
        body = f"{CRITERIA}\n- [ ] synthetic"
        for reason in ("REOPENED", "", None):
            with self.subTest(reason=reason):
                child = {**issue(2, "OPEN", body), "stateReason": reason}
                result = check([tracker("- [ ] #2"), child])
                self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
                self.assertIn("Open issue #2: 1 unchecked", result.stdout)

    def test_reports_invalid_criterion_marker_next_to_valid_markers(self):
        for marker in ("[?]", "[  ]", "[xx]", "[x", "["):
            with self.subTest(marker=marker):
                body = f"{CRITERIA}\n- [x] synthetic\n- {marker} hidden"
                result = check([tracker("- [x] #2"), issue(2, body=body)])
                self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
                self.assertIn("#2 has a malformed acceptance criterion", result.stdout)
                self.assertNotIn("hidden", result.stdout)

    def test_markdown_links_inside_sections_are_not_checkboxes(self):
        links = "- [x](https://example.com)\n- [more][ref]\n\n[ref]: https://example.com"
        result = check(
            [
                tracker(f"- [x] #2\n{links}"),
                issue(2, body=f"{CRITERIA}\n- [x] synthetic\n{links}"),
            ]
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn("Acceptance criteria: 1/1 checked", result.stdout)

    def test_rejects_invalid_or_incomplete_input_without_echoing_it(self):
        for snapshot in (
            '["hidden"',
            json.dumps([tracker("- [x] #2"), issue(2)]).replace(
                '"state": "CLOSED"', '"state": "hidden", "state": "CLOSED"'
            ),
            {"hidden": "hidden"},
            [],
            [issue(2)],
            [tracker("unusable")],
            [tracker("- [ ] #2"), issue(2), issue(2)],
            [tracker("- [ ] #2"), {"number": 2, "body": "hidden", "state": "CLOSED"}],
            [tracker("- [x] #2"), {k: v for k, v in issue(2).items() if k != "stateReason"}],
            [tracker("- [x] #2"), issue(2, reason="hidden")],
            [tracker("- [x] #2"), {**issue(2), "stateReason": ""}],
            [tracker("- [x] #2"), {**issue(2), "stateReason": None}],
            [tracker("- [ ] #2"), issue(2, "OPEN", reason="NOT_PLANNED")],
            [tracker("- [x] #2"), issue(2, reason="REOPENED")],
            [tracker("- [ ] #2"), issue(2, "hidden")],
            [tracker("- [ ] #2"), issue(2, milestone=True)],
            [tracker("- [x] #2"), issue(2), issue(3, body=None, milestone=None)],
            [tracker("- [ ] #2"), *(issue(n) for n in range(2, 1001))],
        ):
            with self.subTest(kind=type(snapshot)):
                result = check(snapshot)
                self.assertEqual(result.returncode, 2, result.stderr + result.stdout)
                self.assertEqual(result.stdout, "")
                self.assertIn("Invalid issue snapshot", result.stderr)
                self.assertNotIn("hidden", result.stderr)
                self.assertNotIn("Traceback", result.stderr)
