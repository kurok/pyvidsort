"""Collect or verify independent labels, or time manual review with optional MLX comparison."""

import hashlib
import io
import json
import os
import sys
import tempfile
import threading
from collections import Counter
from contextlib import redirect_stderr
from pathlib import Path

from pyvidsort import media, routing
from pyvidsort.cli import parser, run
from pyvidsort.library import tagset
from pyvidsort.mlx_runtime import MODELS
from pyvidsort.resources import Budget
from pyvidsort.web import Server
from tools.benchmark_readonly import PrivateFileError, private_target
from tools.benchmark_reconnect import missing
from tools.benchmark_samples import generate
from tools.evaluate_tags import (
    PrivateArgumentParser,
    inference_cost,
    manual_baseline,
    read_report,
    reference,
    require,
    score,
)
from tools.observe_lookup import copy_clips, inputs
from tools.trial_memory import observe_memory, require_sampler
from tools.trial_report import run_with_report

VOLUME = ("--volume", "Trial")
STAGES = {"reference": "Reference", "manual": "Manual", "assisted": "Assisted"}


def fingerprints(root):
    result = {}
    for path in sorted(root.iterdir()):
        require(path.is_file() and not path.is_symlink())
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1 << 20), b""):
                digest.update(block)
        result[path.name] = digest.hexdigest()
    return result


def make_reference(export, expected):
    rows = export["rows"]
    result = {
        "schema": 1,
        "clips": {
            row["path"]: {
                "path": row["path"],
                "sha256": expected[row["path"]],
                "tags": row["keywords"],
            }
            for row in rows
        },
    }
    require(len(rows) == len(expected))
    validate_reference(result, expected)
    return result


def validate_reference(truth, expected):
    require(type(truth["schema"]) is int and truth["schema"] == 1)
    require(truth["clips"].keys() == expected.keys())
    require(len(set(expected.values())) == len(expected))
    for name, digest in expected.items():
        row = truth["clips"][name]
        require(row["path"] == name and row["sha256"] == digest)
    labels = reference(truth)
    require(labels.keys() == expected.keys() and any(labels.values()))
    return labels


def reference_coverage(labels):
    """Count distinct clip-term pairs and repeated term sets, including empty sets."""
    term_counts = Counter(term for terms in labels.values() for term in terms)
    term_set_counts = Counter(frozenset(terms) for terms in labels.values())
    clip_count = len(labels)
    empty_clips = term_set_counts[frozenset()]
    return {
        "labeled_clips": clip_count - empty_clips,
        "empty_clips": empty_clips,
        "distinct_terms": len(term_counts),
        "clip_term_pairs": sum(term_counts.values()),
        "singleton_terms": sum(count == 1 for count in term_counts.values()),
        "shared_terms": sum(1 < count < clip_count for count in term_counts.values()),
        "ubiquitous_terms": sum(count == clip_count for count in term_counts.values()),
        "clips_with_unique_term": sum(
            any(term_counts[term] == 1 for term in terms) for terms in labels.values()
        ),
        "clips_with_duplicate_term_sets": sum(
            count for count in term_set_counts.values() if count > 1
        ),
    }


def verify_labels(worksheet, files, *, coverage=False):
    sources = inputs(files)
    expected = {}
    for i, (path, stamp) in enumerate(sources.items(), 1):
        digest = hashlib.sha256()
        remaining = json.loads(stamp)[2]
        with media.open_checked(path.parent, path.name, stamp) as stream:
            while remaining:
                block = stream.read(min(remaining, 1 << 20))
                require(block)
                digest.update(block)
                remaining -= len(block)
        expected[f"Shot-{i:02}.mp4"] = digest.hexdigest()
    labels = validate_reference(read_report(worksheet), expected)
    result = {"verified_clips": len(sources), "source_changes": 0}
    if coverage:
        result["coverage"] = reference_coverage(labels)
    require(sources == inputs(files))
    return result


def save_reference(path, truth):
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as stream:
        json.dump(truth, stream, indent=2, allow_nan=False)
        stream.write("\n")


