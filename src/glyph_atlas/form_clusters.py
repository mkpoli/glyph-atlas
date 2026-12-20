"""Cluster glyphs by shape within each character family, for form assignment.

Some corpora transcribe every form of a family under one code point: a hentaigana は and the
波-derived は are both U+306F, CODH transcribes 假 as 仮, and a transcriber may write 倣 for a
glyph drawn as 仿. The glyphs of those corpora (`CORPORA`) are pooled per family, so one set of
clusters covers a family across all of them. A family is a grapheme family, or a kanji and its
異体字 (`family_of`). Within each family that has more than one member, the glyphs are embedded with the character classifier's
penultimate features and grouped by spherical k-means. A cluster is a proposal of shape, never an
identity; a person names its form.

A glyph is clustered when its pixels are on disk: a held page scan and its box, or a pre-cut crop.
The others wait for their pages to be harvested; the manifest counts them.

One run writes `<out>/<revision>/`:

- `units.parquet`: one row per clustered glyph, with its family, cluster, similarity to the
  cluster centre and rank by that similarity (0 is the most central).
- `clusters.json`: per family, its members and its clusters, largest first, each with the ids of
  its most central glyphs.
- `embeddings.npy`: the float16 unit vectors, row-aligned with `units.parquet`.
- `manifest.json`: the inputs the revision is derived from.
- `neighbours.json`: per family, its clusters ordered so that similar shapes are adjacent, the
  similarity of each adjacent pair, and each cluster's most similar other cluster.

`<out>/current` then points at the revision.
"""
from __future__ import annotations

import gc
import hashlib
import itertools
import json
import math
import os
import shutil
from collections import defaultdict, deque
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from functools import cache, partial
from multiprocessing import get_context
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from . import drawn_forms, refs

#: Glyphs whose family has fewer members than this are left to per-glyph review.
MIN_FAMILY_UNITS = 12
#: Most clusters a family is split into, however large it is.
MAX_CLUSTERS = 48
#: Most central glyphs listed per cluster.
REPRESENTATIVES = 24
METHOD = "classifier-penultimate/spherical-kmeans-v1"
#: Corpora whose labels never record which form a glyph takes: none of their 1.59M labels uses a
#: hentaigana code point (checked 2026-09-25), and a kana glyph carries only its modern kana. The CODH
#: and HI Lab source records say so; Honkoku-Lines and the Ainu records align transcriptions from
#: みんなで翻刻, whose labels show the same. 古活字 records each kana's 字母 (4,417 hentaigana labels)
#: and HNG sorts each character by 字体 itself, so neither is clustered.
CORPORA = ("codh-full", "hilab", "honkoku-lines", "ainu-records")


def cluster_count(n: int) -> int:
    """How many clusters a family of `n` glyphs is split into."""
    if n < MIN_FAMILY_UNITS:
        return 1
    return max(2, min(MAX_CLUSTERS, round(math.sqrt(n) / 4)))


#: Most forms a kanji family offers: its own character and the best-attested variants.
MAX_VARIANT_FORMS = 16


def family_of(code_point: str | None) -> dict | None:
    """The family whose forms a glyph labelled `code_point` may take, when it has more than one.

    A kana, or a kanji of a curated 新字/旧字 pair, keeps its grapheme family: the corpora write
    every member under one code point. Any other kanji is a family of its own, keyed by its code
    point, whose forms are the character and its one-step variants in data/vocab/kanji-variants.tsv
    (`refs.variants`), most-attested first and at most MAX_VARIANT_FORMS. A glyph labelled 倣 may
    thus be named 仿; one labelled 仿 is in 仿's own family.
    """
    info = refs.grapheme_info(code_point) if code_point else None
    if not info or refs.is_small_seal(refs.to_char(code_point)):
        return None
    # A small seal character is a member no transcription writes under its Han character, so it is no
    # form of a cluster, and one has no family of its own here.
    members = refs.transcribed(info["members"])
    # A drawn form is a member that makes no family: a kanji alone but for its drawn forms keeps the
    # family of its variants, with them.
    drawn = [member for member in members if drawn_forms.drawn(member["char"])]
    if len(members) - len(drawn) > 1:
        return info if len(members) == len(info["members"]) else {
            **info, "members": members, "character_count": len(members),
            "label": " = ".join(member["char"] for member in members)}
    if info.get("script") != "han" or len(code_point.split()) != 1:
        return None
    found = refs.variants(info["char"])[: MAX_VARIANT_FORMS - 1]
    if not found and not drawn:
        return None
    members = [{"code_point": code_point, "char": info["char"]}]
    members += [{"code_point": refs.to_code_point(char), "char": char, "sources": list(sources)}
                for char, sources in found]
    members += drawn
    return {**info, "label": " ~ ".join(member["char"] for member in members), "members": members,
            "character_count": len(members), "relation": "kanji-variants"}


