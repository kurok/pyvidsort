"""A single bounded set of adaptive pair reports per volume, without frame data."""

import hashlib
import json

from .edit_windows import SOFTWARE

MODE = "adaptive:1"
MAX_BYTES = 1 << 20


def digest(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def key(records, pairs, *, decoder_request=SOFTWARE):
    # The order of the pairs binds each stored report to its endpoints. A
    # rescan can remove individual signatures, so require a row for every clip.
    fingerprint = hashlib.sha256()
    if decoder_request != SOFTWARE:
        fingerprint.update(f"decoder_request={decoder_request}\0".encode("ascii"))
    for path, row in records.items():
        identity = [
            path,
            row["stamp"],
            row["lrf"],
            row["source"],
            row["duration"],
            row["ffmpeg_version"],
        ]
        fingerprint.update(json.dumps(identity, sort_keys=True).encode("ascii"))
    for pair in pairs:
        candidate = [pair["paths"], pair["matched"], pair["samples"]]
        fingerprint.update(json.dumps(candidate).encode("ascii"))
    return fingerprint.hexdigest()


def read(db, name, records, fingerprint):
    rows = db.execute(
        """SELECT path,CAST(cache_key AS BLOB) cache_key,CAST(features AS BLOB) features
           FROM signatures WHERE root=? AND mode=? ORDER BY path""",
        (name, MODE),
    )
    # Bound the amount read even if a previous candidate selection was larger.
    payload = None
    for path in records:
        row = rows.fetchone()
        if not row or row["path"] != path:
            return None
        if payload is None:
            payload = row["features"]
            if not payload.isascii() or len(payload) > MAX_BYTES:
                return None
            payload = payload.decode("ascii")
            expected = (fingerprint + ":" + digest(payload)).encode("ascii")
        if row["cache_key"] != expected:
            return None
    if rows.fetchone() is None:
        return json.loads(payload)
    return None


def clear(db, name):
    db.execute("DELETE FROM signatures WHERE root=? AND mode=?", (name, MODE))


def write(db, name, records, fingerprint, reports):
    encoder = json.JSONEncoder(separators=(",", ":"), allow_nan=False)
    data = bytearray()
    for part in encoder.iterencode(reports):
        if len(data) + len(part) > MAX_BYTES:
            return
        data.extend(part.encode("ascii"))
    payload = data.decode("ascii")
    cache_key = fingerprint + ":" + digest(payload)
    with db:
        clear(db, name)
        db.executemany(
            "INSERT INTO signatures VALUES (?,?,?,?,?)",
            (
                (name, path, MODE, cache_key, payload if i == 0 else "{}")
                for i, path in enumerate(records)
            ),
        )