def invoke(home, *args):
    with redirect_stderr(io.StringIO()):
        data = run(parser().parse_args([*map(str, args), *VOLUME, "--work-dir", str(home)]))
    if isinstance(data, dict):
        require(not data.get("errors") and not data.get("warnings"))
        return {"schema": 1, "command": args[0], "status": "ok", **data}
    return data


def initialize(root, home, count):
    scanned = invoke(home, "scan", root, "--profile", "light")
    require(scanned["complete"] and not scanned["protected"] and scanned["files"] == count)
    items = invoke(home, "find")["items"]
    require(len(items) == count and all(item["duration"] for item in items))
    invoke(home, "decide", *(c["id"] for c in items), "--keep", "--apply")
    return invoke(home, "web", "--library")


def inference(home, model, count, *, auto_policy=None):
    auto = model == routing.AUTO
    require(auto or auto_policy is None)
    options = []
    if auto:
        policy = routing.resolve_policy(auto_policy)
        # The combined policy can recheck frames under a second prompt.
        options.extend(("--max-seconds", 420 if policy == routing.COMBINED_POLICY else 240))
        if auto_policy is not None:
            options.extend(("--auto-policy", policy))
    report = invoke(
        home,
        "suggest-tags",
        "--model",
        model,
        "--frames",
        2 if auto else 1,
        "--limit",
        count,
        "--max-mib",
        8192 if model == routing.FAST else 24576,
        *options,
        "--apply",
    )
    require(report.get("model") == model)
    if auto:
        require(report.get("policy") == policy)
    require(inference_cost(report)["clips"] == count)
    return report


def begin(page, stage, model, scripted):
    heading = STAGES[stage]
    note = {
        "reference": "Label these clips independently. Keep your answers private. No model runs during this step.",
        "manual": "Enter the keywords you would use to find each recording later.",
        "assisted": f"Check suggestions from {model} and add any missing words. The timer includes local inference.",
    }[stage]
    page.set_content(f"""<!doctype html><html lang="en"><title>Tagging trial</title>
      <style>
        body {{ background:#101215;color:#f1f3f6;font:17px/1.5 system-ui;margin:0 }}
        main {{ max-width:32em;margin:15vh auto;padding:32px }}
        h1 {{ font-size:30px;margin:6px 0 }}
        p {{ color:#c4cbd7 }} strong {{ color:#73e3b8 }}
        button {{ color:#101215;background:#73e3b8;border:0;border-radius:7px;
          font:600 16px system-ui;padding:12px 18px;cursor:pointer }}
      </style><main><strong>pyvidsort · Private tagging trial</strong>
      <h1>{heading} pass</h1><p>{note}</p><p>Work on numbered copies only.
      Finish by confirming every clip. Close this window to cancel.</p>
      <button id="start" onclick="this.disabled=true;this.textContent='Preparing the library…'">Start {stage} pass</button>
      </main></html>""")
    if scripted:
        page.click("#start")
    page.wait_for_function("() => document.querySelector('#start').disabled", timeout=600000)


def rehearse(page, count):
    """Use only generated clips. Exercise real controls with scripted decisions."""
    for i in range(count):
        page.wait_for_function("i => active === items[i] && video.readyState >= 2", arg=i)
        while pending := page.locator(".proposal").count():
            page.locator(".proposal").first.get_by_text("Dismiss", exact=True).click()
            page.click("#apply")
            page.wait_for_function(
                "n => video.readyState >= 2 && document.querySelectorAll('.proposal').length === n",
                arg=pending - 1,
            )
        words = ["pattern", "even"] if i % 2 == 0 else ["pattern"]
        existing = page.evaluate("() => active.data.keywords")
        missing = [word for word in words if word not in existing]
        if missing:
            page.fill("#keywords", ", ".join(missing))
            page.click("#preview")
            page.click("#apply")
            page.wait_for_function(
                "terms => terms.every(term => active.data.keywords.includes(term)) && "
                "video.readyState >= 2",
                arg=words,
            )
        page.click("#reviewed")


