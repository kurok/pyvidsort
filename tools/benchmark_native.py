"""Compare synthetic matching and edit-grid CPU time (python -m tools.benchmark_native)."""

import argparse
import random
from functools import partial
from statistics import median
from time import perf_counter, process_time
from unittest.mock import patch

from pyvidsort import edits, native, visual


def make_records(count, samples):
    rng = random.Random(34331)
    duration = 12.0
    records = []
    for index in range(count):
        if index % 20 == 1:
            frames = records[-1][2]
        else:
            frames = [
                ((sample + 0.5) * duration / samples, f"{rng.getrandbits(256):064x}")
                for sample in range(samples)
            ]
        records.append((duration, f"clip-{index:05d}", frames, 0, "original"))
    return records


def measure(operation, backend, repeats):
    cpu = []
    elapsed = []
    with patch.object(native, "backend", backend):
        expected = operation()
        for _ in range(repeats):
            start_cpu = process_time()
            start_elapsed = perf_counter()
            result = operation()
            elapsed.append(perf_counter() - start_elapsed)
            cpu.append(process_time() - start_cpu)
            if result != expected:
                raise AssertionError("Repeated calls produced different results")
    return expected, median(cpu), median(elapsed)


def compare(label, operation, backend, repeats):
    result, cpu, elapsed = measure(operation, None, repeats)
    print(f"{label} fallback  CPU {cpu * 1000:.3f} ms  elapsed {elapsed * 1000:.3f} ms")
    if backend is not None:
        accelerated, cpu, elapsed = measure(operation, backend, repeats)
        if result != accelerated:
            raise AssertionError(f"{label}: native and fallback results differ")
        print(f"{label} native    CPU {cpu * 1000:.3f} ms  elapsed {elapsed * 1000:.3f} ms")
        print(f"{label} exact result equality verified")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clips", type=int, default=1000, help="synthetic clips (2–5000)")
    parser.add_argument("--repeats", type=int, default=5, help="timed calls per backend (1–20)")
    args = parser.parse_args(argv)
    if not 2 <= args.clips <= 5000:
        parser.error("--clips must be between 2 and 5000")
    if not 1 <= args.repeats <= 20:
        parser.error("--repeats must be between 1 and 20")

    backend = native.backend
    if backend is None:
        print("Native extension unavailable. Timing the Python fallback only.")
    print(f"Median of {args.repeats} timed calls per operation")
    expected_tested = sum(min(index, 64) for index in range(args.clips))
    expected_truncated = max(0, args.clips - 65)
    expected_pairs = (args.clips + 18) // 20
    for samples in (3, 5):
        records = make_records(args.clips, samples)
        pairs, tested, truncated = compare(
            f"Matching {samples} samples",
            partial(visual.match_pairs, records, samples),
            backend,
            args.repeats,
        )
        if (len(pairs), tested, truncated) != (expected_pairs, expected_tested, expected_truncated):
            raise AssertionError("Unexpected synthetic matches or comparison bounds")
        print(
            f"{args.clips:,} clips, {tested:,} candidate comparisons, "
            f"{len(pairs):,} detected pairs, {truncated:,} clips with truncated comparisons"
        )

    data = random.Random(48227).randbytes(256 * 64)
    result = compare("256 edit grids", lambda: edits.signatures(data), backend, args.repeats)
    if not isinstance(result, bytes) or len(result) != 256 * edits.FRAME.size:
        raise AssertionError("Unexpected packed signature size")


if __name__ == "__main__":
    main()