def _digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _corpora(root: Path) -> list:
    from .corpus import sources

    found = {corpus.name: corpus for corpus in sources.discover(root)}
    return [found[name] for name in CORPORA if name in found and found[name].parquet_files("units")]


def units_stamp(root: Path) -> tuple:
    """Changes whenever a clustered corpus's units change."""
    return tuple((str(path), path.stat().st_mtime_ns, path.stat().st_size)
                 for corpus in _corpora(root) for path in corpus.parquet_files("units"))


def glyphs(root: Path, wanted: set[str] | None = None, *, admission=None) -> Iterator[dict]:
    """Every character glyph of a multi-form family in `CORPORA`, or of those in `wanted`.

    Each is `{id, corpus, family, info, page, box, crop}`: a boxed glyph names its page image and
    its box as `(x, y, w, h)`, any other its pre-cut crop.
    """
    import pyarrow.compute as pc
    import pyarrow.dataset as ds

    from . import form_quality, forms

    decisions = admission.decisions if admission is not None else forms.resolved()
    for corpus in _corpora(root):
        if admission is not None:
            admission.corpus(corpus)
        pages = {}
        if corpus.parquet_files("pages"):
            table = ds.dataset([str(p) for p in corpus.parquet_files("pages")], format="parquet")
            pages = dict(zip(*table.to_table(columns=["id", "image"]).to_pydict().values(), strict=True))
        # Filtered in Arrow, so only candidate rows become Python objects.
        where = (pc.field("active") & (pc.field("kind") == "char")
                 & (pc.field("box").is_valid() | pc.field("crop").is_valid()))
        if wanted is not None:
            where &= pc.field("id").isin(pa.array(sorted(wanted), pa.string()))
        source = ds.dataset([str(p) for p in corpus.parquet_files("units")], format="parquet")
        quality = [name for name in ("document_id", "line_id", "review", "meta", "granularity", "group_id")
                   if admission is not None and name in source.schema.names]
        table = source.to_table(columns=["id", "page_id", "box", "crop", "unicode", *quality], filter=where)
        evidence = {name: table.column(name).to_pylist() for name in quality}
        # Box fields column by column: a struct per row as a Python dict costs more than the glyphs.
        box = table.column("box").combine_chunks()
        columns = [table.column(name).to_pylist() for name in ("id", "page_id", "crop", "unicode")]
        corners = [box.field(k).to_pylist() for k in "xywh"]
        valid = box.is_valid().to_pylist()
        for row, (identity, page_id, crop, unicode) in enumerate(zip(*columns, strict=True)):
            reassigned = (admission.reroute(identity, unicode) if admission is not None
                          else form_quality.reroute_decision(decisions.get(identity), unicode))
            info = reassigned if reassigned is not None else _family(unicode)
            if info is None:
                continue
            if admission is not None:
                source_row = {"id": identity, "unicode": unicode,
                              "box": dict(zip("xywh", (c[row] for c in corners), strict=True)) if valid[row] else None,
                              **{name: values[row] for name, values in evidence.items()}}
                if admission.assess(source_row, corpus.name):
                    continue
            page = pages.get(page_id) if valid[row] else None
            yield {"id": identity, "corpus": corpus.name, "family": info["code_point"], "info": info, "page": page,
                   "box": tuple(c[row] for c in corners) if page else None, "crop": None if page else crop}


@cache
def _family(code_point: str | None) -> dict | None:
    return family_of(code_point)