def review(
    browser, root, home, stage, model, count, scripted, *, auto_policy=None, sample_memory=False
):
    session = initialize(root, home, count)
    with Server(session, library_only=True) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        page = browser.new_page(viewport={"width": 1200, "height": 860}, service_workers="block")
        try:

            def local(route):
                req = route.request
                if not req.url.startswith(server.origin + "/"):
                    return route.abort()
                if req.method == "POST" and req.post_data_json.get("action") not in (
                    "find",
                    "open",
                    "origins",
                    "preview",
                    "suggest",
                    "apply",
                    "undo",
                ):
                    return route.abort()
                return route.continue_()

            page.set_default_timeout(15000)
            page.route("**/*", local)
            begin(page, stage, model, scripted)
            with observe_memory(sample_memory) as sampled_memory:
                timer = Budget(home)
                job = (
                    inference(home, model, count, auto_policy=auto_policy)
                    if stage == "assisted"
                    else None
                )
                page.goto(f"{server.origin}/#{server.token}")
                page.wait_for_function(
                    "n => items.length === n && video.readyState >= 2", arg=count
                )
                page.evaluate(Path(__file__).with_name("tag_trial.js").read_text(), STAGES[stage])
                if scripted:
                    rehearse(page, count)
                page.wait_for_function(
                    "() => !!window.tagTrial", polling=100, timeout=15000 if scripted else 1200000
                )
                measured = timer.metrics()
            confirmed = page.evaluate("() => window.tagTrial")
        finally:
            server.shutdown()
            thread.join()
            page.close()
    if sampled_memory is not None:
        measured["sampled_memory"] = sampled_memory
    measured["work_bytes"] = sum(p.stat().st_size for p in home.rglob("*") if p.is_file())
    output = home / "export.json"
    invoke(home, "tags", "export", "--output", output)
    export = read_report(output)
    rows = export["rows"]
    require(len(rows) == count and all(not r["ranges"] for r in rows))
    require(confirmed == {r["id"]: r["revision"] for r in rows})
    return export, measured, job


def retrievals(home, gold, export):
    # The caller has taken only the numbered copies offline.
    index = {row["path"]: tagset(row) for row in export["rows"]}
    hits = 0
    for term in set().union(*gold.values()):
        expected = {name for name, tags in gold.items() if term in tags}
        found = invoke(home, "find", "--offline-only", "--tag=" + term)["items"]
        require(all(not item["online"] for item in found))
        actual = {item["path"] for item in found}
        require(actual == {name for name, tags in index.items() if term in tags})
        hits += actual == expected
    return hits


def verify_retrievals(home, gold, export, metrics, *, measure_search):
    timer = Budget(home) if measure_search else None
    actual = retrievals(home, gold, export)
    require(actual == metrics["exact_retrievals"])
    if timer is not None:
        measured = timer.metrics()
        metrics["offline_search_cost"] = {
            "queries": metrics["queries"],
            "elapsed_seconds": measured["elapsed_seconds"],
            "cpu_seconds": measured["cpu_seconds"],
        }
    metrics["offline_exact_retrievals"] = actual


def manual_only(browser, root, truth, before, *, sample_memory=False, measure_search=False):
    gold = validate_reference(truth, before)
    home = root.parent / "manual"
    export, measured, _ = review(
        browser, root, home, "manual", None, len(gold), False, sample_memory=sample_memory
    )
    result = manual_baseline(truth, export, measured["elapsed_seconds"])
    with missing(root):
        verify_retrievals(home, gold, export, result["manual"], measure_search=measure_search)
    result["manual"].update(
        cpu_seconds=measured["cpu_seconds"],
        work_bytes=measured["work_bytes"],
    )
    if sample_memory:
        result["manual"]["sampled_memory"] = measured["sampled_memory"]
    return {"scripted": False, **result, "session_peak_rss_bytes": measured["peak_rss_bytes"]}


