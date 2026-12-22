"""Time offline search over an isolated synthetic catalog. No source media needed."""

import json
import tempfile
import time
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from pyvidsort import catalog, library


def benchmark(home, size=10000):
    root = home / "empty"
    root.mkdir()
    work = home / "work"
    with closing(catalog.connect(work)) as index, library.connect(work) as db:
        with index, db:
            for name in ("one", "two"):
                generation, device, inode, _ = catalog.begin(index, name, root, False)
                index.execute("UPDATE roots SET complete=1 WHERE name=?", (name,))
                row = index.execute("SELECT * FROM roots WHERE name=?", (name,)).fetchone()
                for i in range(size // 2):
                    path = f"shoot/clip-{i:06d}.mp4"
                    stamp = json.dumps([device, inode + i, 4096, i, i, 1])
                    uid = library.clip_id(row, path, stamp)
                    index.execute(
                        """INSERT INTO clips(root,path,generation,size,stamp,protections,companions,metadata)
                          VALUES(?,?,?,4096,?,'[]','[]','{"duration":"7","streams":[]}')""",
                        (name, path, generation, stamp),
                    )
                    if i % 100 == 0:
                        meta = {**library.EMPTY, "keywords": ["wide", "sunset"], "rating": 4}
                        db.execute(
                            "INSERT INTO library VALUES(?,?,?,1,0,?)",
                            (uid, name, path, json.dumps(meta)),
                        )
                        db.executemany(
                            "INSERT INTO labels VALUES(?,?)", [(k, uid) for k in meta["keywords"]]
                        )
        root.rmdir()
        query = {"tag": ["sunset", "WIDE"], "include_offline": True, "rating_min": 4}
        with patch("pyvidsort.media.open_checked", side_effect=AssertionError):
            for label, filters in (
                ("text", {"include_offline": True, "search": "clip-000100"}),
                ("tags", query),
                ("tags-repeat", query),
            ):
                started = time.monotonic()
                rows = library.records(index, db, filters)
                duration = time.monotonic() - started
                assert len(rows) == (2 if label == "text" else size // 100)
                assert {r["volume"] for r in rows} == {"one", "two"} and not any(
                    r["online"] for r in rows
                )
                print(label, len(rows), round(duration * 1000, 3), "ms")
        print(
            "catalog",
            (work / "catalog.sqlite").stat().st_size,
            "review",
            (work / "review.sqlite").stat().st_size,
        )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        benchmark(Path(folder).resolve())
