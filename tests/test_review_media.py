"""Display assets persist across restarts without weakening review revision checks."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from glyph_atlas import images
from glyph_atlas.review import atlas
from glyph_atlas.review.media import MediaCache, router


@pytest.fixture
def media(tmp_path, monkeypatch):
    monkeypatch.setenv("GLYPH_ATLAS_CACHE", str(tmp_path))
    root = tmp_path / "images"
    root.mkdir()
    image = root / "page.png"
    Image.new("RGB", (600, 800), "white").save(image)
    return MediaCache(), image


def key(url):
    return url.rsplit("/", 1)[1].removesuffix(".webp")


def test_cache_survives_restart_and_does_not_reopen_source(media, monkeypatch):
    cache, source = media
    url = cache.local(source, (10, 20, 30, 50))
    first = cache.materialize(key(url)).read_bytes()
    monkeypatch.setattr(atlas, "decoded_image", lambda *_: pytest.fail("cached image decoded again"))
    restarted = MediaCache()
    assert restarted.local(source, (10, 20, 30, 50)) == url
    assert restarted.materialize(key(url)).read_bytes() == first


def test_descriptors_live_in_one_store(media):
    cache, source = media
    url = cache.local(source, (10, 20, 30, 50))
    directory = images.cache_root() / "display-crops"
    assert (directory / "descriptors.sqlite").is_file()
    assert not list(directory.rglob("*.json"))
    spec = cache.descriptor(key(url))
    assert spec["box"] == [10, 20, 30, 50]
    assert cache.materialize(key(url)).is_file()


def test_legacy_loose_json_descriptor_still_materializes(media):
    cache, source = media
    url = cache.local(source, (10, 20, 30, 50))
    k = key(url)
    spec = cache._descriptor(k)
    cache._connection().execute("DELETE FROM descriptors WHERE key = ?", (k,))
    legacy = cache.directory / k[:2] / f"{k}.json"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text(spec)
    assert cache.materialize(k).is_file()


def test_counting_a_key_does_not_persist_it(media):
    cache, source = media
    url = cache.local(source, (10, 20, 30, 50), write=False)
    with pytest.raises(FileNotFoundError):
        MediaCache().materialize(key(url))


def test_geometry_and_source_changes_have_distinct_urls(media):
    cache, source = media
    first = cache.local(source, (10, 20, 30, 50))
    assert cache.local(source, (10, 20, 31, 50)) != first
    assert cache.local(source, (10, 20, 30, 50), context=True) != first
    Image.new("RGB", (600, 800), "black").save(source)
    assert cache.local(source, (10, 20, 30, 50)) != first
    with pytest.raises(ValueError, match="changed"):
        cache.materialize(key(first))


def test_concurrent_misses_generate_once(media, monkeypatch):
    cache, source = media
    url = cache.local(source, (10, 20, 30, 50))
    calls = []
    original = atlas.decoded_image
    def decode(*args):
        calls.append(args)
        return original(*args)
    monkeypatch.setattr(atlas, "decoded_image", decode)
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: cache.materialize(key(url)).read_bytes(), range(12)))
    assert len(calls) == 1 and all(r == results[0] for r in results)


def test_http_asset_has_immutable_cache_and_conditional_response(media):
    cache, source = media
    app = FastAPI()
    app.include_router(router(cache))
    client = TestClient(app)
    url = cache.local(source, (10, 20, 30, 50))
    response = client.get(url)
    assert response.status_code == 200 and response.headers["content-type"] == "image/webp"
    assert "immutable" in response.headers["cache-control"]
    assert client.get(url, headers={"If-None-Match": response.headers["etag"]}).status_code == 304
    assert client.get("/atlas/media/unknown.webp").status_code == 404


def test_registered_corpus_row_avoids_unit_lookup_and_honors_rights(media):
    cache, source = media
    crops = SimpleNamespace(page_image_path=lambda *_: source)
    row = {"image": "file:page.png", "image_licence": "CC-BY-SA-4.0", "corpus": "example",
           "box": {"x": 10, "y": 20, "w": 30, "h": 50},
           "thumbnail": {"available": True, "mode": "local_crop"}}
    url = cache.corpus_image(row, crops)
    assert cache.materialize(key(url)).is_file()
    assert cache.corpus_image({**row, "image_licence": None}, crops) is None


def test_holder_region_is_cut_from_the_held_scan(media, monkeypatch):
    cache, source = media
    service = "https://codh.rois.ac.jp/char-shape/iiif/a/b.tif"
    images.register(source, service)
    assert cache.region("https://codh.rois.ac.jp/char-shape/iiif/a/c.tif/1,2,30,40/240,/0/default.jpg") is None
    assert cache.region("https://codh.rois.ac.jp/private") is None
    url = MediaCache().region(f"{service}/100,200,300,50/240,/0/default.jpg")
    monkeypatch.setattr("httpx.stream", lambda *_, **__: pytest.fail("a held scan was fetched"))
    with Image.open(cache.materialize(key(url))) as picture:
        assert picture.size == (240, 40)


def test_source_path_must_be_inside_registered_roots(media, tmp_path):
    cache, _ = media
    source = tmp_path / "outside.png"
    Image.new("RGB", (10, 10)).save(source)
    with pytest.raises(ValueError, match="outside"):
        cache.local(source)


def test_a_context_reaches_five_characters_along_the_column_and_three_across():
    page = Image.new("RGB", (1000, 2000), "white")
    left, top, right, bottom = atlas.crop_bounds(page, (500, 1000, 40, 40), context=True)
    # Five 40px neighbours above and below, and three columns to each side.
    assert 1000 - top >= 5 * 40 and bottom - 1040 >= 5 * 40
    assert 500 - left >= 3 * 40 and right - 540 >= 3 * 40
    # Near the edge of the page the reach stops at the page.
    assert atlas.crop_bounds(page, (0, 0, 40, 40), context=True)[:2] == (0, 0)


def test_a_whole_page_is_kept_at_its_size_and_at_the_quality_asked(media):
    cache, source = media
    plain, lighter = cache.local(source, edge=3000), cache.local(source, edge=3000, quality=80)
    assert plain != lighter
    with Image.open(cache.materialize(key(lighter))) as picture:
        assert (picture.format, picture.size) == ("WEBP", (600, 800))


@pytest.mark.parametrize("mode", ["RGBA", "LA", "P", "RGB"])
def test_thumbnail_respects_transparency(media, mode):
    from io import BytesIO

    cache, path = media
    # All four formats hide a black strip along the left edge of the crop.
    image = Image.new(mode, (60, 36))
    if mode == "P":
        image.putpalette([0, 0, 0, 40, 40, 40])
        image.paste(1, (20, 0, 60, 36))
        image.info["transparency"] = 0
    elif mode == "RGB":
        image.paste((40, 40, 40), (20, 0, 60, 36))
        image.info["transparency"] = (0, 0, 0)
    else:
        image.paste((40,) * (len(mode) - 1) + (255,), (20, 0, 60, 36))
        image.paste((0,) * (len(mode) - 1) + (128,), (20, 0, 40, 36))
    image.save(path)

    url = cache.local(path)
    spec = cache.descriptor(key(url))
    assert cache.local(path, write=False) == url
    jpeg = atlas.thumbnail(str(path), path.stat().st_mtime_ns, None, False)
    for file in (BytesIO(jpeg), cache.materialize(key(url))):
        with Image.open(file) as shown:
            assert shown.size == image.size
            assert min(shown.getpixel((8, 18))) >= 250
            assert shown.getpixel((51, 18))[0] == pytest.approx(40, abs=4)
            if mode in ("RGBA", "LA"):
                assert shown.getpixel((30, 18))[0] == pytest.approx(127, abs=4)

    # Old descriptors must still reproduce the pixels promised by their immutable URL.
    assert spec.pop("matte") == "white"
    old = cache._register(spec)
    assert old != url
    with Image.open(cache.materialize(key(old))) as original:
        assert original.getpixel((8, 18))[0] <= 5
    assert MediaCache().local(path) == url


def test_opaque_source_keeps_its_media_key(media):
    cache, path = media
    assert "matte" not in cache.descriptor(key(cache.local(path)))
    atlas.decoded_image(str(path), path.stat().st_mtime_ns)
    hits = atlas.decoded_image.cache_info().hits
    cache.materialize(key(cache.local(path)))
    assert atlas.decoded_image.cache_info().hits == hits + 1


def test_masked_annotation_stays_hidden_in_box_context_and_recognition(media, monkeypatch):
    from glyph_atlas.review import suggestions

    cache, path = media
    path = path.with_suffix(".jpg")
    image = Image.new("RGBA", (80, 60), (255, 0, 0, 0))
    image.paste((0, 0, 0, 255), (40, 0, 80, 60))
    image.save(path, format="PNG")
    box = (10, 10, 60, 40)
    for options in ({"exact": True}, {"context": True}, {}):
        url = cache.local(path, box, **options)
        with Image.open(cache.materialize(key(url))) as shown:
            assert min(shown.getpixel((8, 18))) >= 250
            assert max(shown.getpixel((shown.width - 8, 18))) <= 5

    monkeypatch.setattr(suggestions, "recognizer", lambda: SimpleNamespace(read=lambda crop: crop))
    crop = suggestions.infer(str(path), path.stat().st_mtime_ns, box)
    assert crop.size == (60, 40)
    assert crop.getpixel((8, 18)) == (255, 255, 255)
    assert crop.getpixel((52, 18)) == (0, 0, 0)


def test_unreadable_source_only_fails_when_rendered(media):
    cache, path = media
    path.write_bytes(b"broken scan")
    url = cache.local(path)
    with pytest.raises(OSError):
        cache.materialize(key(url))


def test_bilevel_scans_encode_as_lossless_webp_while_grayscale_and_jpeg_stay_lossy(media, tmp_path):
    cache, _ = media
    root = images.images_root()

    # Genuine 1-bit PNG stays mode "1" and encodes as lossless WebP (VP8L chunk).
    bin_png = root / "bilevel_1bit.png"
    img1 = Image.new("1", (300, 300), 1)
    for x in range(40, 120):
        for y in range(40, 120):
            if (x + y) % 3 == 0:
                img1.putpixel((x, y), 0)
    img1.save(bin_png)
    bin_url = cache.local(bin_png, (30, 30, 100, 100))
    bin_bytes = cache.materialize(key(bin_url)).read_bytes()
    assert bin_bytes[:4] == b"RIFF" and bin_bytes[8:12] == b"WEBP"
    assert bin_bytes[12:16] == b"VP8L"
    # Lossless WebP preserves exact black/white pixels.
    with Image.open(cache.materialize(key(bin_url))) as out:
        pixels = set(out.convert("L").get_flattened_data())
        assert pixels <= {0, 255}

    # Lossless 8-bit grayscale PNG containing only 0 and 255 also encodes as VP8L with exact pixels.
    bilevel_l = root / "bilevel_l.png"
    img1.convert("L").save(bilevel_l)
    l_url = cache.local(bilevel_l, (30, 30, 100, 100))
    l_path = cache.materialize(key(l_url))
    assert l_path.read_bytes()[12:16] == b"VP8L"
    with Image.open(l_path) as out, Image.open(cache.materialize(key(bin_url))) as ref:
        assert list(out.convert("L").get_flattened_data()) == list(ref.convert("L").get_flattened_data())

    # Bilevel PNG carrying a tRNS transparency chunk stays opaque (no RGBA alpha dropout).
    trns_png = root / "bilevel_trns.png"
    img1.save(trns_png, transparency=0)
    trns_url = cache.local(trns_png, (30, 30, 100, 100))
    with Image.open(cache.materialize(key(trns_url))) as out:
        assert "A" not in out.getbands()

    # Grayscale PNG with intermediate grey values is never thresholded (stays lossy VP8).
    gray_png = root / "gray.png"
    gray = Image.new("L", (300, 300), 240)
    for x in range(40, 120):
        gray.putpixel((x, 80), 120)
    gray.save(gray_png)
    gray_url = cache.local(gray_png, (30, 30, 100, 100))
    assert cache.materialize(key(gray_url)).read_bytes()[12:16] == b"VP8 "

    # JPEG container is never thresholded even if it looks high-contrast.
    jpeg = root / "scan.jpg"
    img1.convert("RGB").save(jpeg, format="JPEG", quality=95)
    jpeg_url = cache.local(jpeg, (30, 30, 100, 100))
    assert cache.materialize(key(jpeg_url)).read_bytes()[12:16] == b"VP8 "

    # Oversized 1-bit crop downscales cleanly via grayscale LANCZOS and thumbnail() returns valid JPEG.
    big_bin = root / "big_bilevel.png"
    Image.new("1", (600, 600), 1).save(big_bin)
    big_url = cache.local(big_bin, (0, 0, 500, 500))
    with Image.open(cache.materialize(key(big_url))) as out:
        assert out.format == "WEBP" and max(out.size) <= 280
    thumb = atlas.thumbnail(str(bin_png), bin_png.stat().st_mtime_ns, (30, 30, 100, 100), False)
    assert thumb[:2] == b"\xff\xd8"
