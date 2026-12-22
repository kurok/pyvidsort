"""Compare sample extraction paths on generated videos without a model."""

import json
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

from pyvidsort import local_model
from pyvidsort.cli import parser, run
from tools.benchmark_similarity import state


def generate(root):
    root.mkdir()
    for n in range(4):
        for ext, size in (("mp4", "960x540"), ("LRF", "320x180")):
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-n",
                    "-f",
                    "lavfi",
                    "-i",
                    f"testsrc2=s={size}:r=10:d=8,hue=h={n * 45}",
                    "-threads",
                    "1",
                    "-c:v",
                    "libx264",
                    "-g",
                    "20",
                    "-f",
                    "mp4",
                    str(root / f"take-{n}.{ext}"),
                ],
                check=True,
            )


def trial(root, work, retain):
    cli = parser()

    def invoke(*args):
        result = run(cli.parse_args([*map(str, args), "--work-dir", str(work)]))
        assert not result.get("errors"), result.get("errors")
        return result

    volume = ["--volume", "Trial"]
    invoke("scan", root, *volume, "--profile", "light")
    for item in invoke("find", *volume)["items"]:
        invoke("decide", item["id"], "--keep")
    flags = ["--cache-samples", "--cache-mib", "1"] if retain else []
    analysis = invoke("analyze", *volume, *flags)
    assert analysis["sources"] == {"lrf": 4}
    name = "gemma3:4b"
    with patch.object(local_model, "local") as service:
        runtime = service.return_value.__enter__.return_value
        runtime.inspect.return_value = {"model": name, "digest": "a" * 64, "fits": True}
        runtime.predict.return_value = {"boat": "subjects"}
        tags = invoke("suggest-tags", *volume, "--model", name, "--frames", 2, "--apply")
        assert tags["analyzed"] == 4 and runtime.predict.call_count == 8
    moments = [
        row["evidence"]["moments"] for row in invoke("suggestions", "list", *volume)["proposals"]
    ]
    assert tags["reused_frames"] == (8 if retain else 0)
    assert tags["metrics"]["sampled_frames"] == (0 if retain else 8)
    stats = invoke("catalog", "stats")
    return {
        "analysis": analysis["metrics"],
        "tag_input": tags["metrics"],
        "reused_frames": tags["reused_frames"],
        "reused_frame_bytes": tags["reused_frame_bytes"],
        "cache_bytes": stats["cache_bytes"],
        "catalog_bytes": stats["database_bytes"],
    }, (analysis["coverage"], moments)


def main():
    if not __debug__:
        raise SystemExit("Use assertions for this benchmark.")
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder).resolve()
        root = base / "media"
        generate(root)
        before = state(root)
        output = {"clips": 4, "model": "simulated", "runs": []}
        baseline = None
        for i in range(4):
            # Alternate which path gets the benefit of the OS page cache.
            result = {}
            for retain in (False, True) if i % 2 == 0 else (True, False):
                name = "cached" if retain else "plain"
                result[name], evidence = trial(root, base / f"{i}-{name}", retain)
                if baseline is None:
                    baseline = evidence
                assert evidence == baseline
            output["runs"].append(result)
        assert before == state(root)
        output.update(source_changes=0, matching_times=True)
        print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
