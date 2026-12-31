"""Time matched manual and assisted reviews locally. Never modify the source library."""

import io
import json
import os
import secrets
import shutil
import sys
import threading
import time
from contextlib import closing, contextmanager, redirect_stderr
from functools import partial
from pathlib import Path

from pyvidsort import catalog, duplicates, exchange, library
from pyvidsort.cli import parser, run
from pyvidsort.resources import Budget, media_job, usage
from pyvidsort.web import Handler, Server
from tools import prepare_review
from tools.benchmark_readonly import observe_storage, roster, trial_directory
from tools.benchmark_samples import generate
from tools.device_reads import DeviceReads
from tools.evaluate_review import ENDS, held_clips, require, score, seconds, span
from tools.evaluate_tags import PrivateArgumentParser
from tools.trial_memory import observe_memory, require_sampler
from tools.trial_report import run_with_report

MODES = ("manual", "assisted")
EVIDENCE = ("auto", "all")
KINDS = ("exact", "version", "technical")


def invoke(home, volume, *args):
    with redirect_stderr(io.StringIO()):
        data = run(
            parser().parse_args([*map(str, args), "--work-dir", str(home), "--volume", volume])
        )
    if isinstance(data, dict):
        require(not data.get("errors") and data.get("complete", True))
    return data


def scan_sets(home, roots, volumes, counts=None):
    require(len(set(volumes)) == 2)
    for mode, volume in zip(MODES, volumes):
        require(isinstance(volume, str) and volume and not volume.startswith("-"))
        scan = invoke(
            home, volume, "scan", roots[mode], "-r", "--profile", "light", "--max-seconds", "90"
        )
        require(2 <= scan["files"] <= 20 and not scan["protected"])
        if counts is not None:
            require(scan["files"] == counts[mode])
    with closing(catalog.connect(home)) as index, media_job():
        return prepare_review.inspect(
            index, duplicates.checked_roots(index, volumes), Budget(home, 128 << 30, seconds=90)
        )


def preflight(home, labels, roots):
    counts = {m: len(labels[m]["clips"]) for m in MODES}
    require(all(2 <= n <= 20 for n in counts.values()))
    volumes = [labels[m]["volume"] for m in MODES]
    sets = scan_sets(home, roots, volumes, counts)
    require(not score(labels, sets=sets)["mismatches"])
    for mode in MODES:
        for c in labels[mode]["clips"].values():
            duration = sets[mode]["clips"][c["path"]]["duration"]
            require(all(span(r)[1] <= duration for r in c.get("good_seconds", [])))
    return sets


def queue(home, volume, goal, items, evidence="auto"):
    result = invoke(
        home,
        volume,
        "review",
        "--list",
        "--goal",
        goal,
        "--max-seconds",
        "90",
        "--evidence",
        evidence,
    )
    positions = {item["id"]: i for i, item in enumerate(items)}
    cues = []
    for row in result["queue"]:
        cue = {
            "index": positions[row["clip"]["id"]],
            "reference": positions[row["survivor"]["id"]] if row["survivor"] else None,
            "kind": row["kind"],
            "reasons": row["reasons"],
            "seek": row["seek"],
        }
        if row["kind"] == "version":
            cue["reference_seek"] = row["evidence"][0]["reference_at"]
        cues.append(cue)
    return cues, len(result["warnings"])


