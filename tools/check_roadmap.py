"""Check a GitHub issue export from stdin without logging issue text."""

import json
import re
import sys

TRACKER = 1
EXPORT_LIMIT = 1000
HEADING = re.compile(r" {0,3}(#{1,6})[ \t]+(.+)")
MILESTONE = re.compile(
    r"\[M([1-9][0-9]*)\b[^\]]*\]"
    r"\(https://github\.com/kurok/pyvidsort/milestone/([1-9][0-9]*)\)"
)
TASK = re.compile(r"[ \t]*[-*+]\s+\[([ xX])\]\s+(.+)")
BRACKETED_BULLET = re.compile(r"[ \t]*[-*+]\s+\[")
MARKDOWN_LINK = re.compile(r"(?:\\.|[^\\\]])*\](?:\([^)]*\)|\[[^\]]*\])")
REFERENCE = re.compile(r"#([1-9][0-9]*)")
CRITERIA_HEADINGS = {"Acceptance criteria", "Questions for a real-footage trial"}
OPEN_REASONS = (None, "", "REOPENED")
NOT_PLANNED = "NOT_PLANNED"
CLOSED_REASONS = ("COMPLETED", NOT_PLANNED, "DUPLICATE")


def positive_integer(value):
    return type(value) is int and value > 0


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def read_issues(data):
    if not isinstance(data, list) or not 0 < len(data) < EXPORT_LIMIT:
        raise ValueError
    issues = {}
    for issue in data:
        if (
            not isinstance(issue, dict)
            or not {"number", "state", "stateReason", "body", "milestone"} <= issue.keys()
        ):
            raise ValueError
        number = issue["number"]
        milestone = issue["milestone"]
        if (
            not positive_integer(number)
            or number in issues
            or issue["state"] not in ("OPEN", "CLOSED")
            or issue["stateReason"]
            not in (OPEN_REASONS if issue["state"] == "OPEN" else CLOSED_REASONS)
            or not isinstance(issue["body"], str)
            or (
                milestone is not None
                and (
                    not isinstance(milestone, dict) or not positive_integer(milestone.get("number"))
                )
            )
        ):
            raise ValueError
        issues[number] = issue
    if TRACKER not in issues:
        raise ValueError
    return issues


def checklist_sections(body):
    """Yield ATX headings and their Markdown checklist rows."""
    heading = None
    rows = []
    fence = None
    for line in body.splitlines():
        marker = re.match(r" {0,3}(`{3,}|~{3,})(.*)", line)
        if fence is not None:
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = None
            continue
        if marker:
            fence = marker[1]
            continue
        title = HEADING.fullmatch(line.rstrip())
        if title:
            if heading is not None:
                yield heading, rows
            heading, rows = title[2].strip(), []
        task = TASK.fullmatch(line.rstrip())
        if task:
            rows.append((task[1] != " ", task[2]))
        else:
            bullet = BRACKETED_BULLET.match(line)
            if bullet and not MARKDOWN_LINK.match(line, bullet.end()):
                rows.append((None, ""))
    if heading is not None:
        yield heading, rows


def read_tracker(body, problems):
    references = {}
    milestones = set()
    for heading, rows in checklist_sections(body):
        title = MILESTONE.fullmatch(heading)
        if not title:
            continue
        milestone = int(title[2])
        if title[1] != title[2]:
            problems.append(f"milestone {milestone} has a different heading number")
        if milestone in milestones:
            problems.append(f"duplicate milestone {milestone}")
        milestones.add(milestone)
        if not rows:
            problems.append(f"milestone {milestone} has no checklist")
        for marked, row in rows:
            match = REFERENCE.fullmatch(row)
            if not match:
                problems.append(f"invalid issue reference in milestone {milestone}")
                continue
            number = int(match[1])
            if number in references:
                problems.append(f"duplicate reference #{number}")
                continue
            references[number] = (milestone, marked)
    if not references:
        raise ValueError
    return references


def check_roadmap(issues):
    problems = []
    references = read_tracker(issues[TRACKER]["body"], problems)
    untracked_without_milestone = 0
    for number in sorted(issues.keys() - references.keys() - {TRACKER}):
        if issues[number]["milestone"] is None:
            untracked_without_milestone += 1
        else:
            problems.append(f"untracked issue #{number}")

    complete = criteria = checked = 0
    open_work = {}
    unverified = {}
    for number, (milestone, marked) in sorted(references.items()):
        if number == TRACKER:
            problems.append(f"tracker references itself (#{TRACKER})")
            continue
        if number not in issues:
            problems.append(f"missing issue #{number}")
            continue
        issue = issues[number]
        if (issue["milestone"] or {}).get("number") != milestone:
            problems.append(f"#{number} has a different milestone")

        sections = [
            rows
            for heading, rows in checklist_sections(issue["body"])
            if heading in CRITERIA_HEADINGS
        ]
        if len(sections) > 1:
            problems.append(f"#{number} has multiple acceptance checklists")
        rows = [mark for section in sections for mark, _ in section]
        malformed = None in rows
        if malformed:
            problems.append(f"#{number} has a malformed acceptance criterion")
        rows = [mark for mark in rows if mark is not None]
        if not rows:
            problems.append(f"#{number} has no acceptance checklist")
        completed = sum(rows)
        unchecked = len(rows) - completed
        criteria += len(rows)
        checked += completed
        closed = issue["state"] == "CLOSED"
        not_planned = closed and issue["stateReason"] == NOT_PLANNED
        done = closed and not not_planned
        if not closed:
            open_work[number] = unchecked
        if not_planned:
            unverified[number] = unchecked
            if rows and not unchecked and not malformed:
                problems.append(f"#{number} is closed as not planned with every criterion checked")
        elif closed and unchecked:
            problems.append(f"closed issue #{number} has unchecked criteria")
        if marked != done:
            problems.append(f"tracker mark for #{number} disagrees with issue state")
        if marked and unchecked:
            problems.append(f"tracker marks #{number} complete with unchecked criteria")
        if done and len(sections) == 1 and rows and not unchecked and not malformed:
            complete += 1

    if issues[TRACKER]["state"] == "CLOSED" and open_work:
        problems.append(f"closed tracker #{TRACKER} has open issues")
    if issues[TRACKER]["stateReason"] == "COMPLETED" and unverified:
        problems.append(f"completed tracker #{TRACKER} has unverified issues")

    print(f"Tracked issues: {len(references)} ({complete} complete)")
    print(f"Untracked issues without a milestone: {untracked_without_milestone}")
    print(f"Acceptance criteria: {checked}/{criteria} checked")
    for number, unchecked in open_work.items():
        print(f"Open issue #{number}: {unchecked} unchecked")
    for number, unchecked in unverified.items():
        print(f"Closed without verification #{number}: {unchecked} unchecked")
    for problem in problems:
        print(f"Inconsistency: {problem}")
    return 1 if problems else 0


def main():
    try:
        snapshot = json.load(sys.stdin.buffer, object_pairs_hook=unique_object)
        return check_roadmap(read_issues(snapshot))
    except (ValueError, OSError, RecursionError):
        print("Invalid issue snapshot. Supply a complete GitHub issue export.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
