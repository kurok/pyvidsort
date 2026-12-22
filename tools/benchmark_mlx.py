"""Try one generated LRF using an existing MLX model. Accept no media paths."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from pyvidsort.cli import parser, run
from pyvidsort.mlx_runtime import MODELS
from tools.benchmark_similarity import state


def trial(base, args):
    root, home = base / "clips", base / "work"
    root.mkdir()
    for ext, size in (("mp4", "480x270"), ("LRF", "224x126")):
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
                f"testsrc2=s={size}:r=10:d=4",
                "-c:v",
                "libx264",
                "-threads",
                "1",
                "-g",
                "20",
                "-f",
                "mp4",
                str(root / f"trial.{ext}"),
            ],
            check=True,
        )
    before = state(root)

    def invoke(*parts):
        data = run(parser().parse_args([*map(str, parts), "--work-dir", str(home)]))
        if data.get("errors") or (parts[0] == "suggest-tags" and data.get("skipped")):
            raise SystemExit("Trial stopped. Check model, local runtime and budgets privately.")
        return data

    volume = ["--volume", "Trial"]
    scan = invoke("scan", root, *volume, "--profile", "light")
    assert scan["lrf"]["paired"] == 1
    uid = invoke("find", *volume)["items"][0]["id"]
    invoke("decide", uid, "--keep")
    stages = {}

    def job(name, mode):
        result = invoke(
            "suggest-tags",
            *volume,
            "--model",
            args.model,
            "--frames",
            1,
            "--clip",
            uid,
            "--limit",
            1,
            "--max-seconds",
            90,
            "--max-mib",
            args.max_mib,
            "--max-bytes",
            0,
            mode,
        )
        assert result["runtime_released"] and result["metrics"]["sampled_frames"] == 0
        stages[name] = {
            k: result.get(k)
            for k in (
                "runtime_version",
                "model_bytes",
                "estimated_mib",
                "runtime_released",
                "runtime_memory",
                "mlx_peak_bytes",
                "metrics",
                "reused_frames",
                "analyzed",
                "proposed",
                "reused",
            )
        }
        return result

    preview = job("preview", "--preview")
    assert preview["fits"] and not preview["applied"]
    if args.apply:
        samples = invoke("analyze", *volume, "--cache-samples", "--cache-mib", 1)
        assert samples["sources"] == {"lrf": 1}
        result = job("first", "--apply")
        assert result["digest"] == preview["digest"]
        assert result["analyzed"] == result["reused_frames"] == 1
        rows = invoke("suggestions", "list", *volume)["proposals"]
        assert len(rows) == result["proposed"]
        for row in rows:
            assert row["state"] == "pending"
            assert row["evidence"]["moments"][0]["source"] == "lrf"
            assert row["evidence"]["digest"] == result["digest"]
        repeat = job("repeat", "--apply")
        assert repeat["reused"] == 1 and repeat["analyzed"] == 0
        assert not invoke("find", *volume)["items"][0]["data"]["keywords"]
    assert before == state(root)
    return {"model": args.model, "generated": True, "source_changes": 0, "stages": stages}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model", choices=MODELS, default="gemma4-fast")
    p.add_argument("--max-mib", type=int, default=8192)
    p.add_argument("--apply", action="store_true", help="enable one local picture request")
    args = p.parse_args()
    if not __debug__:
        raise SystemExit("Run with assertions enabled.")
    with tempfile.TemporaryDirectory() as folder:
        print(json.dumps(trial(Path(folder).resolve(), args), indent=2))


if __name__ == "__main__":
    main()