def freeze(items, labels, answer, suggestions):
    """Use the decision export shape in memory. Never grant the trial cleanup authority."""
    ids = {c["path"]: uid for uid, c in labels["clips"].items()}
    require(len(items) == len(answer["picks"]) == len(ids))
    rows, rescued = [], []
    for item, pick in zip(items, answer["picks"]):
        row = exchange.decision_row(item)
        choice = pick["choice"]
        require(choice in library.CHOICES and type(pick["rejected"]) is bool)
        require(type(pick["viewed"]) is bool)
        require(choice == "undecided" or pick["viewed"] is True)
        if pick["rejected"] and choice in ("keep", "protected"):
            rescued.append(ids[item["path"]])
        marks = pick["ranges"]
        require(isinstance(marks, list) and (not marks or choice in ("keep", "protected")))
        for mark in marks:
            require(span(mark)[1] <= item["duration"])
        rows.append({**row, "choice": choice, "evidence": marks})
    feedback = answer["feedback"]
    require(isinstance(feedback, list) and len(feedback) == len(suggestions))
    held = held_clips(labels)
    conflicts = 0
    by_kind = {kind: {"available": 0, "rated": 0, "wrong": 0} for kind in KINDS}
    for cue, value in zip(suggestions, feedback):
        require(value in ("unrated", "useful", "wrong"))
        require(value == "unrated" or answer["picks"][cue["index"]]["viewed"] is True)
        counts = by_kind[cue["kind"]]
        counts["available"] += 1
        counts["rated"] += value != "unrated"
        counts["wrong"] += value == "wrong"
        # The reviewer's rating stands. Labels are compared separately.
        conflicts += cue["kind"] == "exact" and ids[items[cue["index"]]["path"]] in held
    return rows, {
        "rescued": rescued,
        "suggestions": len(feedback) - feedback.count("unrated"),
        "wrong": feedback.count("wrong"),
        "suggestions_by_kind": by_kind,
        "exact_label_conflicts": conflicts,
    }


class Playback(Handler):
    """Expose only the short-lived original video URLs to the player."""

    def dispatch(self):
        if self.command not in ("GET", "HEAD") or self.path not in self.server.allowed:
            return self.respond(404, {})
        return super().dispatch()


def open_player(server, page, items, *, page_name="timed_review.html"):
    require(page_name in ("timed_review.html", "label_accuracy.html"))
    clips = []
    with (
        closing(catalog.connect(server.session.home)) as index,
        library.connect(server.session.home) as db,
    ):
        for item in items:
            token = server.library.open(index, db, item["id"])["media"]
            clips.append(
                {"name": item["path"], "bytes": item["bytes"], "url": f"/media/{token}/original"}
            )
    server.allowed = {c["url"] for c in clips}
    html = Path(__file__).with_name(page_name).read_text(encoding="utf-8")

    def route(request):
        url = request.request.url
        if url == server.origin + "/":
            return request.fulfill(content_type="text/html; charset=utf-8", body=html)
        if url.startswith(server.origin + "/") and url[len(server.origin) :] in server.allowed:
            return request.continue_()
        return request.abort()

    page.route("**/*", route)
    page.goto(server.origin + "/")
    return clips


def exercise(page, assisted):
    """Scripted browser smoke test only, using numbered fixture roles."""

    def pick(i, action):
        page.click(f"#clip{i}")
        page.wait_for_function("i => current === i && player.readyState >= 2", arg=i)
        page.evaluate("() => player.play()")
        page.wait_for_function("() => player.currentTime > 0")
        page.evaluate("() => player.pause()")
        page.click(f"button[data-choice={action}]")

    pick(0, "keep")
    pick(1, "reject")
    if assisted:
        page.click("#useful")
    pick(2, "reject")
    page.click("button[data-choice=protected]")
    for t, button in ((0.5, "markIn"), (3.5, "markOut")):
        page.evaluate("t => { player.currentTime = t; }", t)
        page.wait_for_function("() => !player.seeking")
        page.click("#" + button)
    page.click("#claim")


def timed(page, home, volume, mode, items, clips, goal, limit, scripted, evidence, *, replay=None):
    start = time.monotonic()
    cpu = usage()[0]
    with observe_storage(home) as disk:
        cues, warnings = (
            queue(home, volume, goal, items, evidence) if mode == "assisted" else ([], 0)
        )
        elapsed = time.monotonic() - start
        page.evaluate("data => begin(data)", {"clips": clips, "cues": cues, "elapsed": elapsed})
        if scripted and elapsed < limit:
            if replay is None:
                exercise(page, mode == "assisted")
            else:
                replay(page, items, clips)
        page.wait_for_function("() => !!window.answer", timeout=(limit + 10) * 1000, polling=25)
        end = time.monotonic()
        spent, rss = usage()
        answer = page.evaluate("() => window.answer")
    require(answer["end"] in ENDS and not answer["failed"])
    preview = answer["firstFrameSeconds"]
    return {
        "first_preview_seconds": round(seconds(preview), 4) if preview is not None else None,
        "answer": answer,
        "suggestions": cues,
        "analysis_warnings": warnings,
        "elapsed_seconds": round(end - start, 4),
        "cpu_seconds": round(spent - cpu, 4),
        "process_high_water_bytes": rss,
        "storage": disk,
        "end": "timeout" if end - start > limit else answer["end"],
    }