def compare(
    browser,
    root,
    truth,
    before,
    model,
    first,
    scripted,
    *,
    auto_policy=None,
    sample_memory=False,
    measure_search=False,
):
    gold = validate_reference(truth, before)
    order = ("manual", "assisted") if first == "manual" else ("assisted", "manual")
    exports, costs = {}, {}
    for stage in order:
        home = root.parent / stage
        options = (
            {"auto_policy": auto_policy} if stage == "assisted" and auto_policy is not None else {}
        )
        if sample_memory:
            options["sample_memory"] = True
        export, measured, job = review(
            browser, root, home, stage, model, len(gold), scripted, **options
        )
        exports[stage] = export
        costs[stage] = measured
        if stage == "assisted":
            report = job
            decisions = invoke(home, "suggestions", "list", "--state", "all")
    result = score(
        truth,
        exports["manual"],
        exports["assisted"],
        decisions,
        report,
        costs["manual"]["elapsed_seconds"],
        costs["assisted"]["elapsed_seconds"],
    )
    result["session_peak_rss_bytes"] = max(c["peak_rss_bytes"] for c in costs.values())
    with missing(root):
        for stage in order:
            verify_retrievals(
                root.parent / stage,
                gold,
                exports[stage],
                result[stage],
                measure_search=measure_search,
            )
            result[stage].update(
                cpu_seconds=costs[stage]["cpu_seconds"],
                work_bytes=costs[stage]["work_bytes"],
            )
    if scripted:
        # Generated interactions cannot measure human review or semantic accuracy.
        checked = {**inference_cost(report), "checked_passes": 2, "offline_search_verified": True}
        if measure_search:
            for stage in order:
                checked[stage] = {"offline_search_cost": result[stage]["offline_search_cost"]}
        result = checked
    if sample_memory:
        for stage in order:
            result.setdefault(stage, {})["sampled_memory"] = costs[stage]["sampled_memory"]
    if model == routing.AUTO:
        result["policy"] = report["policy"]
    return {"scripted": scripted, "model": model, "first": first, **result}


def trial(base, browser, sources, args):
    root = base / "numbered"
    copy_clips(sources, root)
    before = fingerprints(root)
    require(len(set(before.values())) == len(before))
    worksheet = getattr(args, "manual_only", None)
    options = {
        name: True for name in ("sample_memory", "measure_search") if getattr(args, name, False)
    }
    if args.check or args.label:
        export, _, _ = review(
            browser, root, base / "reference", "reference", None, len(sources), args.check
        )
        truth = make_reference(export, before)
    else:
        truth = read_report(worksheet or args.compare)
    if args.label:
        result = {"labeled_clips": len(sources)}
    elif worksheet:
        result = manual_only(browser, root, truth, before, **options)
    else:
        result = compare(
            browser,
            root,
            truth,
            before,
            args.model,
            args.first,
            args.check,
            auto_policy=getattr(args, "auto_policy", None),
            **options,
        )
    require(before == fingerprints(root) and sources == inputs(list(sources)))
    if args.label:
        save_reference(args.label, truth)
    return {**result, "source_changes": 0}


def format_tag_rates(metrics):
    precision = metrics["precision"]
    shown = "unavailable" if precision is None else f"{precision:.1%}"
    return f"Precision {shown} · Recall {metrics['recall']:.1%} · F1 {metrics['f1']:.1%}"


