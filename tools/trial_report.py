"""Publish a private worksheet or aggregate trial result without overwriting another file."""

import json
import os
import secrets
from contextlib import contextmanager

from pyvidsort.exchange import MAX_FILE
from tools.benchmark_readonly import PrivateFileError, private_target
from tools.evaluate_review import require


def output_path(output, roots):
    return private_target(output, *roots.values())


@contextmanager
def destination(output, roots):
    output = output.absolute()
    target = output_path(output, roots)
    directory = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        identity = os.fstat(directory)

        def check():
            current = output_path(output, roots)
            require(current == target and os.path.samestat(identity, current.parent.stat()))

        def publish(labels):
            check()
            save(target.name, labels, directory=directory, check=check)

        check()
        yield publish
    finally:
        os.close(directory)


def save(path, labels, *, directory, check):
    raw = json.dumps(labels, indent=2, allow_nan=False).encode() + b"\n"
    require(len(raw) <= MAX_FILE)
    staging = f".worksheet-{secrets.token_hex(16)}.tmp"
    fd = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
    try:
        identity = os.fstat(fd)

        def owned():
            try:
                current = os.stat(staging, dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                return False
            return os.path.samestat(identity, current)

        try:
            with os.fdopen(fd, "wb", closefd=False) as file:
                if file.write(raw) != len(raw):
                    raise OSError("Incomplete worksheet write.")
                file.flush()
                os.fsync(fd)
            check()
            require(owned())
            os.link(
                staging, path, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False
            )
        finally:
            if owned():
                try:
                    os.unlink(staging, dir_fd=directory)
                except FileNotFoundError:
                    pass
    finally:
        os.close(fd)


def run_with_report(path, *, files=(), folders=(), run):
    """Check the destination before starting. Publish after the trial and its cleanup."""
    if path is None:
        return run()

    def source_roots():
        roots = {f: f.resolve(strict=True).parent for f in files}
        roots.update({folder: folder.resolve(strict=True) for folder in folders})
        return roots

    report = None
    running = False
    try:
        roots = source_roots()
        identities = {root: root.stat() for root in set(roots.values())}
        with destination(path, roots) as publish:
            running = True
            report = run()
            running = False
            # Neither a redirected alias nor a replacement at the old path is the original folder.
            require(source_roots() == roots)
            require(all(os.path.samestat(info, root.stat()) for root, info in identities.items()))
            publish(report)
    except Exception as exc:
        if running:
            raise
        if report is not None:
            print(json.dumps(report, indent=2, allow_nan=False))
            raise SystemExit(
                "Could not confirm the private report. Keep the JSON on stdout."
            ) from None
        if isinstance(exc, PrivateFileError):
            raise SystemExit(f"No result. {exc}") from None
        if isinstance(exc, FileExistsError):
            raise SystemExit("No result. Choose a new private report filename.") from None
        raise SystemExit("No result. Check the input and report folders privately.") from None
    return report
