"""Form clustering: which families are clustered, into how many clusters, and how."""
import pytest

from glyph_atlas import form_clusters


def test_only_families_with_several_members_are_clustered():
    assert form_clusters.family_of("U+306F")["code_point"] == "U+306F"
    assert form_clusters.family_of("U+1B09E")["code_point"] == "U+306F"
    assert form_clusters.family_of(None) is None


def test_cluster_count_grows_slowly_and_is_capped():
    assert form_clusters.cluster_count(5) == 1
    assert form_clusters.cluster_count(40) == 2
    assert form_clusters.cluster_count(28518) == 42
    assert form_clusters.cluster_count(10**7) == form_clusters.MAX_CLUSTERS


def test_kmeans_separates_distinct_shapes_and_is_deterministic():
    torch = pytest.importorskip("torch")
    generator = torch.Generator().manual_seed(0)
    axes = torch.eye(8)[:3]
    points = torch.cat([axes[i] + 0.05 * torch.randn(50, 8, generator=generator) for i in range(3)])
    points = torch.nn.functional.normalize(points, dim=1)
    labels, centres = form_clusters._kmeans(points, 3, seed=5)
    again, _ = form_clusters._kmeans(points, 3, seed=5)
    assert torch.equal(labels, again)
    for i in range(3):
        assert len(set(labels[i * 50:(i + 1) * 50].tolist())) == 1
    assert len(set(labels.tolist())) == 3
    assert torch.allclose(centres.norm(dim=1), torch.ones(3), atol=1e-5)


def test_shape_order_puts_similar_centres_next_to_each_other():
    import numpy as np

    a, b = np.eye(4)[0], np.eye(4)[1]
    centres = np.stack([a, b, a + 0.1 * b, b + 0.1 * a, a + 0.2 * b])
    centres /= np.linalg.norm(centres, axis=1, keepdims=True)
    order = form_clusters.shape_order(centres)
    assert sorted(order) == [0, 1, 2, 3, 4]
    near_a = {order.index(i) for i in (0, 2, 4)}
    assert max(near_a) - min(near_a) == 2


def test_glyphs_pool_the_corpora_that_leave_the_form_unrecorded(form_corpora):
    root, ids = form_corpora
    found = {glyph["id"]: glyph for glyph in form_clusters.glyphs(root)}
    assert set(found) == {*ids["held"], ids["unheld"], ids["crop"]}, "古活字 names its forms and is left out"
    assert {glyph["family"] for glyph in found.values()} == {"U+306F"}
    pixels = form_clusters.Pixels(root)
    page, box = pixels(found[ids["held"][0]])
    assert page.is_file() and box == (0, 0, 50, 50)
    crop, none = pixels(found[ids["crop"]])
    assert crop.name == "1.jpg" and none is None
    assert pixels(found[ids["unheld"]]) is None


def test_a_crop_file_is_embedded_whole(form_corpora):
    pytest.importorskip("torch")
    root, _ = form_corpora
    pixels = form_clusters.Pixels(root)
    located = {g["id"]: pixels(g) for g in form_clusters.glyphs(root) if pixels(g)}
    jobs = form_clusters._file_jobs(located)
    assert sorted(len(boxes) for _, boxes in jobs) == [1, 2], "one job per page scan and per crop file"
    for job in jobs:
        ids_done, arrays = form_clusters._crops(job, size=96)
        assert len(ids_done) == len(job[1]) and arrays.shape[0] == len(ids_done)


def test_a_page_harvested_later_is_found(form_corpora, tmp_path):
    from PIL import Image

    from glyph_atlas import images

    root, ids = form_corpora
    pixels = form_clusters.Pixels(root)
    glyph = next(g for g in form_clusters.glyphs(root) if g["id"] == ids["unheld"])
    assert pixels(glyph) is None
    Image.new("RGB", (100, 100), "white").save(tmp_path / "other.png")
    images.register(tmp_path / "other.png", "https://example.org/iiif/other.tif")
    assert pixels(glyph) is not None


def test_workers_stay_a_bounded_distance_ahead_of_the_consumer():
    from concurrent.futures import Future

    class Pool:
        submitted = 0

        def submit(self, fn, job):
            self.submitted += 1
            future = Future()
            future.set_result(fn(job))
            return future

    pool = Pool()
    results = form_clusters._bounded_map(pool, lambda n: n * n, range(100), ahead=8)
    consumed = []
    for value in results:
        consumed.append(value)
        assert pool.submitted - len(consumed) < 8
    assert consumed == [n * n for n in range(100)]


def test_a_kanji_family_offers_its_one_step_variants_most_attested_first():
    family = form_clusters.family_of("U+5023")
    chars = [member["char"] for member in family["members"]]
    assert family["code_point"] == "U+5023" and family["relation"] == "kanji-variants"
    assert chars[:2] == ["倣", "仿"] and "效" not in chars
    assert family_of_chars("傚") == ["傚", "俲", "效"]


def test_variants_do_not_chain_and_leave_out_what_is_not_the_same_character():
    # 閒 relates to both 閑 and 間, which are not variants of each other.
    assert "間" not in family_of_chars("閑") and "閑" not in family_of_chars("間")
    one = family_of_chars("一")
    # ⼀ is a Kangxi radical, 〡 a Hangzhou numeral and 亦 only a 古壮字 variant.
    assert "弌" in one and not {"⼀", "〡", "亦"} & set(one)
    assert len(one) <= form_clusters.MAX_VARIANT_FORMS