def print_summary(result):
    """Render only aggregate scores and costs from a completed human trial."""
    paired = "assisted" in result
    stages = ("manual", "assisted") if paired else ("manual",)
    lines = []
    peaks = {}
    for stage in stages:
        metrics = result[stage]
        errors = metrics["retrieval_errors"]
        sampled = metrics.get("sampled_memory")
        peak = sampled["peak_rss_bytes"] if sampled is not None else None
        peaks[stage] = peak
        if peak is not None:
            memory = f"{peak:,} bytes"
        else:
            memory = "not sampled" if sampled is None else "unavailable"
        tags = (
            f"{stage.title()} whole-clip tags · {metrics['correct']} correct, "
            f"{metrics['wrong']} wrong, {metrics['missed']} missed"
        )
        exact = f"{metrics['offline_exact_retrievals']}/{metrics['queries']}"
        searches = (
            f"  Offline searches · {exact} exact · Missing matches {errors['missing_matches']}"
            f" · Extra matches {errors['extra_matches']}"
        )
        cost = (
            f"  Cost · {metrics['elapsed_seconds']:.4f} s elapsed"
            f" · {metrics['cpu_seconds']:.4f} s CPU · Work {metrics['work_bytes']:,} bytes"
            f" · Sampled peak RSS {memory}"
        )
        lines.extend((tags, f"  {format_tag_rates(metrics)}", searches))
        search_cost = metrics.get("offline_search_cost")
        if search_cost is not None:
            queries = search_cost["queries"]
            unit = "query" if queries == 1 else "queries"
            lines.append(
                f"  Offline search cost · {queries} {unit}"
                f" · {search_cost['elapsed_seconds']:.4f} s elapsed"
                f" · {search_cost['cpu_seconds']:.4f} s CPU"
            )
        ranges = metrics.get("range_retrieval")
        if ranges is not None:
            lines.append(
                f"  Saved ranges vs. whole-clip only · {ranges['recovered_matches']} matches recovered,"
                f" {ranges['extra_matches']} extra · {ranges['gained_exact']} exact searches gained,"
                f" {ranges['lost_exact']} lost"
            )
        lines.append(cost)
    if paired:
        comparison = result["retrieval_comparison"]
        manual, assisted = result["manual"], result["assisted"]
        elapsed = assisted["elapsed_seconds"] - manual["elapsed_seconds"]
        cpu = assisted["cpu_seconds"] - manual["cpu_seconds"]
        work = assisted["work_bytes"] - manual["work_bytes"]
        difference = (
            f"Assisted minus manual · {elapsed:+.4f} s elapsed · {cpu:+.4f} s CPU "
            f"· Work {work:+,} bytes"
        )
        if peaks["manual"] is not None and peaks["assisted"] is not None:
            peak_difference = peaks["assisted"] - peaks["manual"]
            difference += f" · Sampled peak RSS {peak_difference:+,} bytes"
        inference_time = f"Inference · {result['inference_elapsed_seconds']:.4f} s"
        if result["gpu_usage"] is None:
            inference_time += " · GPU usage unavailable"
        proposals = (
            f"Proposals · {result['accepted']} accepted, {result['edited']} edited, "
            f"{result['dismissed']} dismissed, {result['missed_proposals']} missed, "
            f"{result['incorrect_proposals']} incorrect"
        )
        proposal_rates = (
            f"Model proposals before review · {format_tag_rates(result['model_proposals'])}"
        )
        search_change = (
            f"Exact offline searches · {comparison['assisted_only']} gained, "
            f"{comparison['manual_only']} lost"
        )
        lines.extend((proposal_rates, proposals, inference_time, search_change, difference))
    print("\n".join(lines), file=sys.stderr)