class Pixels:
    """Where a glyph's pixels are on disk: its page scan and `(x, y, w, h)`, or its crop file and None."""

    def __init__(self, root: Path):
        from . import images
        from .corpus.crops import CropResolver

        # HI Lab crops are extracted to `cache/hilab` beside the image cache, wherever that is.
        self.resolver = CropResolver(root, file_bases=(root, images.cache_root().parent, Path.cwd()))
        # Only found files are remembered, so a page harvested or a crop extracted later is found.
        self.pages: dict[tuple[str, str], Path] = {}

    def __call__(self, glyph: dict) -> tuple[Path, tuple[int, int, int, int] | None] | None:
        if glyph["box"]:
            key = (glyph["corpus"], glyph["page"])
            if key not in self.pages:
                found = self.resolver.page_image_path(glyph["page"], glyph["corpus"])
                if found is None:
                    return None
                self.pages[key] = found
            return self.pages[key], glyph["box"]
        path = self.resolver.archive_member_path(glyph["crop"])
        return (path, None) if path else None


def _crops(job: tuple[str, list[tuple[str, dict]]], size: int) -> tuple[list[str], np.ndarray | None]:
    """Cut every box of one page, preprocessed for the classifier at its size."""
    from PIL import Image

    from .classify import preprocess

    path, boxes = job
    with Image.open(path) as scan:
        scan = scan.convert("L")
        ids, arrays = [], []
        for identity, box in boxes:
            if box is None:
                # A pre-cut crop is the glyph whole.
                ids.append(identity)
                arrays.append(np.asarray(preprocess(scan, size=size), dtype=np.uint8))
                continue
            x, y, w, h = box
            right, bottom = min(scan.width, x + w), min(scan.height, y + h)
            if right <= x or bottom <= y:
                continue
            crop = scan.crop((x, y, right, bottom))
            ids.append(identity)
            arrays.append(np.asarray(preprocess(crop, size=size), dtype=np.uint8))
    return ids, np.stack(arrays) if arrays else None