@contextmanager
def player(browser, home, volume, *, page_name="timed_review.html"):
    session = invoke(home, volume, "web", "--library")
    with closing(catalog.connect(home)) as index, library.connect(home) as db:
        items = sorted(library.records(index, db, {"volume": volume}), key=lambda x: x["path"])
    with Server(session, library_only=True) as server:
        server.RequestHandlerClass = Playback
        server.allowed = set()
        page = browser.new_page(viewport={"width": 1200, "height": 840}, service_workers="block")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            clips = open_player(server, page, items, page_name=page_name)
            yield page, items, clips
        finally:
            try:
                page.close()
            finally:
                server.shutdown()
                thread.join()
    session.check_volume()
    with closing(catalog.connect(home)) as index:
        for item in items:
            library.checked(index, item)


def observe(
    browser, home, labels, mode, limit, scripted, usb, evidence, *, replay=None, sample_memory=False
):
    volume = labels[mode]["volume"]
    goal = labels["goal_bytes"]
    with player(browser, home, volume) as (page, items, clips):
        require(len(items) == len(labels[mode]["clips"]))
        page.evaluate(
            "data => intro(data)",
            {"mode": mode, "limit": limit, "goal": goal, "count": len(items)},
        )
        if scripted:
            page.click("#start")
        page.wait_for_function("() => started", timeout=600000, polling=50)

        def perform():
            with observe_memory(sample_memory) as memory:
                result = timed(
                    page,
                    home,
                    volume,
                    mode,
                    items,
                    clips,
                    goal,
                    limit,
                    scripted,
                    evidence,
                    replay=replay,
                )
            if memory is not None:
                result["sampled_memory"] = memory
            return result

        result = usb.measure(perform, diagnostics=True) if usb else perform()
    rows, log = freeze(items, labels[mode], result["answer"], result["suggestions"])
    log.update(
        elapsed_seconds=result["elapsed_seconds"],
        resources={
            "cpu_seconds": result["cpu_seconds"],
            "catalog_bytes": (home / "catalog.sqlite").stat().st_size,
            "usb_read_bytes": result.get("device_read_bytes"),
        },
    )
    stats = {
        k: result[k] for k in ("process_high_water_bytes", "storage", "end", "analysis_warnings")
    }
    stats.update(
        first_preview_seconds=result["first_preview_seconds"],
        presented_suggestions=len(result["suggestions"]),
        suggestions_by_kind=log.pop("suggestions_by_kind"),
        exact_label_conflicts=log.pop("exact_label_conflicts"),
        clips_loaded=sum(p["viewed"] for p in result["answer"]["picks"]),
    )
    if usb:
        stats["device_reads"] = result["device_reads"]
    if sample_memory:
        stats["sampled_memory"] = result["sampled_memory"]
    return rows, log, stats


def summarize(labels, sets, runs, first, scripted):
    logs = {
        "schema": 1,
        "first": first,
        **{m: {**runs[m][1], "end": runs[m][2]["end"]} for m in MODES},
    }
    result = score(labels, logs, *(runs[m][0] for m in MODES), sets=sets)
    require(not result["mismatches"])
    result.update(scripted=scripted, source_stat_changes=0, comparison_preflight=sets["metrics"])
    for mode in MODES:
        arm = result[mode]
        arm.update(runs[mode][2])
        if scripted:
            arm["seconds_to_goal"] = None
            arm["scripted_seconds"] = arm.pop("review_seconds")
    if scripted:
        result["seconds_saved"] = result["resource_change"] = None
    return result