def test_a_curated_pair_keeps_its_grapheme_family():
    assert form_clusters.family_of("U+6548")["relation"] == "shinjitai-kyujitai"


def family_of_chars(char):
    return [member["char"] for member in form_clusters.family_of(f"U+{ord(char):04X}")["members"]]


def test_a_sawndip_claim_is_dropped_claim_by_claim():
    # 墶–𭖟 is stated only for Sawndip (among other writing systems); 倗–朋 is also 漢語大字典's.
    assert "𭖟" not in family_of_chars("墶")
    assert "朋" in family_of_chars("倗")


def test_ideographs_newer_than_the_runtime_unicode_database_have_families():
    assert "丌" in family_of_chars("\U0002cea2")


def test_fingerprint_matches_similar_cache_format(tmp_path):
    from glyph_atlas import similar

    image = tmp_path / "page.png"
    image.write_bytes(b"fake-image-bytes")
    box = (10, 20, 30, 40)
    digest = "abc123"
    expected = similar.fingerprint({"path": str(image), "box": list(box), "range": None}, digest)
    assert form_clusters._fingerprint(image, box, digest, {}) == expected


def test_run_reuses_matching_embeddings_from_similar_and_previous_runs(form_corpora, tmp_path, monkeypatch):
    import json

    import numpy as np
    import pyarrow as pa
    import pyarrow.parquet as pq

    torch = pytest.importorskip("torch")
    if not torch.cuda.is_available():
        pytest.skip("form clustering uses CUDA")

    root, ids = form_corpora
    checkpoint = tmp_path / "model.pt"
    checkpoint.write_bytes(b"fake-checkpoint")
    checkpoint_digest = form_clusters._digest(checkpoint)

    pixels = form_clusters.Pixels(root)
    located = {g["id"]: pixels(g) for g in form_clusters.glyphs(root) if pixels(g)}
    reused_id = ids["held"][0]
    path, box = located[reused_id]
    fp = form_clusters._fingerprint(path, box, checkpoint_digest, {})

    # Seed root/similar/current with one matching fingerprint and one stale fingerprint.
    sim_dir = root / "similar" / "current"
    sim_dir.mkdir(parents=True)
    reused_vec = np.array([[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]], dtype=np.float16)
    pq.write_table(pa.table({
        "id": [reused_id, ids["crop"]],
        "fingerprint": [fp, "stale-fingerprint"],
    }), sim_dir / "units.parquet")
    np.save(sim_dir / "vectors.npy", reused_vec, allow_pickle=False)

    embedded_seen: list[str] = []

    class FakeEncoder:
        size = 32

        def __init__(self, _checkpoint):
            pass

        def __call__(self, batch):
            n = len(batch)
            out = np.zeros((n, 4), dtype=np.float32)
            out[:, 2] = 1.0
            return out

    real_embed = form_clusters._embed

    def tracking_embed(jobs, encoder, **kwargs):
        for batch_ids, vecs in real_embed(jobs, encoder, **kwargs):
            embedded_seen.extend(batch_ids)
            yield batch_ids, vecs

    monkeypatch.setattr(form_clusters, "Encoder", FakeEncoder)
    monkeypatch.setattr(form_clusters, "_embed", tracking_embed)

    out = tmp_path / "forms"
    summary = form_clusters.run(root, out, checkpoint=checkpoint, workers=0)
    assert summary["reused"] == 1
    assert summary["embedded"] == len(located) - 1
    assert reused_id not in embedded_seen
    assert ids["crop"] in embedded_seen

    rev_dir = out / summary["revision"]
    assert not (rev_dir / ".raw_embeddings.npy").exists()
    table = pq.read_table(rev_dir / "units.parquet")
    assert "fingerprint" in table.column_names
    row_of = {identity: i for i, identity in enumerate(table.column("id").to_pylist())}
    saved = np.load(rev_dir / "embeddings.npy")
    assert np.allclose(saved[row_of[reused_id]], reused_vec[0], atol=1e-3)
    manifest = json.loads((rev_dir / "manifest.json").read_text())
    assert manifest["reused"] == 1 and manifest["embedded"] == len(located) - 1

    # A second run (forced to a new revision by a no-op decision file) reuses every vector
    # from forms/current without re-embedding anything, and keeps deterministic cluster IDs.
    decisions = tmp_path / "decisions.jsonl"
    decisions.write_text(json.dumps({"id": "e0", "kind": "cluster", "cluster": "other", "at": "2026-12-20",
                                     "units": ["nonexistent"], "form": None, "issue": "crop"}) + "\n")
    monkeypatch.setenv("ATLAS_FORM_DECISIONS", str(decisions))
    embedded_seen.clear()
    summary2 = form_clusters.run(root, out, checkpoint=checkpoint, workers=0)
    assert summary2["revision"] != summary["revision"]
    assert summary2["reused"] == len(located) and summary2["embedded"] == 0
    assert embedded_seen == []
    c1 = json.loads((rev_dir / "clusters.json").read_text())["families"]
    c2 = json.loads((out / summary2["revision"] / "clusters.json").read_text())["families"]
    assert c1 == c2