class Encoder:
    """The classifier's penultimate features, as L2-normalised vectors."""

    def __init__(self, checkpoint: Path):
        import torch

        from .classify import load_checkpoint

        if not torch.cuda.is_available():
            raise RuntimeError("form clustering needs CUDA; run gpu-check")
        trained = load_checkpoint(checkpoint)
        self.size, self.classes, self.temperature = trained.size, trained.classes, trained.temperature
        self.model = trained.model.cuda()
        self.torch = torch

    def __call__(self, pixels: np.ndarray) -> np.ndarray:
        """The L2-normalised penultimate features, without running the classification head."""
        from .classify import MEAN, STD

        torch = self.torch
        with torch.inference_mode():
            x = torch.from_numpy(pixels).cuda().float().div_(255).sub_(MEAN).div_(STD)
            x = x[:, None].expand(-1, 3, -1, -1)
            use_bf16 = torch.cuda.is_bf16_supported()
            with torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=use_bf16):
                pooled = self.model.forward_features(x)
                features = self.model.forward_head(pooled, pre_logits=True)
            return torch.nn.functional.normalize(features.float(), dim=1).cpu().numpy()

    def classify(self, pixels: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """The features, and the calibrated class probabilities the classifier's head gives them."""
        from .classify import MEAN, STD

        torch = self.torch
        with torch.inference_mode():
            x = torch.from_numpy(pixels).cuda().float().div_(255).sub_(MEAN).div_(STD)
            x = x[:, None].expand(-1, 3, -1, -1)
            pooled = self.model.forward_features(x)
            features = self.model.forward_head(pooled, pre_logits=True)
            # Calibrated as the served export's `probs` are: the logits over the fitted temperature.
            probabilities = (self.model.forward_head(pooled).float() / self.temperature).softmax(1)
            return (torch.nn.functional.normalize(features.float(), dim=1).cpu().numpy(),
                    probabilities.cpu().numpy())


def _embed(jobs: list[tuple[str, list[tuple[str, dict]]]], encoder, *, size: int, workers: int,
           batch: int = 512) -> Iterator[tuple[list[str], Any]]:
    """Cut the glyphs of every job in worker processes at `size`, and run `encoder` over them a batch
    at a time."""
    pending_ids: list[str] = []
    pending: list[np.ndarray] = []
    if workers <= 0:
        stream = (_crops(job, size=size) for job in jobs)
        for ids, arrays in stream:
            if arrays is None:
                continue
            pending_ids.extend(ids)
            pending.append(arrays)
            if len(pending_ids) >= batch:
                yield pending_ids, encoder(np.concatenate(pending))
                pending_ids, pending = [], []
    else:
        # `spawn` avoids copy-on-write page faults over gigabytes of parent dicts across workers.
        with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
            for ids, arrays in _bounded_map(pool, partial(_crops, size=size), jobs, ahead=4 * workers):
                if arrays is None:
                    continue
                pending_ids.extend(ids)
                pending.append(arrays)
                if len(pending_ids) >= batch:
                    yield pending_ids, encoder(np.concatenate(pending))
                    pending_ids, pending = [], []
    if pending_ids:
        yield pending_ids, encoder(np.concatenate(pending))


def _bounded_map(pool: ProcessPoolExecutor, fn, jobs, *, ahead: int) -> Iterator:
    """`pool.map(fn, jobs)` with at most `ahead` jobs submitted and not yet consumed.

    `Executor.map` submits every job at once, so when the consumer is slower than the workers
    their finished results pile up in this process's memory until the run ends or runs out of it.
    """
    queued: deque = deque()
    for job in jobs:
        if len(queued) >= ahead:
            yield queued.popleft().result()
        queued.append(pool.submit(fn, job))
    while queued:
        yield queued.popleft().result()


def _file_jobs(located: dict[str, tuple[Path, tuple | None]]) -> list[tuple[str, list[tuple[str, dict | None]]]]:
    """One job per file on disk: a page scan with its boxes, or a crop file with none."""
    by_file: dict[str, list[tuple[str, tuple | None]]] = defaultdict(list)
    for identity, (path, box) in located.items():
        by_file[str(path)].append((identity, box))
    return sorted(by_file.items())


def _kmeans(x, k: int, seed: int):
    """Spherical k-means with k-means++ seeding, on the device `x` lives on."""
    import torch

    generator = torch.Generator(device=x.device).manual_seed(seed)
    centres = [x[int(torch.randint(len(x), (1,), generator=generator, device=x.device))]]
    closest = (1 - x @ centres[0]).clamp_min(0)
    for _ in range(1, k):
        weights = closest.square()
        index = int(torch.multinomial(weights / weights.sum(), 1, generator=generator)) if weights.sum() > 0 else 0
        centres.append(x[index])
        closest = torch.minimum(closest, (1 - x @ x[index]).clamp_min(0))
    c = torch.stack(centres)
    labels = None
    for _ in range(100):
        updated = (x @ c.T).argmax(1)
        if labels is not None and torch.equal(updated, labels):
            break
        labels = updated
        sums = torch.zeros_like(c).index_add_(0, labels, x)
        counts = torch.bincount(labels, minlength=k)
        c = torch.where(counts[:, None] > 0, torch.nn.functional.normalize(sums, dim=1), c)
    return labels, c


def _fingerprint(path: Path, box: tuple[int, int, int, int] | None, encoder_digest: str,
                 stats: dict[str, tuple[int, int]]) -> str:
    """What an embedding depends on, matching `similar.fingerprint` so caches share vectors."""
    key = str(path)
    cached = stats.get(key)
    if cached is None:
        st = os.stat(key)
        cached = (st.st_size, st.st_mtime_ns)
        stats[key] = cached
    raw = json.dumps([key, cached[0], cached[1], box, None, encoder_digest])
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def _reuse_from_cache(directory: Path, vectors_name: str, wanted: dict[str, str],
                      write_batch) -> set[str]:
    """Copy matching `(id, fingerprint)` vectors from `directory` via `write_batch(ids, vectors)`.

    Scans `units.parquet` in bounded record batches so large caches (such as `similar/current`)
    never materialise all rows in RAM.
    """
    units_path, vectors_path = directory / "units.parquet", directory / vectors_name
    if not wanted or not units_path.is_file() or not vectors_path.is_file():
        return set()
    pf = pq.ParquetFile(units_path)
    if "fingerprint" not in pf.schema_arrow.names:
        return set()
    source = np.load(vectors_path, mmap_mode="r")
    if source.ndim != 2 or source.shape[0] != pf.metadata.num_rows:
        return set()
    reused: set[str] = set()
    offset = 0
    for record_batch in pf.iter_batches(batch_size=65536, columns=["id", "fingerprint"]):
        b_ids = record_batch.column(0).to_pylist()
        b_prints = record_batch.column(1).to_pylist()
        matched_ids: list[str] = []
        matched_rows: list[int] = []
        for local_i, (identity, fp) in enumerate(zip(b_ids, b_prints, strict=True)):
            if wanted.get(identity) == fp and identity not in reused:
                reused.add(identity)
                matched_ids.append(identity)
                matched_rows.append(offset + local_i)
        offset += len(b_ids)
        for start in range(0, len(matched_rows), 4096):
            chunk_rows = matched_rows[start:start + 4096]
            chunk_ids = matched_ids[start:start + 4096]
            write_batch(chunk_ids, np.asarray(source[chunk_rows], dtype=np.float16))
    return reused


def run(root: Path, out: Path, *, checkpoint: Path, workers: int = 8, reviews: Path | None = None) -> dict:
    """Embed, cluster and publish one revision. `root` is the corpus root holding `CORPORA`."""
    from .form_quality import Admission

    admission = Admission(root, reviews)

    families: dict[str, dict] = {}
    family_of_unit: dict[str, str] = {}
    corpus_of_unit: dict[str, str] = {}
    located: dict[str, tuple[Path, tuple | None]] = {}
    pixels = Pixels(root)
    unheld = defaultdict(int)
    for glyph in glyphs(root, admission=admission):
        found = pixels(glyph)
        if found is None:
            unheld[glyph["corpus"]] += 1
            continue
        families.setdefault(glyph["family"], glyph["info"])
        family_of_unit[glyph["id"]] = glyph["family"]
        corpus_of_unit[glyph["id"]] = glyph["corpus"]
        located[glyph["id"]] = found

    checkpoint_digest = _digest(checkpoint)
    corpora = _corpora(root)
    # The glyphs whose pixels are on disk are an input too: a page harvested since the last run
    # brings its glyphs into a new revision.
    inputs = {"units": {corpus.name: [_digest(path) for path in corpus.parquet_files("units")] for corpus in corpora},
              "pages": {corpus.name: [_digest(path) for path in corpus.parquet_files("pages")] for corpus in corpora},
              "documents": {corpus.name: [_digest(path) for path in corpus.parquet_files("documents")]
                            for corpus in corpora},
              "admission": admission.inputs,
              "located": hashlib.sha256("\n".join(sorted(located)).encode()).hexdigest(),
              "checkpoint": checkpoint_digest,
              "vocab": _digest(Path(refs.__file__).parents[2] / "data/vocab/characters.tsv"),
              "variants": _digest(refs.VOCAB / refs.VARIANTS_TSV),
              "method": METHOD, "max_clusters": MAX_CLUSTERS, "min_family_units": MIN_FAMILY_UNITS}
    revision = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:16]
    target = out / revision
    if target.is_dir():
        write_neighbours(target)
        _point_current(out, revision)
        return {k: v for k, v in json.loads((target / "manifest.json").read_text()).items() if k != "inputs"}

    staging = out / f".{revision}.partial"
    # What an interrupted run of the same revision left behind is incomplete by construction.
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)

    ids: list[str] = []
    raw_path = staging / ".raw_embeddings.npy"
    raw_memmap = None
    written = 0
    total_located = len(located)
    reused_count = 0
    embedded_count = 0

    def _write_raw(batch_ids: list[str], batch_vectors: np.ndarray) -> None:
        nonlocal raw_memmap, written
        if not batch_ids:
            return
        if raw_memmap is None:
            raw_memmap = np.lib.format.open_memmap(
                raw_path, mode="w+", dtype=np.float16, shape=(total_located, batch_vectors.shape[1]))
        end = written + len(batch_ids)
        raw_memmap[written:end] = batch_vectors.astype(np.float16, copy=False)
        ids.extend(batch_ids)
        written = end

    stat_cache: dict[str, tuple[int, int]] = {}
    fingerprints = {identity: _fingerprint(path, box, checkpoint_digest, stat_cache)
                    for identity, (path, box) in located.items()}
    del stat_cache

    if located:
        import torch

        remaining = dict(fingerprints)
        for cache_dir, vectors_name in ((out / "current", "embeddings.npy"),
                                        (root / "similar" / "current", "vectors.npy")):
            if not remaining:
                break
            hit = _reuse_from_cache(cache_dir, vectors_name, remaining, _write_raw)
            reused_count += len(hit)
            for identity in hit:
                remaining.pop(identity, None)

        missing_jobs = _file_jobs({identity: located[identity] for identity in remaining})
        del located, remaining
        gc.collect()

        if missing_jobs:
            encoder = Encoder(checkpoint)
            for batch_ids, batch_vectors in _embed(missing_jobs, encoder, size=encoder.size, workers=workers):
                _write_raw(batch_ids, batch_vectors)
                embedded_count += len(batch_ids)
            del encoder
        del missing_jobs
    else:
        del located

    if raw_memmap is not None:
        raw_memmap.flush()

    rows = {"id": [], "family": [], "cluster": [], "similarity": [], "rank": [], "fingerprint": []}
    order: list[int] = []
    published = {}
    by_family: dict[str, list[int]] = defaultdict(list)
    for index, identity in enumerate(ids):
        by_family[family_of_unit[identity]].append(index)
    for family, indexes in sorted(by_family.items()):
        # Sort by glyph id so seeded k-means is independent of cache/embedding arrival order.
        indexes.sort(key=ids.__getitem__)
        x = torch.as_tensor(np.asarray(raw_memmap[indexes]), device="cuda").float()
        x = torch.nn.functional.normalize(x, dim=1)
        k = cluster_count(len(indexes))
        labels, centres = _kmeans(x, k, seed=int(hashlib.sha256(family.encode()).hexdigest()[:8], 16))
        similarity = (x * centres[labels]).sum(1)
        clusters = []
        for c in range(k):
            local = torch.where(labels == c)[0]
            if not len(local):
                continue
            ranked = local[torch.argsort(-similarity[local])].tolist()
            members = [ids[indexes[i]] for i in ranked]
            cluster_id = f"{family}:{hashlib.sha256(members[0].encode()).hexdigest()[:10]}"
            for rank, i in enumerate(ranked):
                row_idx = indexes[i]
                order.append(row_idx)
                identity = ids[row_idx]
                rows["id"].append(identity)
                rows["family"].append(family)
                rows["cluster"].append(cluster_id)
                rows["similarity"].append(round(float(similarity[i]), 5))
                rows["rank"].append(rank)
                rows["fingerprint"].append(fingerprints[identity])
            clusters.append({"id": cluster_id, "count": len(members),
                             "coherence": round(float(similarity[local].mean()), 5),
                             "representatives": members[:REPRESENTATIVES]})
        clusters.sort(key=lambda c: (-c["count"], c["id"]))
        for serial, cluster in enumerate(clusters, 1):
            cluster["label"] = f"Cluster {serial}"
        info = families[family]
        published[family] = {"family": family, "char": info["char"], "label": info["label"],
                             "members": info["members"], "count": len(indexes), "clusters": clusters}

    pq.write_table(pa.table(rows), staging / "units.parquet")
    if raw_memmap is not None and order:
        final_memmap = np.lib.format.open_memmap(
            staging / "embeddings.npy", mode="w+", dtype=np.float16,
            shape=(len(order), raw_memmap.shape[1]))
        for start in range(0, len(order), 4096):
            chunk = order[start:start + 4096]
            final_memmap[start:start + len(chunk)] = raw_memmap[chunk]
        final_memmap.flush()
        del final_memmap
    else:
        np.save(staging / "embeddings.npy", np.empty((0, 0), dtype=np.float16), allow_pickle=False)
    if raw_memmap is not None:
        del raw_memmap
    raw_path.unlink(missing_ok=True)
    (staging / "clusters.json").write_text(json.dumps(
        {"revision": revision, "method": METHOD, "families": published}, ensure_ascii=False, indent=1) + "\n")
    by_corpus = defaultdict(int)
    for identity in ids:
        by_corpus[corpus_of_unit[identity]] += 1
    summary = {"revision": revision, "families": len(published), "units": len(ids),
               "clusters": sum(len(f["clusters"]) for f in published.values()),
               "reused": reused_count, "embedded": embedded_count,
               "by_corpus": dict(sorted(by_corpus.items())), "unheld": dict(sorted(unheld.items()))}
    (staging / "quality.json").write_text(json.dumps(admission.report(), ensure_ascii=False, indent=1) + "\n")
    (staging / "manifest.json").write_text(json.dumps({**summary, "inputs": inputs}, indent=1) + "\n")
    os.replace(staging, target)
    write_neighbours(target)
    _point_current(out, revision)
    return summary