def trial(
    base,
    browser,
    labels,
    roots,
    first,
    limit,
    usb_reads=False,
    scripted=False,
    *,
    evidence="auto",
    rehearsal=None,
    sample_memory=False,
):
    require(rehearsal is None or (scripted is True and labels is None))
    require(first in MODES and 10 <= limit <= 3600 and evidence in EVIDENCE)
    require(not any(roots[a].is_relative_to(roots[b]) for a, b in (MODES, MODES[::-1])))
    counters = {m: DeviceReads(roots[m]) if usb_reads else None for m in MODES}
    if usb_reads:
        require(all(c.connection == "usb" for c in counters.values()))
    before = {m: roster(roots[m]) for m in MODES}
    source = base / "preflight"
    preparation = None

    def prepare():
        start, cpu = time.monotonic(), usage()[0]
        if rehearsal is None:
            comparison = preflight(source, labels, roots)
            reference = labels
        else:
            comparison = scan_sets(source, roots, MODES)
            reference = rehearsal[0](comparison)
            require(not score(reference, sets=comparison)["mismatches"])
        totals = {
            "elapsed_seconds": round(time.monotonic() - start, 4),
            "cpu_seconds": round(usage()[0] - cpu, 4),
        }
        return comparison, reference, totals

    if usb_reads:
        (sets, labels, totals), preparation = DeviceReads.measure_usb(counters.values(), prepare)
    else:
        sets, labels, totals = prepare()
    runs = {}
    for mode in MODES if first == "manual" else MODES[::-1]:
        # Isolate cache changes. Each arm starts with the same checked light scans.
        home = base / mode
        with closing(catalog.connect(source)) as src, closing(catalog.connect(home)) as dst:
            src.backup(dst)
        require(roster(roots[mode]) == before[mode])
        options = {} if rehearsal is None else {"replay": partial(rehearsal[1], labels[mode])}
        if sample_memory:
            options["sample_memory"] = True
        runs[mode] = observe(
            browser, home, labels, mode, limit, scripted, counters[mode], evidence, **options
        )
    with closing(catalog.connect(source)) as index:
        duplicates.checked_roots(index, [labels[m]["volume"] for m in MODES])
    require(all(roster(roots[m]) == before[m] for m in MODES))
    report = summarize(labels, sets, runs, first, scripted)
    report["preflight_totals"] = totals
    report["preflight_usb"] = preparation
    report["limit_seconds"] = limit
    report["evidence"] = evidence
    return report


def example(base):
    sources = base / "patterns"
    generate(sources)
    labels = {"schema": 1, "goal_bytes": 100000, "max_byte_difference": 25000}
    roots = {}
    for n, mode in enumerate(MODES):
        root = roots[mode] = base / ("set-" + str(n))
        root.mkdir()
        for i, name in ((n, "a"), (n, "b"), (n + 2, "c")):
            shutil.copyfile(sources / f"take-{i}.LRF", root / f"{name}.mp4")
        labels[mode] = {
            "volume": mode,
            "clips": {
                "a": {"path": "a.mp4", "protected": True},
                "b": {"path": "b.mp4", "protected": False},
                "c": {"path": "c.mp4", "protected": True, "good_seconds": [[1, 3]]},
            },
            "expected_exact": [
                {"members": ["a", "b"], "preferred": "a", "bytes": (root / "a.mp4").stat().st_size}
            ],
        }
    return labels, roots


def quantity(total, noun):
    return f"{total:,} {noun}{'s' if total != 1 else ''}"