def main():
    p = PrivateArgumentParser(
        prog="python -m tools.observe_tags", description=__doc__, allow_abbrev=False
    )
    modes = p.add_mutually_exclusive_group(required=True)
    modes.add_argument(
        "--label",
        type=Path,
        help="save the organizer's independent reference in a new private file",
    )
    modes.add_argument(
        "--compare", type=Path, help="measure both passes against a private reference"
    )
    modes.add_argument(
        "--manual-only",
        type=Path,
        metavar="ANSWERS",
        help="measure one guided manual pass against a private reference",
    )
    modes.add_argument(
        "--verify-labels",
        type=Path,
        metavar="ANSWERS",
        help="check a private reference against the clips in their original order",
    )
    modes.add_argument(
        "--check",
        action="store_true",
        help="exercise all three passes headlessly with generated media",
    )
    p.add_argument(
        "--coverage",
        action="store_true",
        help="include aggregate keyword coverage with --verify-labels",
    )
    p.add_argument("--model", choices=(*MODELS, routing.AUTO))
    p.add_argument(
        "--auto-policy",
        choices=routing.POLICIES,
        help=f"routing policy for gemma4-auto (default {routing.POLICY})",
    )
    p.add_argument("--first", choices=("manual", "assisted"))
    p.add_argument(
        "--sample-memory", action="store_true", help="sample process-tree RSS during timed passes"
    )
    p.add_argument(
        "--measure-search",
        action="store_true",
        help="time offline search verification for each pass",
    )
    p.add_argument(
        "--report", type=Path, metavar="PATH", help="save the aggregate to a new private file"
    )
    p.add_argument("--summary", action="store_true", help="print a human trial summary to stderr")
    p.add_argument("files", nargs="*", type=Path)
    args = p.parse_args()
    if args.coverage and not args.verify_labels:
        p.usage_error("--coverage requires --verify-labels.")
    if args.summary and not (args.compare or args.manual_only):
        p.usage_error("--summary requires --compare or --manual-only.")
    if not __debug__ or bool(args.files) == args.check:
        p.usage_error("Provide 3–8 short MP4 or LRF files, or use --check alone with a model.")
    if args.sample_memory and (args.label or args.verify_labels):
        p.usage_error("--sample-memory requires --compare or --check or --manual-only.")
    if args.measure_search and (args.label or args.verify_labels):
        p.usage_error("--measure-search requires --compare or --check or --manual-only.")
    if args.report and (args.label or args.verify_labels):
        p.usage_error("--report requires --compare or --check or --manual-only.")
    if args.label:
        if args.model or args.first or args.auto_policy:
            p.usage_error("Label independently, without a model, routing policy or review order.")
    elif args.verify_labels:
        if args.model or args.first or args.auto_policy:
            p.usage_error(
                "Use --verify-labels with the worksheet, ordered clips and optional --coverage."
            )
        try:
            result = verify_labels(args.verify_labels, args.files, coverage=args.coverage)
        except Exception:  # noqa: BLE001 - keep all input paths and worksheet data private
            raise SystemExit(
                "No result. Check the private worksheet and provide the same 3–8 distinct "
                "MP4 or LRF clips in their original order, up to 96 MiB total."
            ) from None
        print(json.dumps(result, indent=2, allow_nan=False))
        return
    elif args.manual_only:
        if args.model or args.first or args.auto_policy:
            p.usage_error("Use --manual-only without a model, routing policy or review order.")
    elif args.auto_policy and args.model != routing.AUTO:
        p.usage_error("--auto-policy requires --model gemma4-auto.")
    elif not args.model or not args.first:
        p.usage_error("Choose an installed local model and the first timed method.")
    result = run_with_report(args.report, files=args.files, run=lambda: _run_trial(args))
    print(json.dumps(result, indent=2, allow_nan=False))
    if args.summary:
        print_summary(result)


def _run_trial(args):
    if args.sample_memory:
        require_sampler()
    try:
        from playwright.sync_api import sync_playwright

        if args.label:
            # The file goes to the folder checked here, also if a link in the path changes later.
            args.label = private_target(args.label, *{p.resolve().parent for p in args.files})
        with tempfile.TemporaryDirectory(
            prefix="pyvidsort-tags-", dir="/private/tmp" if sys.platform == "darwin" else "/tmp"
        ) as folder:
            base = Path(folder)
            if args.check:
                generate(base / "generated")
                args.files = sorted((base / "generated").glob("*.LRF"))
            sources = inputs(args.files)
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    headless=args.check, executable_path=os.getenv("CHROME_PATH")
                )
                try:
                    return trial(base, browser, sources, args)
                finally:
                    browser.close()
    except PrivateFileError as exc:
        raise SystemExit(f"No result. {exc}") from None
    except Exception:  # noqa: BLE001 - keep all trial data and temporary URLs private
        if getattr(args, "manual_only", None):
            raise SystemExit(
                "No result. Check the clips, worksheet and browser privately."
            ) from None
        raise SystemExit(
            "No result. Check the clips, worksheet, browser and local model privately."
        ) from None


if __name__ == "__main__":
    main()