def shape_order(centres: np.ndarray) -> list[int]:
    """An order of unit-length centres in which similar ones sit next to each other.

    Average-linkage merging; each merge joins two runs end to end, turned so that their closest
    ends meet. A family has at most `MAX_CLUSTERS` centres, so the quadratic loop is cheap.
    """
    similarity = centres @ centres.T
    runs = [[i] for i in range(len(centres))]
    while len(runs) > 1:
        best = None
        for a in range(len(runs)):
            for b in range(a + 1, len(runs)):
                score = float(similarity[np.ix_(runs[a], runs[b])].mean())
                if best is None or score > best[0]:
                    best = (score, a, b)
        _, a, b = best
        left, right = runs[a], runs[b]
        joins = [(left, right), (left, right[::-1]), (left[::-1], right), (left[::-1], right[::-1])]
        first, second = max(joins, key=lambda pair: similarity[pair[0][-1], pair[1][0]])
        runs = [run for i, run in enumerate(runs) if i not in (a, b)] + [first + second]
    return runs[0] if runs else []


def changed_inputs(root: Path, manifest: dict) -> list[str]:
    """The corpus tables that differ from the ones `manifest` was clustered from, as `units codh-full`."""
    corpora = _corpora(root)
    changed = []
    for name in ("units", "pages"):
        was = manifest.get("inputs", {}).get(name, {})
        now = {c.name: [_digest(p) for p in c.parquet_files(name)] for c in corpora}
        changed += [f"{name} {corpus}" for corpus in sorted(set(was) | set(now)) if was.get(corpus) != now.get(corpus)]
    return changed