def debrief_outcomes(arm):
    if arm["shortfall_bytes"]:
        print(
            f"The review was {quantity(arm['shortfall_bytes'], 'byte')} short of the goal.",
            file=sys.stderr,
        )
    elif arm["seconds_to_goal"] is None:
        reason = {
            "claimed": "Every rejection must qualify for credit to complete the goal.",
            "stopped": "The review ended before the goal was claimed.",
            "timeout": "No goal claim was recorded within the time limit.",
        }.get(arm["end"], "The review ended before the goal was claimed.")
        print(f"The byte target was met. {reason}", file=sys.stderr)
    if arm["uncredited_rejections"]:
        uncredited = quantity(arm["uncredited_rejections"], "uncredited rejection")
        protected = arm["protected_rejections"]
        reasons = arm.get("uncredited_reasons", {})
        subset = f", including {quantity(protected, 'protected clip')}" if protected else ""
        if reasons.get("protected"):
            subset += " (preferred keeper, explicit protection, or labeled moment)"
        print(
            f"{uncredited}{subset}. Credit requires an eligible exact copy and its retained keeper.",
            file=sys.stderr,
        )
        if outside := reasons.get("outside_exact_group"):
            print(
                f"{quantity(outside, 'clip')} outside any labeled exact copy group.",
                file=sys.stderr,
            )
        if missing_keeper := reasons.get("keeper_not_retained"):
            print(
                f"The preferred keeper was not kept for {quantity(missing_keeper, 'eligible clip')}.",
                file=sys.stderr,
            )
    rated = arm["suggestions_reviewed"]
    ratings = (
        f"{arm['wrong_suggestions']:,} of {quantity(rated, 'rated suggestion')} marked wrong"
        if rated
        else "No suggestions rated"
    )
    print(f"{quantity(arm['rescued'], 'clip')} rescued. {ratings}.", file=sys.stderr)
    for scope, total_key, coverage_key in (
        ("", "moments_in_rescued_clips", "rescued_moment_coverage"),
        (
            " outside exact copy groups",
            "unique_moments_in_rescued_clips",
            "rescued_unique_moment_coverage",
        ),
    ):
        total = arm[total_key]
        rescued_coverage = arm[coverage_key]
        if total is None:
            print(
                f"Moment coverage in rescued clips{scope} is unknown. "
                f"No moments were labeled{scope}.",
                file=sys.stderr,
            )
        else:
            print(f"{quantity(total, 'labeled moment')} in rescued clips{scope}.", file=sys.stderr)
            if total:
                print(
                    f"  {rescued_coverage['single_mark']:,} fully covered by one mark, "
                    f"{rescued_coverage['combined_marks']:,} fully covered by combined marks, "
                    f"{rescued_coverage['partial']:,} partially covered and "
                    f"{rescued_coverage['no_overlap']:,} with no overlap.",
                    file=sys.stderr,
                )
    coverage = arm["unique_moment_coverage"]
    if coverage is None:
        print("No moments labeled outside exact copy groups.", file=sys.stderr)
    else:
        labeled = quantity(arm["labeled_unique_moments"], "labeled moment")
        rejected = arm["unique_moments_in_rejected_clips"]
        print(
            f"Of {labeled} outside exact copy groups, "
            f"{coverage['partial']:,} had partial mark coverage and "
            f"{coverage['no_overlap']:,} had no overlap with marks. "
            f"Rejected clips account for {rejected:,} of those with no overlap.",
            file=sys.stderr,
        )


def debrief_comparison(report):
    saved = report.get("seconds_saved")
    change = report.get("resource_change")
    if (
        report["mismatches"]
        or any(report[mode]["seconds_to_goal"] is None for mode in MODES)
        or (saved is None and change is None)
    ):
        print("Paired comparison unavailable.", file=sys.stderr)
        return

    if saved is None:
        print("Paired time comparison unavailable.", file=sys.stderr)
    elif saved == 0:
        print("Time to goal was equal for both reviews.", file=sys.stderr)
    else:
        direction = "sooner" if saved > 0 else "later"
        print(
            f"Assisted review reached the goal {abs(saved):,} s {direction} than manual review.",
            file=sys.stderr,
        )

    if change is None:
        print("Paired resource comparison unavailable.", file=sys.stderr)
        return
    cpu = change["cpu_seconds"]
    catalog = change["catalog_bytes"]
    usb = change["usb_read_bytes"]
    cpu_change = (
        f"{abs(cpu):,} s {'more' if cpu > 0 else 'less'} CPU" if cpu else "the same CPU time"
    )
    catalog_change = (
        f"Its catalog was {abs(catalog):,} bytes {'larger' if catalog > 0 else 'smaller'}"
        if catalog
        else "Its catalog size was equal"
    )
    if usb is None:
        usb_change = "USB read comparison unavailable"
    elif usb == 0:
        usb_change = "USB reads were equal"
    else:
        usb_change = f"It read {abs(usb):,} {'more' if usb > 0 else 'fewer'} bytes from USB"
    print(
        f"Assisted review used {cpu_change} compared with manual review. "
        f"{catalog_change}. {usb_change}.",
        file=sys.stderr,
    )


