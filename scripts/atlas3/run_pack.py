"""Build the local, immutable v1 run index. No network access or publication."""

import argparse
import gzip
import hashlib
import itertools
import json
import sqlite3
import struct
import tempfile
import zlib
from collections import defaultdict
from contextlib import closing
from pathlib import Path

import static_runs
from build import PAGE, shuffle
from static_runs import graphemes_of

BLOCKS = 1024
REACH = 7
MAX_BLOCK = 1 << 20


def varint(out, n):
    if not 0 <= n < 2**53:
        raise ValueError("integer outside the reader's exact range")
    while n >= 128:
        out.append(128 | (n & 127))
        n >>= 7
    out.append(n)


def delta(out, n):
    varint(out, n * 2 if n >= 0 else -2 * n - 1)


def utf8(text):
    if "\0" in text:
        raise ValueError("embedded NUL in run")
    return text.encode()


def characters(text):
    """One IDS is one member, even if its spelling contains several ideographs."""
    if not text:
        return []
    if not any("⿰" <= ch <= "⿿" or ch in "㇯〾" for ch in text):
        return graphemes_of(text)
    from glyph_atlas.han_components import BINARY, TERNARY, TOKEN, UNARY

    units, need, current = [], 1, ""
    for token in TOKEN.findall(text):
        if len(token) == 1 and static_runs.joins(token) and not current and units:
            units[-1] += token
            continue
        current += token
        if len(token) == 1 and static_runs.joins(token):
            continue
        need += 1 if token in BINARY else 2 if token in TERNARY else 0 if token in UNARY else -1
        if not need:
            units.append(current)
            current, need = "", 1
    return units if not current else []


def windows(db, overlay):
    """Prefer catalogue replacements. Preserve the local mirror's written exceptions elsewhere."""
    if overlay and overlay.exists():
        static_runs.attach(db, overlay)
        return db.execute("""
          SELECT size,graphemes,hand,shuffle,first,second,third,book,NULL FROM runs r
          WHERE NOT EXISTS (SELECT 1 FROM overlay.replacements o WHERE (o.first,o.size)=(r.first,r.size))
          UNION ALL
          SELECT size,graphemes,hand,shuffle,first,second,third,book,text
          FROM overlay.replacements WHERE book IS NOT NULL ORDER BY 1,2,3,4,5""")
    return db.execute("SELECT size,graphemes,hand,shuffle,first,second,third,book,NULL "
                      "FROM runs ORDER BY size,graphemes,hand,shuffle,first")


def line_blocks(ahead, behind):
    # A corpus storage boundary can cut through a line. Each side needs the
    # crossing edge and up to six further edges to answer the maximum reach.
    extra = defaultdict(set)
    for first, second in ahead.items():
        if first // PAGE == second // PAGE:
            continue
        for page, step, node in ((first // PAGE, ahead, second), (second // PAGE, behind, first)):
            extra[page].add(first)
            for _ in range(REACH - 1):
                if node not in step:
                    break
                extra[page].add(node if step is ahead else step[node])
                node = step[node]
    def pages():
        for page, group in itertools.groupby(sorted(ahead), lambda c: c // PAGE):
            yield page, set(group) | extra.pop(page, set())
        yield from extra.items()

    for page, nodes in pages():
        last, buf = page * PAGE, bytearray()
        for crop in sorted(nodes):
            delta(buf, crop - last)
            delta(buf, ahead[crop] - crop)
            last = crop
        yield page, buf


def build(db, destination, overlay=None):
    written = {crop: utf8(char) for crop, char in db.execute("SELECT crop,char FROM run_written")}
    postings, counts = ([bytearray() for _ in range(BLOCKS)] for _ in range(2))
    ahead, behind = {}, {}
    total = 0
    for (size, key), group in itertools.groupby(windows(db, overlay), lambda r: r[:2]):
        if size not in (2, 3):
            raise ValueError("invalid run size")
        last, payload, n = 0, bytearray(), 0
        for _, _, hand, order, first, second, third, book, text in group:
            members = (first, second) if size == 2 else (first, second, third)
            if not all(members) or hand not in (0, 1, 2) or shuffle(first) != order:
                raise ValueError(f"invalid run at {first}")
            if size == 2:
                if first in ahead or second in behind:
                    raise ValueError(f"branching line at {first}")
                ahead[first], behind[second] = second, first
            if not key:
                continue
            delta(payload, first - last)
            last = first
            delta(payload, second - first)
            if size == 3:
                delta(payload, third - second)
            varint(payload, book * 4 + hand)
            forms = characters(text)
            heads = characters(key) if forms else []
            for i, member in enumerate(members):
                if len(forms) == len(heads) == size:
                    if forms[i] != heads[i]:
                        payload.extend(utf8(forms[i]))
                else:
                    payload.extend(written.get(member, b""))
                payload.append(0)
            n += 1
        if n:
            total += n
            raw = bytes([size]) + utf8(key)
            header = bytearray(raw + b"\0")
            varint(header, n)
            counts[zlib.crc32(key[0].encode()) % BLOCKS].extend(header)
            target = postings[zlib.crc32(raw) % BLOCKS]
            target.extend(header)
            target.extend(payload)

    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination, delete=False) as f:
        temp = Path(f.name)
        directory = bytearray()

        def write(block):
            if len(block) > MAX_BLOCK:
                raise ValueError("run block exceeds v1 decode budget")
            if block:
                f.write(gzip.compress(block, compresslevel=6, mtime=0))

        try:
            for section in (postings, counts):
                for block in section:
                    directory.extend(struct.pack("<I", f.tell()))
                    write(block)
                directory.extend(struct.pack("<I", f.tell()))
            for page, block in sorted(line_blocks(ahead, behind)):
                directory.extend(struct.pack("<II", page, f.tell()))
                write(block)
            offset = f.tell()
            directory.extend(struct.pack("<I", offset))
            if len(directory) > MAX_BLOCK:
                raise ValueError("run directory exceeds v1 decode budget")
            f.write(directory)
            f.flush()
            f.seek(0)
            digest = hashlib.file_digest(f, "sha256").hexdigest()
            temp.replace(destination / f"{digest}.bin")
        finally:
            temp.unlink(missing_ok=True)
    return {"shadow": f"{digest}:{offset}:{len(directory)}", "bytes": offset + len(directory),
            "postings": total, "edges": len(ahead)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mirror", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--overlay", type=Path)
    args = parser.parse_args()
    if args.overlay and not args.overlay.is_file():
        parser.error("missing static overlay")
    with closing(sqlite3.connect(f"file:{args.mirror}?mode=ro", uri=True)) as db:
        print(json.dumps(build(db, args.destination, args.overlay)))