def clean(root: Path, source: Path, out: Path, *, reviews: Path | None = None) -> dict:
    """Remove unsafe members from an existing clustering, preserving its shape proposals.

    No inference is needed. Scores still refer to the original cluster centres.
    Source tables must match the embeddings' manifest; changed crops need a fresh run.
    The source revision and all decisions remain available for undo and inspection.
    """
    from .form_quality import Admission, digest

    original = json.loads((source / "manifest.json").read_text())
    corpora = _corpora(root)
    changed = changed_inputs(root, original)
    if changed:
        raise ValueError(f"The {changed[0].split()[0]} changed since clustering; run `atlas forms cluster` with the new crops")
    data = json.loads((source / "clusters.json").read_text())
    table = pq.read_table(source / "units.parquet")
    ids = table.column("id").to_pylist()
    if len(set(ids)) != len(ids):
        raise ValueError("The source clustering contains duplicate glyph ids")
    embeddings = np.load(source / "embeddings.npy", mmap_mode="r")
    if len(embeddings) != len(ids):
        raise ValueError("The source embeddings are not aligned with the glyph table")
    admission = Admission(root, reviews)
    eligible = {g["id"]: g["family"] for g in glyphs(root, set(ids), admission=admission)}
    missing = set(ids) - eligible.keys() - admission.excluded.keys()
    if missing:
        raise ValueError(f"{len(missing)} clustered glyphs no longer resolve to their source; rebuild the clustering")
    source_families = table.column("family").to_pylist()
    indexes = [i for i, (identity, family) in enumerate(zip(ids, source_families, strict=True))
               if eligible.get(identity) == family]
    inputs = {**original["inputs"], "admission": admission.inputs,
              "documents": {c.name: [_digest(p) for p in c.parquet_files("documents")] for c in corpora},
              "parent_revision": data["revision"], "retained": digest(sorted(ids[i] for i in indexes)),
              "filter_method": "preserve-clusters-v2"}
    revision = digest(inputs)[:16]
    target = out / revision
    if target.resolve() == source.resolve():
        raise ValueError("The filtered revision must differ from its source")
    filtered = table.take(pa.array(indexes, pa.int64())).to_pydict()
    members = defaultdict(list)
    for index, cluster in enumerate(filtered["cluster"]):
        members[cluster].append(index)
    families = {}
    for family, value in data["families"].items():
        clusters = []
        for cluster in value["clusters"]:
            kept = members.get(cluster["id"], [])
            if not kept:
                continue
            for rank, index in enumerate(kept):
                filtered["rank"][index] = rank
            clusters.append({**cluster, "count": len(kept),
                             "coherence": round(sum(filtered["similarity"][i] for i in kept) / len(kept), 5),
                             "representatives": [filtered["id"][i] for i in kept[:REPRESENTATIVES]]})
        if clusters:
            clusters.sort(key=lambda c: (-c["count"], c["id"]))
            families[family] = {**value, "count": sum(c["count"] for c in clusters), "clusters": clusters}
    summary = {"revision": revision, "families": len(families), "units": len(indexes),
               "clusters": len(members), "excluded": len(ids) - len(indexes), "parent_revision": data["revision"]}
    out.mkdir(parents=True, exist_ok=True)
    staging = out / f".{revision}.partial"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir()
    pq.write_table(pa.Table.from_pydict(filtered, schema=table.schema), staging / "units.parquet")
    # Copy bounded batches; advanced indexing over all embeddings would materialise gigabytes.
    matrix = np.lib.format.open_memmap(staging / "embeddings.npy", mode="w+", dtype=embeddings.dtype,
                                      shape=(len(indexes), *embeddings.shape[1:]))
    for start in range(0, len(indexes), 4096):
        matrix[start:start + 4096] = embeddings[indexes[start:start + 4096]]
    matrix.flush()
    del matrix
    (staging / "clusters.json").write_text(json.dumps(
        {**data, "revision": revision, "families": families,
         "parents": [data["revision"], *data.get("parents", [])]}, ensure_ascii=False, indent=1) + "\n")
    (staging / "manifest.json").write_text(json.dumps({**summary, "inputs": inputs}, indent=1) + "\n")
    (staging / "quality.json").write_text(json.dumps(admission.report(), ensure_ascii=False, indent=1) + "\n")
    reassigned = {identity: f"reassigned:{eligible[identity]}"
                  for identity, family in zip(ids, source_families, strict=True)
                  if identity in eligible and eligible[identity] != family}
    with (staging / "exclusions.jsonl").open("w") as handle:
        for identity, reason in sorted({**admission.excluded, **reassigned}.items()):
            handle.write(json.dumps({"id": identity, "reason": reason}) + "\n")
    # A filtered revision starts in size order. Shape neighbours can be recomputed later;
    # neighbours from the parent would refer to removed clusters and old centroids.
    if target.exists():
        shutil.rmtree(staging)
    else:
        os.replace(staging, target)
    _point_current(out, revision)
    return summary