def debrief(report, feedback):
    print(f"\nReview debrief ({report['limit_seconds']} s limit per pass)", file=sys.stderr)
    print("Reviewed bytes are potential savings. No space was freed.", file=sys.stderr)
    print(
        "Rescues count whole clips changed from Reject to Keep or Protected by the end of review.",
        file=sys.stderr,
    )
    preparation = report["preflight_totals"]
    preflight_usb = report["preflight_usb"]
    reads = None if preflight_usb is None else preflight_usb["usb_read_bytes"]
    usb = "unmeasured" if reads is None else f"{reads:,} bytes"
    print(
        f"Shared preparation took {preparation['elapsed_seconds']} s with "
        f"CPU {preparation['cpu_seconds']} s, USB reads {usb}.",
        file=sys.stderr,
    )
    endings = {
        "claimed": "goal claimed",
        "stopped": "stopped early",
        "timeout": "time limit reached",
    }
    for mode in MODES:
        arm = report[mode]
        resources = arm["resources"]
        reads = resources["usb_read_bytes"]
        usb = "unmeasured" if reads is None else f"{reads:,} bytes"
        goal_time = arm["seconds_to_goal"]
        goal_status = "goal incomplete" if goal_time is None else f"goal reached in {goal_time} s"
        memory = ""
        if "sampled_memory" in arm:
            peak = arm["sampled_memory"]["peak_rss_bytes"]
            rss = "unavailable" if peak is None else f"{peak:,} bytes"
            memory = f" Sampled peak RSS {rss}."
        print(
            f"\n{mode.capitalize()} review credited {arm['reviewed_logical_bytes']:,} of "
            f"{report['goal_bytes']:,} reviewed logical bytes ({goal_status}). "
            f"Total elapsed {arm['review_seconds']} s ({endings[arm['end']]}). "
            f"CPU {resources['cpu_seconds']} s, catalog {resources['catalog_bytes']:,} bytes, "
            f"USB reads {usb}.{memory}",
            file=sys.stderr,
        )
        cpu_rate = resources.get("cpu_seconds_per_reviewed_gib")
        catalog_rate = resources.get("catalog_bytes_per_reviewed_gib")
        rates = []
        if cpu_rate is not None:
            rates.append(f"CPU {cpu_rate:,} s")
        if catalog_rate is not None:
            rates.append(f"catalog {catalog_rate:,} bytes")
        if rates:
            print(
                f"Per GiB of credited reviewed logical bytes, {', '.join(rates)}.", file=sys.stderr
            )
        debrief_outcomes(arm)
    print(file=sys.stderr)
    debrief_comparison(report)

    questions = (
        (
            "worth_cost",
            "Was assisted review worth its cost?",
            (("yes", "Yes"), ("no", "No"), ("unsure", "Unsure")),
        ),
        (
            "surprise",
            "What surprised you most?",
            (
                ("none", "Nothing"),
                ("helpful_cues", "Helpful cues"),
                ("misleading_cues", "Misleading cues"),
                ("resource_cost", "Time or resource cost"),
                ("other", "Something else"),
            ),
        ),
        (
            "recommended_default",
            "Which review mode would you recommend as the default?",
            (("manual", "Manual"), ("assisted", "Assisted"), ("unsure", "Unsure")),
        ),
    )
    for key, question, choices in questions:
        numbered = {str(i): choice for i, choice in enumerate(choices, 1)}
        options = ", ".join(f"{number} {label}" for number, (_, label) in numbered.items())
        print(f"\n{question}\n{options}. Enter to skip.", file=sys.stderr)
        while True:
            print("> ", end="", file=sys.stderr, flush=True)
            line = sys.stdin.readline()
            if not line:
                return
            answer = line.strip()
            if not answer:
                break
            if answer in numbered:
                feedback[key] = numbered[answer][0]
                break
            print("Type one of the listed numbers or press Enter to skip.", file=sys.stderr)