def write_neighbours(directory: Path) -> Path:
    """Write `neighbours.json` beside a clustering: per family, its clusters in shape order.

    The centres are the normalised means of each cluster's embeddings, which `run` stores
    row-aligned with `units.parquet`; a clustering written before this file existed gets it here.
    """
    target = directory / "neighbours.json"
    if target.is_file():
        return target
    table = pq.read_table(directory / "units.parquet", columns=["family", "cluster"]).to_pydict()
    vectors = np.load(directory / "embeddings.npy", mmap_mode="r")
    rows: dict[str, list[int]] = defaultdict(list)
    family_of_cluster = {}
    for index, (family, cluster) in enumerate(zip(table["family"], table["cluster"], strict=True)):
        rows[cluster].append(index)
        family_of_cluster[cluster] = family
    by_family: dict[str, list[str]] = defaultdict(list)
    for cluster in rows:
        by_family[family_of_cluster[cluster]].append(cluster)
    result = {}
    for family, clusters in sorted(by_family.items()):
        clusters.sort()
        centres = np.stack([vectors[rows[c]].astype(np.float32).mean(0) for c in clusters])
        centres /= np.linalg.norm(centres, axis=1, keepdims=True)
        order = shape_order(centres)
        similarity = centres @ centres.T
        np.fill_diagonal(similarity, -1)
        result[family] = {"order": [clusters[i] for i in order],
                          "adjacent": [round(float(similarity[a, b]), 4) for a, b in itertools.pairwise(order)],
                          "nearest": {clusters[i]: {"id": clusters[int(similarity[i].argmax())],
                                                    "similarity": round(float(similarity[i].max()), 4)}
                                      for i in range(len(clusters)) if len(clusters) > 1}}
    staging = directory / ".neighbours.json.next"
    staging.write_text(json.dumps(result, indent=1) + "\n")
    os.replace(staging, target)
    return target


def _point_current(out: Path, revision: str) -> None:
    link = out / ".current.next"
    link.unlink(missing_ok=True)
    link.symlink_to(revision)
    os.replace(link, out / "current")