def main():
    p = PrivateArgumentParser(
        prog="python -m tools.observe_review", description=__doc__, allow_abbrev=False
    )
    p.add_argument("labels", type=Path, nargs="?")
    p.add_argument("manual", type=Path, nargs="?")
    p.add_argument("assisted", type=Path, nargs="?")
    p.add_argument("--first", choices=MODES, default=None)
    p.add_argument("--seconds", type=int, default=600)
    p.add_argument("--usb-reads", action="store_true")
    p.add_argument(
        "--sample-memory", action="store_true", help="sample process-tree RSS during each review"
    )
    p.add_argument(
        "--evidence",
        choices=EVIDENCE,
        default="auto",
        help="include visual and technical cues in assisted review even when exact copies meet the goal",
    )
    p.add_argument(
        "--check", action="store_true", help="use generated media and scripted choices only"
    )
    p.add_argument(
        "--debrief", action="store_true", help="ask for optional feedback after both human reviews"
    )
    p.add_argument(
        "--report", type=Path, metavar="PATH", help="save the aggregate to a new private file"
    )
    args = p.parse_args()
    if args.debrief:
        if args.check:
            p.usage_error("cannot combine --check and --debrief")
        if not (sys.stdin.isatty() and sys.stderr.isatty()):
            p.usage_error("--debrief requires an interactive terminal for stdin and stderr")
    if args.check:
        if any((args.labels, args.manual, args.assisted, args.usb_reads)):
            p.usage_error("Use --check without media, labels or USB counters.")
    elif not all((args.labels, args.manual, args.assisted)):
        p.usage_error("Choose a labels file and two separate test folders.")
    if not 10 <= args.seconds <= 3600:
        p.usage_error("Use a time limit from 10 to 3600 seconds.")
    folders = () if args.check else (args.manual, args.assisted)
    report = run_with_report(args.report, folders=folders, run=lambda: _run_trial(args))
    print(json.dumps(report, indent=2, allow_nan=False))


def _run_trial(args):
    options = {}
    if args.sample_memory:
        require_sampler()
        options["sample_memory"] = True
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SystemExit("Install Playwright in the browser test environment.") from None
    try:
        sources = (
            [Path(__file__).resolve().parent]
            if args.check
            else [args.manual.resolve(strict=True), args.assisted.resolve(strict=True)]
        )
        with trial_directory(*sources) as folder:
            base = Path(folder)
            if args.check:
                labels, roots = example(base)
            else:
                labels = exchange.read_json(args.labels)
                roots = dict(zip(MODES, sources))
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    headless=args.check, executable_path=os.getenv("CHROME_PATH")
                )
                try:
                    report = trial(
                        base,
                        browser,
                        labels,
                        roots,
                        args.first or secrets.choice(MODES),
                        args.seconds,
                        args.usb_reads,
                        args.check,
                        evidence=args.evidence,
                        **options,
                    )
                finally:
                    browser.close()
    except Exception:  # noqa: BLE001 - keep filenames and local session URLs private
        raise SystemExit("No result. Check sets, labels, drive and playback locally.") from None
    if args.debrief:
        feedback = {}
        try:
            debrief(report, feedback)
        except (EOFError, KeyboardInterrupt, OSError):
            # The optional terminal survey must not discard a completed measurement.
            pass
        if feedback:
            report["creator_feedback"] = feedback
    return report


if __name__ == "__main__":
    main()
