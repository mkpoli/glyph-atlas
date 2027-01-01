"""The `atlas` command line.

Sub-applications group the commands by the table or the service they act on. The logic lives in the
modules: this file parses arguments, calls one function, and prints what it returns.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Annotated

import typer

from . import registry, tables

app = typer.Typer(help="Build and inspect the character-shape dataset.", no_args_is_help=True)
tables_app = typer.Typer(help="Write, read, validate and merge the dataset tables.", no_args_is_help=True)
images_app = typer.Typer(help="Fetch page images, fill their sizes, cut crops.", no_args_is_help=True)
rights_app = typer.Typer(help="Resolve licences and report the rights of a dataset.", no_args_is_help=True)
import_app = typer.Typer(help="Import an upstream dataset into the tables.", no_args_is_help=True)
pilot_app = typer.Typer(help="Assemble and measure the pilot packages.", no_args_is_help=True)
eval_app = typer.Typer(help="Measure a prediction against adjudicated truth.", no_args_is_help=True)
review_app = typer.Typer(help="Serve and apply reviews.", no_args_is_help=True)
audit_app = typer.Typer(help="Draw a blind audit sample and publish its precision.", no_args_is_help=True)
ainu_app = typer.Typer(help="The アイヌ関連資料 records: line boxes, and the characters ainu-records publishes.", no_args_is_help=True)
lines_app = typer.Typer(help="Place and evaluate transcription line boxes.", no_args_is_help=True)
repair_app = typer.Typer(help="Diagnose and repair systematic character-to-detection misassignment.", no_args_is_help=True)
forms_app = typer.Typer(help="Cluster glyphs by shape so their forms can be assigned.", no_args_is_help=True)
quality_app = typer.Typer(help="Measure how well the scans show each crop.", no_args_is_help=True)
similar_app = typer.Typer(help="Embed published crops and find the ones that look alike.", no_args_is_help=True)
text_app = typer.Typer(help="The transcriptions' rubies and words, parsed into text.sqlite.", no_args_is_help=True)


@app.callback()
def main() -> None:
    """Build and inspect the character-shape dataset."""


@app.command()
def sources() -> None:
    """List the registered upstream sources with their licences."""
    for source in registry.load():
        typer.echo(f"{source.id:<20} {source.licence.value:<14} {source.name}")


@app.command()
def dates(
    out: Annotated[Path, typer.Option(help="directory for claims.jsonl, resolved.jsonl and counts.json")] = Path("work/dates"),
    root: Annotated[Path, typer.Option(help="corpus root")] = Path("work"),
    cache: Annotated[Path, typer.Option(help="download cache")] = Path("cache"),
    fetch: Annotated[bool, typer.Option(help="read the 国書 records and manifests the cache lacks")] = False,
    convert: Annotated[bool, typer.Option(help="ask HuTime the conversions its cache lacks")] = True,
    site: Annotated[Path | None, typer.Option(help="file of the document ids the site publishes; "
                                                    "--fetch reads records only for these")] = None,
) -> None:
    """Collect every document's dates as attributed claims and resolve what each one shows."""
    from . import date_claims

    published = set(site.read_text(encoding="utf-8").split()) if site else None
    claims, resolved, counts = date_claims.build(root, cache, fetch=fetch, convert=convert, site=published)
    date_claims.write(out, claims, resolved, counts)
    for name, value in sorted(counts.items()):
        typer.echo(f"{name:<40} {value:>8}")


@app.command()
def character(
    code_point: Annotated[
        list[str] | None,
        typer.Argument(help="code points to look up, U+1B127 or 1b127; the whole layer when none"),
    ] = None,
    grapheme: Annotated[
        bool, typer.Option("--grapheme", "-g", help="list one grapheme and every form of it")
    ] = False,
    limit: Annotated[int, typer.Option(help="how many rows to print when listing the layer")] = 40,
) -> None:
    """Show the character layer: what each code point is, its 字母 and its grapheme.

    Three layers, three questions. A grapheme is one shape as the writing system distinguishes
    shapes; a character is one encoded identity, named by a code point; the 字母 is metadata on a
    character, the kanji a kana form derives from. `atlas character U+1B127` answers all three for
    one character, and `atlas character --grapheme U+1B127` lists every character written as the
    same shape, which is how a reviewer finds the other ways a source may have printed ね.
    """
    from . import refs

    if grapheme:
        if not code_point:
            raise typer.BadParameter("--grapheme needs a code point")
        head = refs.grapheme(code_point[0])
        if head is None:
            typer.echo(f"{code_point[0]} is not in the character layer")
            raise typer.Exit(code=1)
        members = refs.graphemes().get(head) or []
        typer.echo(f"{head} {refs.to_char(head)} is written as {len(members)} characters:")
        for member in members:
            row = refs.character(member)
            script = row.script.value if row else "?"
            typer.echo(f"  {member:<9} {refs.to_char(member)}  {script:<10} {_character_note(row)}")
        return
    if not code_point:
        rows = refs.characters()
        typer.echo(f"{len(rows)} characters, {len(refs.graphemes())} graphemes")
        for row in rows[:limit]:
            typer.echo(f"{row.code_point:<9} {row.char}  {row.script.value:<10} {_character_note(row)}")
        return
    for value in code_point:
        row = refs.character(value)
        if row is None:
            typer.echo(f"{value} is not in the character layer")
            continue
        head = refs.grapheme(value) or value
        fields = [
            ("char", row.char),
            ("name", row.name),
            ("alias", row.alias),
            ("script", row.script.value),
            ("block", row.block),
            ("age", row.age),
            ("jibo", " ".join(row.jibo)),
            ("readings", " ".join(row.readings)),
            ("grapheme", f"{head} {refs.to_char(head)}"),
            ("confusables", " ".join(row.confusables)),
        ]
        typer.echo(row.code_point)
        for name, value_of in fields:
            if value_of:
                typer.echo(f"  {name:<11} {value_of}")


def _character_note(row: object) -> str:
    """One line about a character: its 字母 and what it reads as."""
    if row is None:
        return ""
    jibo = " ".join(row.jibo)
    readings = " ".join(row.readings)
    return " ".join(part for part in (f"字母 {jibo}" if jibo else "", f"読 {readings}" if readings else "") if part)


@app.command()
def structure(
    char: Annotated[list[str] | None, typer.Argument(help="characters or code points, U+5CF0 or 峰")] = None,
) -> None:
    """Show a character's 構形: its components and their arrangement, with no stroke design.

    峰 (⿰山夆) and 峯 (⿱山夆) have two; 說 and 説 have one, ⿰言兌, because the IRG unifies 兌 and 兑.
    """
    from . import refs, structures

    if not char:
        raise typer.BadParameter("Name a character or a code point.")
    for value in char:
        point = re.fullmatch(r"(?:[Uu]\+)?([0-9A-Fa-f]{4,6})", value)
        row = refs.character(f"U+{point[1].upper()}" if point else refs.to_code_point(value))
        if row is None:
            typer.echo(f"{value} is not in the character layer")
            continue
        found = structures.for_character(row.char)
        proposed = "  (proposed)" if ord(row.char[0]) in structures.SEAL else ""
        typer.echo(f"{row.code_point} {row.char}  {found.label}  {found.id}{proposed}" if found
                   else f"{row.code_point} {row.char}  no structure")


@app.command()
def coverage(
    out: Annotated[Path, typer.Option(help="write the coverage table here")] = Path("work/coverage.tsv"),
    directories: Annotated[
        list[Path] | None,
        typer.Argument(help="dataset directories to join; the three transcription sets by default"),
    ] = None,
) -> None:
    """Join the entry ids of the transcription datasets and count the pages without lines."""
    from . import coverage as coverage_module

    wanted = directories or [
        Path("work/honkoku-lines"),
        Path("work/ndl-minhon"),
        Path("work/honkoku-data"),
    ]
    counts = coverage_module.build(list(wanted), out)
    for name, value in counts.items():
        typer.echo(f"{name:<40} {value:>8}")
    typer.echo(f"-> {out}")


# Tables -----------------------------------------------------------------------------------------


@tables_app.command("validate")
def tables_validate(
    directory: Annotated[Path, typer.Argument(help="dataset directory")],
    quiet: Annotated[bool, typer.Option("--quiet", "-q", help="print nothing when valid")] = False,
) -> None:
    """Check the referential integrity of every table in a dataset directory."""
    errors = tables.Dataset(directory).validate()
    for error in errors:
        typer.echo(error)
    if errors:
        typer.echo(f"{len(errors)} errors in {directory}")
        raise typer.Exit(1)
    if not quiet:
        typer.echo(f"{directory}: valid")


@tables_app.command("merge")
def tables_merge(
    directories: Annotated[list[Path], typer.Argument(help="dataset directories to concatenate")],
    out: Annotated[Path, typer.Option(help="output dataset directory")],
    command: Annotated[str | None, typer.Option(help="command recorded in MANIFEST.json")] = None,
) -> None:
    """Concatenate dataset directories, collapse identical rows and write the result."""
    datasets = [tables.Dataset(directory) for directory in directories]
    try:
        counts = datasets[0].merge(datasets[1:], out, command=command)
    except tables.DuplicateIdError as error:
        typer.echo(str(error))
        raise typer.Exit(1) from error
    for name, rows in counts.items():
        typer.echo(f"{name:<12} {rows:>10}")
    typer.echo(f"-> {out}")


@tables_app.command("stats")
def tables_stats(directory: Annotated[Path, typer.Argument(help="dataset directory")]) -> None:
    """Print the row counts of a dataset directory and its manifest."""
    import pyarrow.parquet as pq

    dataset = tables.Dataset(directory)
    total = 0
    for name, path in dataset.tables.items():
        if path is None:
            typer.echo(f"{name:<12} {'-':>10}")
            continue
        rows = sum(pq.ParquetFile(file).metadata.num_rows for file in sorted(path.glob("*.parquet"))) if path.is_dir() else pq.ParquetFile(path).metadata.num_rows
        total += rows
        typer.echo(f"{name:<12} {rows:>10}")
    typer.echo(f"{'total':<12} {total:>10}")
    manifest = directory / tables.MANIFEST_NAME
    if manifest.exists():
        typer.echo(json.dumps(json.loads(manifest.read_text(encoding="utf-8")), ensure_ascii=False, indent=2))


# Images -----------------------------------------------------------------------------------------


@images_app.command("info")
def images_info(
    pages: Annotated[Path, typer.Argument(help="pages table to fill width and height in")],
    limit: Annotated[int | None, typer.Option(help="stop after this many pages")] = None,
) -> None:
    """Fill the width and height of every page from its IIIF `info.json`."""
    from . import images

    filled, failed = images.fill_sizes(pages, limit=limit)
    typer.echo(f"{filled} pages sized, {failed} failed -> {pages}")
    if failed:
        raise typer.Exit(1)


@images_app.command("fetch")
def images_fetch(
    pages: Annotated[Path, typer.Argument(help="pages table")],
    limit: Annotated[int | None, typer.Option(help="stop after this many pages")] = None,
    document: Annotated[str | None, typer.Option(help="only this document id")] = None,
    pages_filter: Annotated[str | None, typer.Option("--pages", help="comma-separated page ids")] = None,
) -> None:
    """Fetch full-size page images into the image cache."""
    from . import images

    wanted = pages_filter.split(",") if pages_filter else None
    fetched, skipped, failed = images.fetch_pages(pages, limit=limit, document=document, pages_filter=wanted)
    typer.echo(f"{fetched} fetched, {skipped} already cached, {failed} failed")
    if failed:
        raise typer.Exit(1)


@images_app.command("crop")
def images_crop(
    units: Annotated[Path, typer.Argument(help="units table")],
    out: Annotated[Path, typer.Option(help="directory for the crops")],
    limit: Annotated[int | None, typer.Option(help="stop after this many units")] = None,
) -> None:
    """Write one JPEG per unit, named after the unit id."""
    from . import images

    written, skipped = images.write_crops(units, out, limit=limit)
    typer.echo(f"{written} crops written, {skipped} skipped -> {out}")


# Rights -----------------------------------------------------------------------------------------


@rights_app.command("table")
def rights_table(
    out: Annotated[Path | None, typer.Option(help="write the Markdown here instead of stdout")] = None,
) -> None:
    """Print the licence vocabulary as Markdown for docs/licensing.md."""
    from . import rights

    markdown = rights.markdown_table()
    if out:
        out.write_text(markdown, encoding="utf-8")
        typer.echo(f"{len(markdown.splitlines())} lines -> {out}")
    else:
        typer.echo(markdown)


@rights_app.command("resolve")
def rights_resolve(
    directory: Annotated[Path, typer.Argument(help="dataset directory to reconcile")],
    limit: Annotated[int | None, typer.Option(help="most manifests to fetch in this run")] = None,
    recheck: Annotated[bool, typer.Option("--recheck", help="refetch the holder terms pages")] = False,
    out: Annotated[Path | None, typer.Option(help="write the recheck details here")] = None,
) -> None:
    """Gather the rights evidence of every document and set its image rights by precedence."""
    from . import reconcile

    counts = reconcile.resolve_directory(directory, limit=limit, recheck=recheck, out=out)
    for name, value in counts.items():
        typer.echo(f"{name:<18} {value:>8}")


@rights_app.command("kokusho")
def rights_kokusho(
    directory: Annotated[Path, typer.Argument(help="dataset directory whose documents to enrich")],
    cache: Annotated[Path, typer.Option(help="where the 国書データベース records are kept")] = Path("cache/kokusho"),
) -> None:
    """Keep each document's 国書データベース record, and fill its empty holder, shelfmark and production."""
    from datetime import UTC, datetime

    from . import kokusho
    from .schema import Document

    today = datetime.now(UTC).date()
    documents, counts = kokusho.enrich_all(tables.Dataset(directory).read("documents"), cache, today)
    tables.write_table(directory / "documents.parquet", documents, Document, command="atlas rights kokusho")
    for name, value in counts.items():
        typer.echo(f"{name:<12} {value:>8}")


@rights_app.command("report")
def rights_report(
    directory: Annotated[Path, typer.Argument(help="dataset directory to report on")],
    out: Annotated[Path | None, typer.Option(help="write the Markdown here instead of stdout")] = None,
    limit: Annotated[int | None, typer.Option(help="most disagreement rows to list")] = None,
) -> None:
    """Print the records by licence and by eligibility, with the disagreements listed."""
    from . import reconcile

    markdown = reconcile.report(directory, limit=limit)
    if out:
        out.write_text(markdown, encoding="utf-8")
        typer.echo(f"-> {out}")
    else:
        typer.echo(markdown)


@rights_app.command("attribution")
def rights_attribution(
    directory: Annotated[Path, typer.Argument(help="dataset directory to credit")],
    out: Annotated[Path, typer.Option(help="write ATTRIBUTION.md here")] = Path("ATTRIBUTION.md"),
) -> None:
    """Write the credit lines and obligations of every source and holder present."""
    from . import reconcile

    markdown = reconcile.attribution(directory)
    out.write_text(markdown, encoding="utf-8")
    typer.echo(f"{len(markdown.splitlines())} lines -> {out}")


# Import -----------------------------------------------------------------------------------------


@import_app.command("codh")
def import_codh(
    zip_path: Annotated[Path | None, typer.Argument(help="per-book zip from codh.rois.ac.jp/char-shape")] = None,
    all_books: Annotated[bool, typer.Option("--all", help="import every book of the dataset")] = False,
    books: Annotated[str | None, typer.Option("--books", help="comma-separated book ids")] = None,
    from_zip: Annotated[Path | None, typer.Option("--from-zip", help="a zip holding every book")] = None,
    out: Annotated[Path, typer.Option(help="directory for documents, pages and units")] = Path("work/codh"),
    title: Annotated[str | None, typer.Option(help="book title, when known")] = None,
) -> None:
    """Import the 日本古典籍くずし字データセット."""
    from .importers import codh

    if all_books or from_zip or books:
        counts = codh.import_all(out, books=books.split(",") if books else None, from_zip=from_zip)
        for name, rows in counts.items():
            typer.echo(f"{name:<12} {rows:>10}")
        return
    if zip_path is None:
        raise typer.BadParameter("give a zip path, or --all")
    document, pages, units = codh.read(zip_path, title=title)
    tables.write_table(out / "documents.parquet", [document])
    tables.write_table(out / "pages.parquet", pages)
    tables.write_table(out / "units.parquet", units)
    tables.Dataset(out).merge([], out, command=f"atlas import codh {zip_path}")
    typer.echo(f"{document.id}: {len(pages)} pages, {len(units)} units -> {out}")


# Pilot and evaluation ---------------------------------------------------------------------------


@pilot_app.command("export")
def pilot_export(
    out: Annotated[Path, typer.Argument(help="directory for the page packages")],
    directory: Annotated[Path, typer.Option(help="dataset directory holding the lines")] = Path("work/honkoku-lines"),
    group: Annotated[str | None, typer.Option(help="calibration or heldout")] = None,
    items: Annotated[str | None, typer.Option(help="comma-separated item ids")] = None,
    page_ids: Annotated[str | None, typer.Option("--pages", help="comma-separated page ids")] = None,
    no_images: Annotated[bool, typer.Option("--no-images", help="leave the page images out")] = False,
) -> None:
    """Write one package per selected pilot page."""
    from . import pilot

    counts = pilot.export(
        out,
        directory,
        group=group,
        items=items.split(",") if items else None,
        pages=page_ids.split(",") if page_ids else None,
        images=not no_images,
    )
    for name, value in counts.items():
        typer.echo(f"{name:<8} {value:>6}")
    typer.echo(f"-> {out}")


@pilot_app.command("images")
def pilot_images(
    directory: Annotated[Path, typer.Argument(help="dataset directory holding the pages")],
    group: Annotated[str | None, typer.Option(help="calibration or heldout")] = None,
    items: Annotated[str | None, typer.Option(help="comma-separated item ids")] = None,
    pause: Annotated[float | None, typer.Option(help="seconds between requests to one host")] = None,
    per_item: Annotated[int | None, typer.Option(help="keep the first n pages of each item")] = None,
) -> None:
    """Fetch the page images of the selected pilot pages into the cache."""
    from . import pilot

    counts = pilot.fetch_page_images(
        directory,
        group=group,
        items=items.split(",") if items else None,
        pause=pause,
        per_item=per_item,
    )
    for name, value in counts.items():
        typer.echo(f"{name:<8} {value:>6}")


@eval_app.command("alignment")
def eval_alignment(
    truth: Annotated[Path, typer.Option(help="dataset directory of adjudicated units")],
    pred: Annotated[Path, typer.Option(help="dataset directory of predicted units")],
    pages: Annotated[str | None, typer.Option(help="comma-separated page ids")] = None,
    policy: Annotated[str, typer.Option(help="equivalence policy for the label comparison")] = "align-v1",
    out: Annotated[Path | None, typer.Option(help="write the Markdown here instead of stdout")] = None,
) -> None:
    """Match predicted units to truth units and print the measures."""
    from . import evaluate, refs, tables

    wanted = set(pages.split(",")) if pages else None
    truth_units = _units_of(tables.Dataset(truth), wanted)
    predicted_units = _units_of(tables.Dataset(pred), wanted)

    def label(unit: object) -> str:
        text = unit.unicode or unit.text_source or ""
        if not unit.unicode:
            return text
        try:
            chars = refs.from_code_points([unit.unicode])
        except (ValueError, KeyError):
            return text
        return min(refs.equivalents(chars, policy) or {chars}, default=chars)

    report = evaluate.compare(truth_units, predicted_units, label_of=label)
    markdown = report.markdown()
    if out:
        out.write_text(markdown + "\n", encoding="utf-8")
        typer.echo(f"-> {out}")
    else:
        typer.echo(markdown)


def _units_of(dataset: tables.Dataset, pages: set[str] | None) -> list:
    if dataset.tables["units"] is None:
        raise typer.BadParameter("the directory has no units table")
    found = []
    for batch in dataset.scan("units"):
        found.extend(unit for unit in batch if pages is None or unit.page_id in pages)
    return found


# Review -----------------------------------------------------------------------------------------


@review_app.command("serve")
def review_serve(
    directory: Annotated[Path, typer.Argument(help="dataset directory to review")],
    port: Annotated[int, typer.Option(help="port to listen on")] = 8770,
    host: Annotated[str, typer.Option(help="interface to bind")] = "127.0.0.1",
    source: Annotated[Path | None, typer.Option(
        help="checkout of the publishing project, for the source correspondence"
    )] = None,
) -> None:
    """Serve the review API over one dataset directory; `apps/review` renders the interface in front of it."""
    from .review import server

    server.serve(directory, port=port, host=host, source=source)


@review_app.command("shapes")
def review_shapes(
    directory: Annotated[Path, typer.Argument(help="dataset directory whose crops are ordered; the order is written into it")],
    checkpoint: Annotated[Path, typer.Option(help="classifier checkpoint")] = Path("models/classifier/artifacts/best.pt"),
) -> None:
    """Order each character's Quick review crops by shape (needs CUDA)."""
    from .review import quiz_shapes

    for name, value in quiz_shapes.compute(directory, checkpoint=checkpoint).items():
        typer.echo(f"{name:<12} {value:>10}")


@review_app.command("suspects")
def review_suspects(
    directory: Annotated[Path, typer.Argument(help="dataset directory whose crops are marked; the marks are written into it")],
    checkpoint: Annotated[Path, typer.Option(help="classifier checkpoint")] = Path("models/classifier/artifacts/best.pt"),
    lookalikes: Annotated[Path, typer.Option(help="look-alike pairs measured for the checkpoint (`atlas review lookalikes`)")] = Path("models/classifier/artifacts/lookalikes.json"),
) -> None:
    """Mark the Quick review crops the classifier reads as another character (needs CUDA)."""
    from .review import quiz_suspects

    for name, value in quiz_suspects.compute(directory, checkpoint=checkpoint, lookalikes=lookalikes).items():
        typer.echo(f"{name:<12} {value:>10}")


@review_app.command("corpus-suspects")
def review_corpus_suspects(
    target: Annotated[Path, typer.Argument(help="file the corpus glyphs' marks are written to")],
    root: Annotated[Path, typer.Option(help="corpus root")] = Path("work"),
    corpus: Annotated[list[str] | None, typer.Option(help="only this unit corpus; repeat for several")] = None,
    checkpoint: Annotated[Path, typer.Option(help="classifier checkpoint")] = Path("models/classifier/artifacts/best.pt"),
    workers: Annotated[int, typer.Option(help="processes cutting glyphs")] = 8,
    lookalikes: Annotated[Path, typer.Option(help="look-alike pairs measured for the checkpoint (`atlas review lookalikes`)")] = Path("models/classifier/artifacts/lookalikes.json"),
) -> None:
    """Mark the published corpus glyphs the classifier reads as another character (needs CUDA)."""
    from .review import quiz_suspects

    result = quiz_suspects.compute_corpus(root, target, checkpoint=checkpoint, lookalikes=lookalikes,
                                          corpora=corpus, workers=workers)
    typer.echo(json.dumps(result, ensure_ascii=False))


@review_app.command("cut-suspects")
def review_cut_suspects(
    out: Annotated[Path, typer.Argument(help="marks file to write (quiz-cuts.json)")],
    book: Annotated[list[str], typer.Option(help="book key or integer id to score; repeat for several")],
    atlas: Annotated[Path, typer.Option(help="local copy of the site's database")] = Path("work/atlas-v3/out/atlas.sqlite"),
    mirror: Annotated[Path, typer.Option(help="v3 migration mirror mapping source ids to crops")] = Path("work/atlas-v3/out/mirror.sqlite"),
    pages: Annotated[Path, typer.Option(help="page bundles of the local copy of the site")] = Path("work/atlas-v3/out/pages"),
    scans: Annotated[Path, typer.Option(help="cache of page scans fetched from their IIIF services")] = Path("cache/cut-suspects/pages"),
    workers: Annotated[int, typer.Option(help="page scans read at once")] = 3,
) -> None:
    """Mark the pending crops whose box likely cuts the writing wrong, and the cuts flagged or confirmed on the site."""
    from .review import cut_suspects

    result = cut_suspects.run(book, atlas=atlas, mirror=mirror, pages=pages, scans=scans, workers=workers)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
    typer.echo(json.dumps({"books": result["books"], "reports": result["reports"], "suspects": len(result["suspects"])},
                          ensure_ascii=False))


@review_app.command("catalogue-suspects")
def review_catalogue_suspects(
    catalogues: Annotated[list[Path], typer.Argument(help="sealed publications' atlas.sqlite files")],
    target: Annotated[Path, typer.Option(help="file the marks are written to")],
    checkpoint: Annotated[Path, typer.Option(help="classifier checkpoint")] = Path("models/classifier/artifacts/best.pt"),
    lookalikes: Annotated[Path, typer.Option(help="look-alike pairs measured for the checkpoint (`atlas review lookalikes`)")] = Path("models/classifier/artifacts/lookalikes.json"),
) -> None:
    """Mark the crops of sealed publications, keyed as the hosted site serves them (needs CUDA)."""
    from .review import quiz_suspects

    result = quiz_suspects.compute_catalogues(catalogues, target, checkpoint=checkpoint,
                                              lookalikes=lookalikes)
    typer.echo(json.dumps(result, ensure_ascii=False))


@review_app.command("rejudge-suspects")
def review_rejudge_suspects(
    source: Annotated[Path, typer.Argument(help="marks file")],
    target: Annotated[Path, typer.Option(help="file the marks are written to")],
) -> None:
    """Write a marks file again under the current rule on expected readings, without the classifier."""
    from .review import quiz_suspects

    typer.echo(json.dumps(quiz_suspects.rejudge(source, target), ensure_ascii=False))


@review_app.command("shift-repair")
def review_shift_repair(
    directory: Annotated[Path, typer.Argument(help="dataset directory whose blocks are checked")],
    out: Annotated[Path, typer.Option(help="report of every proposed relabel")],
    apply: Annotated[bool, typer.Option(help="record the relabels in the dataset's journal")] = False,
    protect: Annotated[Path | None, typer.Option(help="file of unit ids never relabelled, one per line (reviewed on the site)")] = None,
    checkpoint: Annotated[Path, typer.Option(help="classifier checkpoint")] = Path("models/classifier/artifacts/best.pt"),
    min_p: Annotated[float, typer.Option(help="least probability a relabelled crop shows its new label with")] = 0.8,
    boundaries: Annotated[bool, typer.Option(help="settle the edges of shifted runs instead: where two crops claim one "
                                             "place of the text, relabel the one that belongs further on or withhold "
                                             "the extra box")] = False,
) -> None:
    """Relabel crops whose block is one or two places out of step with its text (needs CUDA)."""
    from .review import shift_boundary, shift_repair

    ids = protect.read_text().split() if protect else ()
    if boundaries:
        result = shift_boundary.run(directory, checkpoint=checkpoint, apply=apply, protect=ids)
        shift_boundary.write(result, out)
    else:
        result = shift_repair.run(directory, checkpoint=checkpoint, apply=apply, protect=ids, min_p=min_p)
        shift_repair.write(result, out)
    typer.echo(json.dumps({k: v for k, v in result.items() if k != "items"}, ensure_ascii=False))


@review_app.command("withheld-release")
def review_withheld_release(
    directory: Annotated[Path, typer.Argument(help="dataset directory whose withheld crops are checked")],
    out: Annotated[Path, typer.Option(help="report of every proposed release")],
    apply: Annotated[bool, typer.Option("--apply/--dry-run", help="record the releases in the dataset's journal")] = False,
    undo: Annotated[bool, typer.Option(help="put back the notes this pass released instead (with --apply; a dry run "
                                       "counts them)")] = False,
    protect: Annotated[Path | None, typer.Option(help="file of unit ids never released, one per line (reviewed on the site)")] = None,
    checkpoint: Annotated[Path, typer.Option(help="classifier checkpoint")] = Path("models/classifier/artifacts/best.pt"),
    min_p: Annotated[float, typer.Option(help="least probability a released crop shows its own label with")] = 0.9,
) -> None:
    """Release withheld crops whose kept box shows the character they are filed under (needs CUDA)."""
    from .review import withheld_release

    if undo:
        result = withheld_release.undo(directory, apply=apply)
    else:
        ids = protect.read_text().split() if protect else ()
        result = withheld_release.run(directory, checkpoint=checkpoint, apply=apply, protect=ids, min_p=min_p)
    withheld_release.write(result, out)
    typer.echo(json.dumps({k: v for k, v in result.items() if k != "items"}, ensure_ascii=False))


@review_app.command("source-duplicates")
def review_source_duplicates(
    directory: Annotated[Path, typer.Argument(help="dataset directory whose hk: and ar: crops are compared")],
    out: Annotated[Path, typer.Option(help="report of every proposed withhold")],
    apply: Annotated[bool, typer.Option("--apply/--dry-run", help="record the withholds in the dataset's journal")] = False,
    undo: Annotated[bool, typer.Option(help="put back the notes this pass wrote instead (with --apply; a dry run "
                                       "counts them)")] = False,
    protect: Annotated[Path | None, typer.Option(help="file of unit ids never withheld, one per line (reviewed on the site)")] = None,
    checkpoint: Annotated[Path, typer.Option(help="classifier checkpoint")] = Path("models/classifier/artifacts/best.pt"),
    min_overlap: Annotated[float, typer.Option(help="least share of the smaller box the two boxes share")] = 0.5,
) -> None:
    """Withhold the worse of two shown hk:/ar: crops of one character on one ink (needs CUDA)."""
    from .review import source_duplicates

    if undo:
        result = source_duplicates.undo(directory, apply=apply)
    else:
        ids = protect.read_text().split() if protect else ()
        result = source_duplicates.run(directory, checkpoint=checkpoint, apply=apply, protect=ids,
                                       min_overlap=min_overlap)
    source_duplicates.write(result, out)
    typer.echo(json.dumps({k: v for k, v in result.items() if k != "items"}, ensure_ascii=False))


@review_app.command("ocr-repair")
def review_ocr_repair(
    directory: Annotated[Path, typer.Argument(help="dataset directory whose OCR-labelled crops are checked")],
    out: Annotated[Path, typer.Option(help="report of every proposed relabel")],
    pages: Annotated[Path, typer.Option(help="page transcriptions (page_texts.parquet of the ainu-records import)")] = Path(
        "work/ainu-records/page_texts.parquet"),
    apply: Annotated[bool, typer.Option(help="record the relabels in the dataset's journal")] = False,
    protect: Annotated[Path | None, typer.Option(help="file of unit ids never relabelled, one per line (reviewed on the site)")] = None,
    checkpoint: Annotated[Path, typer.Option(help="classifier checkpoint that reads the kana the OCR and the "
                                             "transcription disagree on")] = Path("models/classifier/artifacts/best.pt"),
) -> None:
    """Relabel crops whose OCR reading the page's transcription corrects (needs CUDA)."""
    from .review import ocr_repair

    ids = protect.read_text().split() if protect else ()
    result = ocr_repair.run(directory, pages=pages, checkpoint=checkpoint, apply=apply, protect=ids)
    ocr_repair.write(result, out)
    typer.echo(json.dumps({k: v for k, v in result.items() if k not in ("items", "kept")}, ensure_ascii=False))


@review_app.command("ledger-spellings")
def review_ledger_spellings(
    directories: Annotated[list[Path], typer.Argument(help="dataset directories with their review stores")],
    out: Annotated[Path, typer.Option(help="generated spelling table")] = Path("data/vocab/ledger-spellings.tsv"),
) -> None:
    """Count the word spellings attested by current crop claims."""
    from .review import ledger_spellings

    rows = ledger_spellings.count(directories)
    ledger_spellings.write(rows, out)
    typer.echo(f"{len(rows)} spellings")


@review_app.command("sense-candidates")
def review_sense_candidates(
    directory: Annotated[Path, typer.Argument(help="dataset directory with its review store")],
    out: Annotated[Path, typer.Option(help="TSV of every candidate crop")],
    character: Annotated[list[str] | None, typer.Option(help="only crops now filed under this character")] = None,
) -> None:
    """List looked-at crops whose character differs from their source text, and count the pairs."""
    from .review import sense_candidates

    rows = sense_candidates.candidates(directory, characters=character or ())
    sense_candidates.write(rows, out)
    for found, source, crops, documents in sense_candidates.pairs(rows)[:20]:
        typer.echo(f"{found} {source} {crops:>6} crops {documents:>4} documents")
    typer.echo(f"{len(rows)} candidates")


@review_app.command("consensus-relabel")
def review_consensus_relabel(
    directory: Annotated[Path, typer.Argument(help="dataset directory whose crops are checked")],
    out: Annotated[Path, typer.Option(help="report of every proposed relabel")],
    apply: Annotated[bool, typer.Option("--apply/--dry-run", help="record the relabels in the dataset's journal")] = False,
    undo: Annotated[bool, typer.Option(help="restore what this method's relabels replaced instead (with --apply; "
                                       "a dry run lists them)")] = False,
    setting: Annotated[str, typer.Option(help="bar a relabel has to clear: strict, default or loose")] = "default",
    similar: Annotated[Path, typer.Option(help="similar-crop index revision (`atlas similar index`)")] = Path("work/similar/current"),
    export: Annotated[list[Path] | None, typer.Option(help="catalogue export whose labels and pages replace the index's "
                                                      "for crops outside the dataset; repeat in publication order")] = None,
    protect: Annotated[Path | None, typer.Option(help="file of unit ids never relabelled, one per line (reviewed on the site)")] = None,
    reviews: Annotated[Path | None, typer.Option(help="the site's review export (/atlas/reviews.json), to measure the rule against")] = None,
    checkpoint: Annotated[Path, typer.Option(help="classifier checkpoint")] = Path("models/classifier/artifacts/best.pt"),
) -> None:
    """Relabel crops whose nearest crops and the classifier agree on another character (needs CUDA)."""
    from .review import consensus_relabel

    if undo:
        result = consensus_relabel.undo(directory, apply=apply)
    else:
        if setting not in consensus_relabel.SETTINGS:
            raise typer.BadParameter(f"setting must be one of {', '.join(consensus_relabel.SETTINGS)}")
        ids = set(protect.read_text().split()) if protect else set()
        site = json.loads(reviews.read_text()) if reviews else None
        verdicts = consensus_relabel.last_reviews(site) if site else {}
        # A crop reviewed on the site is protected whether or not the protect file names it.
        ids |= set(verdicts)
        seen = {k: v["label"] for k, v in verdicts.items() if v.get("label")} or None
        result = consensus_relabel.run(directory, similar=similar, checkpoint=checkpoint, setting=setting, apply=apply,
                                       protect=ids, exports=export or (), seen=seen)
        if site:
            result["measured"] = consensus_relabel.evaluate(result, site)
    consensus_relabel.write(result, out)
    typer.echo(json.dumps({k: v for k, v in result.items() if k != "items"}, ensure_ascii=False))


@review_app.command("neighbour-agreement")
def review_neighbour_agreement(
    similar: Annotated[Path, typer.Option(help="similar-crop index revision (`atlas similar index`)")] = Path("work/similar/current"),
    mirror: Annotated[Path, typer.Option(help="v3 migration mirror mapping source ids to crops and pages")] = Path("work/atlas-v3/out/mirror.sqlite"),
    atlas: Annotated[Path | None, typer.Option(help="local copy of the site's database, to measure the bar against its reviews")] = None,
    k: Annotated[int, typer.Option(help="nearest crops a crop is judged by")] = 20,
    out: Annotated[Path | None, typer.Option(help="report of the counts and the measurement")] = None,
) -> None:
    """Count, for every crop, how many of its nearest crops carry its label (needs CUDA at corpus size)."""
    from .review import neighbour_agreement

    result = neighbour_agreement.run(similar.resolve(), mirror=mirror, atlas=atlas, k=k)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
    typer.echo(json.dumps(result, ensure_ascii=False))


@review_app.command("agreed-marks")
def review_agreed_marks(
    similar: Annotated[Path, typer.Option(help="similar-crop index revision (`atlas similar index`)")] = Path("work/similar/current"),
    mirror: Annotated[Path, typer.Option(help="v3 migration mirror mapping source ids to crops")] = Path("work/atlas-v3/out/mirror.sqlite"),
    atlas: Annotated[Path, typer.Option(help="local copy of the site's database, for each crop's label, 字種, book and state")] = Path("work/atlas-v3/out/atlas.sqlite"),
    k: Annotated[int, typer.Option(help="nearest crops of the 字種 a written form is judged by")] = 10,
) -> None:
    """Mark the pending crops agreed on character and written form, and those whose neighbours carry another form."""
    from .review import agreed_marks

    typer.echo(json.dumps(agreed_marks.run(similar.resolve(), mirror=mirror, atlas=atlas, k=k), ensure_ascii=False))


@review_app.command("written-forms")
def review_written_forms(
    similar: Annotated[Path, typer.Option(help="similar-crop index revision (`atlas similar index`)")] = Path("work/similar/current"),
    mirror: Annotated[Path, typer.Option(help="v3 migration mirror mapping source ids to crops")] = Path("work/atlas-v3/out/mirror.sqlite"),
    atlas: Annotated[Path, typer.Option(help="local copy of the site's database, for each crop's book and character")] = Path("work/atlas-v3/out/atlas.sqlite"),
    pages: Annotated[Path, typer.Option(help="page bundles of the local copy of the site")] = Path("work/atlas-v3/out/pages"),
    out: Annotated[Path | None, typer.Option(help="report of every pair")] = None,
) -> None:
    """Find crops filed under a character that are written as its variant."""
    from .review import written_forms

    result = written_forms.run(similar.resolve(), mirror=mirror, atlas=atlas, pages=pages)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
    typer.echo(json.dumps({k: v for k, v in result.items() if k != "items"}, ensure_ascii=False))


@review_app.command("written-form-sheets")
def review_written_form_sheets(
    out: Annotated[Path, typer.Option(help="HTML page to write")],
    similar: Annotated[Path, typer.Option(help="similar-crop index revision holding written-forms.parquet")] = Path("work/similar/current"),
    mirror: Annotated[Path, typer.Option(help="v3 migration mirror mapping source ids to crops")] = Path("work/atlas-v3/out/mirror.sqlite"),
    atlas: Annotated[Path, typer.Option(help="local copy of the site's database, for book titles")] = Path("work/atlas-v3/out/atlas.sqlite"),
    pages: Annotated[Path, typer.Option(help="page bundles of the local copy of the site")] = Path("work/atlas-v3/out/pages"),
    media: Annotated[Path, typer.Option(help="cache of display crops fetched from the site")] = Path("work/similar/media"),
    base: Annotated[str, typer.Option(help="site that serves the display crops the cache lacks")] = "https://glyphatlas.org",
) -> None:
    """Draw the crops `written-forms` found as rows, one row for each book."""
    from .review import written_form_sheets

    typer.echo(json.dumps(written_form_sheets.run(similar.resolve(), out, mirror=mirror, atlas=atlas, pages=pages,
                                                  media=media, base=base)))


@review_app.command("lookalikes")
def review_lookalikes(
    split: Annotated[Path, typer.Argument(help="held-out classifier split")] = Path("work/classifier-combined/test.parquet"),
    target: Annotated[Path, typer.Option(help="file the pairs are written to")] = Path("models/classifier/artifacts/lookalikes.json"),
    checkpoint: Annotated[Path, typer.Option(help="classifier checkpoint")] = Path("models/classifier/artifacts/best.pt"),
) -> None:
    """Measure which characters the classifier confuses, for the suspect marks to expect (needs CUDA)."""
    from .review import quiz_suspects

    result = quiz_suspects.measure_lookalikes(split, target, checkpoint=checkpoint)
    typer.echo(json.dumps(result, ensure_ascii=False))


@review_app.command("apply")
def review_apply(directory: Annotated[Path, typer.Argument(help="dataset directory to write back")]) -> None:
    """Write the reviewed state to the tables and the events to reviews.jsonl."""
    from .review import store

    for name, rows in store.apply(directory).items():
        typer.echo(f"{name:<12} {rows:>10}")


@review_app.command("propose-marks")
def review_propose_marks(
    directory: Annotated[Path, typer.Argument(help="dataset directory whose pages are searched")],
    page: Annotated[list[str] | None, typer.Option("--page", help="page id; repeat for several")] = None,
    document: Annotated[list[str] | None, typer.Option("--document", help="document id; repeat for several")] = None,
) -> None:
    """Propose the interlinear marks and circles of page photos, for a reviewer to confirm.

    Searches every page with a cached photo, or the pages named and the pages of the documents named.
    A page already searched by this version of the proposer is left as it is."""
    from PIL import Image

    try:
        import cv2  # noqa: F401
        import numpy  # noqa: F401

        from . import interlinear
    except ImportError as error:
        typer.echo(f"propose-marks needs the `marks` extra ({error.name} is missing): uv sync --extra marks", err=True)
        raise typer.Exit(2) from error
    from .review.characters import page_digest
    from .review.server import cached_image
    from .review.store import Store

    store = Store(directory)
    pages = sorted(store.pages().values(), key=lambda record: (record.document_id, record.seq, record.id))
    missing = set(page or ()) - {record.id for record in pages}
    if missing:
        raise typer.BadParameter(f"no page {', '.join(sorted(missing))}")
    if page or document:
        pages = [record for record in pages
                 if record.id in set(page or ()) or record.document_id in set(document or ())]
    totals = {"created": 0, "retired": 0}
    for record in pages:
        digest = page_digest(record)
        path = cached_image(digest) if digest else None
        if path is None or not record.width or not record.height:
            typer.echo(f"{record.id:<40} no cached photo")
            continue
        with Image.open(path) as image:
            proposals = interlinear.propose(image)
            size = image.size
        result = store.propose_units(record.id, proposals, interlinear.PROPOSER, image_size=size)
        if result["skipped"]:
            typer.echo(f"{record.id:<40} already proposed by {interlinear.PROPOSER}")
            continue
        marks = sum(1 for proposal in proposals if proposal.kind == "mark")
        typer.echo(f"{record.id:<40} {marks:>4} marks {len(proposals) - marks:>4} circles "
                   f"{len(result['created']):>4} recorded {len(result['retired']):>4} retired")
        totals["created"] += len(result["created"])
        totals["retired"] += len(result["retired"])
    typer.echo(f"{'recorded':<40} {totals['created']:>4}")
    if totals["retired"]:
        typer.echo(f"{'retired':<40} {totals['retired']:>4}")


@review_app.command("propose-characters")
def review_propose_characters(
    directory: Annotated[Path, typer.Argument(help="dataset directory whose pages are searched")],
    page: Annotated[list[str] | None, typer.Option("--page", help="page id; repeat for several")] = None,
    document: Annotated[list[str] | None, typer.Option("--document", help="document id; repeat for several")] = None,
    script: Annotated[str, typer.Option(help="script the proposed characters are filed under, e.g. tangut")] = "unknown",
    onnx: Annotated[Path | None, typer.Option(help="detector export")] = None,
    score: Annotated[float, typer.Option(help="detector score cutoff")] = 0.02,
    nms: Annotated[float, typer.Option(help="IoU above which a lower-scoring box is suppressed")] = 0.2,
    split: Annotated[bool, typer.Option("--split", help="cut a box that holds two stacked characters")] = False,
    scale: Annotated[float, typer.Option(min=0.25, max=4.0, help="resize the page by this before detecting, for "
                                         "characters smaller than the detector's 50 to 120 px")] = 1.0,
    fill: Annotated[list[float] | None, typer.Option(
        "--fill", min=0.25, max=4.0, help="also detect at this scale and add what no box covers; repeat for several")] = None,
    ink: Annotated[bool, typer.Option("--ink", help="drop a box that holds none of the page's ink: one on a red "
                                                    "ruling, a seal, a stain or bare paper")] = False,
) -> None:
    """Propose the character boxes of page photos that have no transcription, for reviewers to read.

    Searches every page with a cached photo, or the pages named and the pages of the documents named.
    A page already searched by this version of the proposer is left as it is."""
    from PIL import Image

    from . import character_proposals
    from .ainu import DEFAULT_ONNX
    from .detect import Detector
    from .review.characters import page_digest
    from .review.server import cached_image
    from .review.store import Store
    from .schema import Script

    try:
        filed = Script(script)
    except ValueError as error:
        raise typer.BadParameter(f"no script {script!r}") from error
    model = onnx or DEFAULT_ONNX
    if not model.is_file():
        raise typer.BadParameter(f"no detector export at {model}")
    store = Store(directory)
    pages = sorted(store.pages().values(), key=lambda record: (record.document_id, record.seq, record.id))
    missing = set(page or ()) - {record.id for record in pages}
    if missing:
        raise typer.BadParameter(f"no page {', '.join(sorted(missing))}")
    unknown = set(document or ()) - {record.document_id for record in pages}
    if unknown:
        raise typer.BadParameter(f"no document {', '.join(sorted(unknown))}")
    version = character_proposals.proposer(model, score=score, nms=nms, split=split, scale=scale, fill=fill or (),
                                           ink=ink)
    detector = Detector(model, score=score, nms=nms)
    if page or document:
        pages = [record for record in pages
                 if record.id in set(page or ()) or record.document_id in set(document or ())]
    totals = {"created": 0, "retired": 0}
    for record in pages:
        digest = page_digest(record)
        path = cached_image(digest) if digest else None
        if path is None or not record.width or not record.height:
            typer.echo(f"{record.id:<40} no cached photo")
            continue
        with Image.open(path) as image:
            proposals = character_proposals.propose(image.convert("RGB"), detector, split=split, scale=scale,
                                                    fill=fill or (), ink=ink)
            size = image.size
        result = store.propose_units(record.id, proposals, version, image_size=size, script=filed)
        if result["skipped"]:
            typer.echo(f"{record.id:<40} already proposed by {version}")
            continue
        typer.echo(f"{record.id:<40} {len(proposals):>4} boxes {len(result['created']):>4} recorded "
                   f"{len(result['retired']):>4} retired")
        totals["created"] += len(result["created"])
        totals["retired"] += len(result["retired"])
    typer.echo(f"{'recorded':<40} {totals['created']:>4}")
    if totals["retired"]:
        typer.echo(f"{'retired':<40} {totals['retired']:>4}")


@review_app.command("propose-columns")
def review_propose_columns(
    directory: Annotated[Path, typer.Argument(help="dataset directory whose pages are searched")],
    page: Annotated[list[str] | None, typer.Option("--page", help="page id; repeat for several")] = None,
    document: Annotated[list[str] | None, typer.Option("--document", help="document id; repeat for several")] = None,
    script: Annotated[str, typer.Option(help="script the proposed characters are filed under, e.g. tangut")] = "unknown",
) -> None:
    """Propose the characters a page's columns hold where its boxes leave a gap, for reviewers to read.

    Searches every page with a cached photo and active boxes, or the pages named and the pages of the
    documents named. A page already searched by this version of the proposer is left as it is."""
    from PIL import Image

    from . import column_proposals
    from .review.characters import page_digest
    from .review.server import cached_image
    from .review.store import Store
    from .schema import Box, Script

    try:
        filed = Script(script)
    except ValueError as error:
        raise typer.BadParameter(f"no script {script!r}") from error
    store = Store(directory)
    pages = sorted(store.pages().values(), key=lambda record: (record.document_id, record.seq, record.id))
    missing = set(page or ()) - {record.id for record in pages}
    if missing:
        raise typer.BadParameter(f"no page {', '.join(sorted(missing))}")
    unknown = set(document or ()) - {record.document_id for record in pages}
    if unknown:
        raise typer.BadParameter(f"no document {', '.join(sorted(unknown))}")
    version = column_proposals.proposer()
    if page or document:
        pages = [record for record in pages
                 if record.id in set(page or ()) or record.document_id in set(document or ())]
    totals = {"created": 0}
    for record in pages:
        digest = page_digest(record)
        path = cached_image(digest) if digest else None
        if path is None or not record.width or not record.height:
            typer.echo(f"{record.id:<40} no cached photo")
            continue
        with Image.open(path) as image:
            sx, sy = image.width / record.width, image.height / record.height
            # Every column proposal is left out: an earlier version's are retired as this one is
            # recorded, and a kept one stands against its replacement in the store.
            boxes = [Box(x=round(unit.box.x * sx), y=round(unit.box.y * sy), w=round(unit.box.w * sx),
                         h=round(unit.box.h * sy))
                     for unit in store.units_of_page(record.id)
                     if unit.box and not unit.meta.get("proposer", "").startswith(f"{column_proposals.FAMILY}-")]
            proposals = column_proposals.propose(image.convert("RGB"), boxes)
            size = image.size
        result = store.propose_units(record.id, proposals, version, image_size=size, script=filed)
        if result["skipped"]:
            typer.echo(f"{record.id:<40} already proposed by {version}")
            continue
        typer.echo(f"{record.id:<40} {len(boxes):>4} boxes {len(result['created']):>4} recorded")
        totals["created"] += len(result["created"])
    typer.echo(f"{'recorded':<40} {totals['created']:>4}")


@review_app.command("replay")
def review_replay(directory: Annotated[Path, typer.Argument(help="dataset directory to rebuild")]) -> None:
    """Rebuild the review state from the tables and the log and check that it matches."""
    from .review import store

    counts = store.replay(directory)
    for name, rows in counts.items():
        typer.echo(f"{name:<12} {rows:>10}")


@import_app.command("honkoku-lines")
def import_honkoku_lines(
    out: Annotated[Path, typer.Option(help="directory for documents, pages and lines")] = Path("work/honkoku-lines"),
    items: Annotated[str | None, typer.Option(help="comma-separated item ids")] = None,
    licence: Annotated[str | None, typer.Option(help="comma-separated image licences to keep")] = None,
    limit: Annotated[int | None, typer.Option(help="stop after this many lines")] = None,
) -> None:
    """Import Honkoku-Lines from the cached Hugging Face files."""
    from .importers import honkoku_lines

    counts = honkoku_lines.import_all(
        out,
        items=items.split(",") if items else None,
        licences=licence.split(",") if licence else None,
        limit=limit,
    )
    for name, rows in counts.items():
        typer.echo(f"{name:<16} {rows:>10}")
    typer.echo(f"-> {out}")


@import_app.command("kokatsuji")
def import_kokatsuji(
    zip_path: Annotated[Path | None, typer.Option("--zip", help="the archive of the 古活字データセット")] = None,
    out: Annotated[Path, typer.Option(help="directory for the tables")] = Path("work/kokatsuji"),
) -> None:
    """Import the 古活字データセット."""
    from .importers import kokatsuji

    counts = kokatsuji.import_all(out, zip_path=zip_path)
    for name, rows in counts.items():
        typer.echo(f"{name:<12} {rows:>10}")
    typer.echo(f"-> {out}")


@import_app.command("ndl-minhon")
def import_ndl_minhon(
    zip_path: Annotated[Path | None, typer.Option("--zip", help="the NDL archive")] = None,
    unpacked: Annotated[Path | None, typer.Option(help="an unpacked copy of the archive")] = None,
    out: Annotated[Path, typer.Option(help="directory for the tables")] = Path("work/ndl-minhon"),
    limit: Annotated[int | None, typer.Option(help="stop after this many pages")] = None,
) -> None:
    """Import the NDL古典籍OCR学習用データセット."""
    from .importers import ndl_minhon

    counts = ndl_minhon.import_all(out, zip_path=zip_path, unpacked=unpacked, limit=limit)
    for name, rows in counts.items():
        typer.echo(f"{name:<12} {rows:>10}")
    typer.echo(f"-> {out}")


@import_app.command("viet-dien")
def import_viet_dien(
    text_id: Annotated[list[int] | None, typer.Option(min=1, help="upstream text id; repeat for several works")] = None,
    limit: Annotated[int, typer.Option(min=0, help="work limit; 0 selects all; text ids override this")] = 1,
    page_limit: Annotated[int, typer.Option(min=0, help="pages per work; 0 selects all")] = 10,
    bulk_text: Annotated[bool, typer.Option(help="use whole-book text exports; correction flags and scan URLs remain unknown")] = False,
    cache: Annotated[Path, typer.Option(help="API snapshot cache; use a new directory to refresh")] = Path("cache/viet-dien"),
    out: Annotated[Path, typer.Option(help="directory for this selection's tables")] = Path("work/viet-dien"),
    offline: Annotated[bool, typer.Option(help="read only the cache; a response missing from it fails")] = False,
) -> None:
    """Import Việt Điển Hán-Nôm page text and scan links."""
    from .importers import viet_dien

    counts = viet_dien.import_all(out, cache=cache, text_ids=text_id, limit=limit, page_limit=page_limit,
                                  bulk_text=bulk_text, offline=offline)
    for name, rows in counts.items():
        typer.echo(f"{name:<12} {rows:>10}")
    typer.echo(f"-> {out}")


@import_app.command("honkoku-data")
def import_honkoku_data(
    clone: Annotated[Path | None, typer.Option(help="a clone of honkoku-data")] = None,
    projects: Annotated[str | None, typer.Option(help="comma-separated project ids")] = None,
    limit: Annotated[int | None, typer.Option(help="stop after this many entries")] = None,
    out: Annotated[Path, typer.Option(help="directory for the tables")] = Path("work/honkoku-data"),
    reuse: Annotated[
        list[Path] | None,
        typer.Option(help="existing dataset directories to reuse resolved manifest pages from"),
    ] = None,
    no_reuse: Annotated[
        bool, typer.Option("--no-reuse", help="do not auto-reuse work/honkoku-collection/current")
    ] = False,
    retry_failed: Annotated[
        bool, typer.Option("--retry-failed", help="retry recently failed manifest URLs instead of using failure cache")
    ] = False,
    workers: Annotated[int, typer.Option(help="concurrent host workers")] = 12,
    quiet: Annotated[bool, typer.Option("--quiet", help="suppress progress output")] = False,
) -> None:
    """Import みんなで翻刻データ v3 and the manifests."""
    from .importers import honkoku_data

    reuse_dirs: list[Path] = list(reuse or [])
    if not no_reuse and not reuse_dirs:
        default_reuse = Path("work/honkoku-collection/current")
        if default_reuse.is_dir():
            reuse_dirs.append(default_reuse)

    def on_progress(event: dict) -> None:
        if not quiet:
            typer.echo(honkoku_data.format_progress(event), err=True)

    counts = honkoku_data.import_all(
        out,
        clone=clone,
        projects=projects.split(",") if projects else None,
        limit=limit,
        workers=workers,
        reuse=reuse_dirs or None,
        retry_failed=retry_failed,
        progress=on_progress,
        progress_file=out / ".import-progress.json",
    )
    for name, rows in counts.items():
        typer.echo(f"{name:<22} {rows:>10}")
    typer.echo(f"-> {out}")


@import_app.command("ainu-records")
def import_ainu_records(
    out: Annotated[Path, typer.Option(help="directory for the tables")] = Path("work/ainu-records"),
    limit: Annotated[int | None, typer.Option(help="stop after this many entries")] = None,
    only: Annotated[str | None, typer.Option(help="comma-separated entry ids")] = None,
) -> None:
    """Import the アイヌ関連資料 project of みんなで翻刻."""
    from .importers import ainu_records

    counts = ainu_records.import_all(
        out, limit=limit, only=only.split(",") if only else None
    )
    for name, rows in counts.items():
        typer.echo(f"{name:<14} {rows:>10}")
    typer.echo(f"-> {out}")


@import_app.command("honkoku-collection")
def import_honkoku_collection(
    collection: Annotated[Path, typer.Option(help="the honkoku-collection dataset root")] = Path("work/honkoku-collection"),
    selection: Annotated[Path, typer.Option(help="the curated project list")] = Path("data/selections/honkoku-user-projects.yaml"),
    honkoku_lines: Annotated[
        Path | None, typer.Option(help="Honkoku-Lines dataset, to skip pages it already covers")
    ] = Path("work/honkoku-lines"),
    out: Annotated[Path, typer.Option(help="directory for the tables")] = Path("work/honkoku-user"),
) -> None:
    """Import user-created みんなで翻刻 projects already collected into work/honkoku-collection."""
    from .importers import honkoku_collection

    counts = honkoku_collection.import_all(
        out, collection=collection, selection=selection, honkoku_lines=honkoku_lines
    )
    for name, rows in counts.items():
        typer.echo(f"{name:<28} {rows:>10}")
    typer.echo(f"-> {out}")


@import_app.command("hilab")
def import_hilab(
    download: Annotated[bool, typer.Option("--download", help="extract the crops into the cache")] = False,
    limit: Annotated[int | None, typer.Option(help="stop after this many members")] = None,
    out: Annotated[Path, typer.Option(help="directory for the table")] = Path("work/hilab"),
) -> None:
    """Import the 東京大学史料編纂所 くずし字データセット."""
    from .importers import hilab

    counts = hilab.import_all(out, download=download, limit=limit)
    for name, rows in counts.items():
        typer.echo(f"{name:<16} {rows:>10}")
    typer.echo(f"-> {out}")


@import_app.command("hng")
def import_hng(
    clone: Annotated[Path | None, typer.Option(help="a clone of hng-basic-data")] = None,
    sources: Annotated[str | None, typer.Option(help="comma-separated HNG source ids")] = None,
    limit: Annotated[int | None, typer.Option(help="stop after this many crops")] = None,
    out: Annotated[Path, typer.Option(help="directory for the tables")] = Path("work/hng"),
) -> None:
    """Import the 漢字字体規範史データセット (HNG) basic dataset."""
    from .importers import hng

    counts = hng.import_all(out, clone=clone, sources=sources.split(",") if sources else None, limit=limit)
    for name, rows in counts.items():
        typer.echo(f"{name:<12} {rows:>10}")
    typer.echo(f"-> {out}")


@import_app.command("hng-kiridashi")
def import_hng_kiridashi(
    clone: Annotated[Path | None, typer.Option(help="a clone of hng-kiridashi-data")] = None,
    basic: Annotated[Path | None, typer.Option(help="a clone of hng-basic-data")] = None,
    limit: Annotated[int | None, typer.Option(help="stop after this many rows")] = None,
    out: Annotated[Path, typer.Option(help="directory for the tables")] = Path("work/hng-kiridashi"),
) -> None:
    """Import the HNG 切り出しデータ: character boxes on Gallica pages."""
    from .importers import hng_kiridashi

    counts = hng_kiridashi.import_all(out, clone=clone, basic=basic, limit=limit)
    for name, rows in counts.items():
        typer.echo(f"{name:<12} {rows:>10}")


@import_app.command("daijiten")
def import_daijiten(
    clone: Annotated[Path | None, typer.Option(help="a clone of HNG daijiten-data")] = None,
    manifest: Annotated[Path | None, typer.Option(help="cached NDL 950498 IIIF manifest JSON")] = None,
    fetch_manifest: Annotated[bool, typer.Option(help="fetch NDL 950498 IIIF manifest when uncached")] = True,
    unihan: Annotated[Path | None, typer.Option(help="Unihan zip or Unihan_DictionaryIndices.txt for kMorohashi")] = None,
    use_unihan: Annotated[bool, typer.Option(help="resolve missing UCS via Unihan kMorohashi")] = True,
    limit: Annotated[int | None, typer.Option(help="stop after this many crops")] = None,
    out: Annotated[Path, typer.Option(help="directory for the tables")] = Path("work/daijiten"),
) -> None:
    """Import the Daijiten (上田万年等編『大字典』, 1917) headword dataset from HNG daijiten-data."""
    from .importers import daijiten

    counts = daijiten.import_all(
        out,
        clone=clone,
        manifest=manifest,
        fetch_manifest=fetch_manifest,
        unihan=unihan,
        use_unihan=use_unihan,
        limit=limit,
    )
    for name, rows in counts.items():
        typer.echo(f"{name:<18} {rows:>10}")


@import_app.command("rare-compendium")
def import_rare_compendium(
    cache: Annotated[Path | None, typer.Option(help="cache directory for export.json, media/, and crops/")] = None,
    export: Annotated[Path | None, typer.Option(help="path to a local RCC JSON export")] = None,
    refresh: Annotated[bool, typer.Option(help="re-download export.json from rare.glyphatlas.org")] = False,
    offline: Annotated[bool, typer.Option(help="use only already-cached media files without downloading")] = False,
    limit: Annotated[int | None, typer.Option(help="stop after this many crops")] = None,
    out: Annotated[Path, typer.Option(help="directory for the tables")] = Path("work/rare-compendium"),
) -> None:
    """Import sighting glyph crops from the Rare Character Compendium (珍字集覽, rare.glyphatlas.org)."""
    from .importers import rare_compendium

    counts = rare_compendium.import_all(
        out,
        cache=cache,
        export_path=export,
        refresh=refresh,
        offline=offline,
        limit=limit,
    )
    for name, rows in counts.items():
        typer.echo(f"{name:<18} {rows:>10}")


@import_app.command("irg-ws2024")
def import_irg_ws2024(
    cache: Annotated[Path | None, typer.Option(help="cache directory for TSV, ORT JSON, evidence, and crops")] = None,
    tsv: Annotated[Path | None, typer.Option(help="path to a local irg-ws2024.tsv")] = None,
    serial: Annotated[list[str] | None, typer.Option(help="WS2024 5-digit serial to import (repeatable)")] = None,
    refresh: Annotated[bool, typer.Option(help="re-download TSV and ORT metadata")] = False,
    offline: Annotated[bool, typer.Option(help="use only already-cached ORT and evidence files")] = False,
    limit: Annotated[int | None, typer.Option(help="stop after this many crops")] = None,
    out: Annotated[Path, typer.Option(help="directory for the tables")] = Path("work/irg-ws2024"),
) -> None:
    """Import evidence glyph crops from IRG Working Set 2024 (hc.jsecs.org/irg/ws2024/)."""
    from .importers import irg_ws2024

    serials = {s.strip().zfill(5) for s in serial if s.strip()} if serial else None
    counts = irg_ws2024.import_all(
        out,
        cache=cache,
        tsv_path=tsv,
        serials=serials,
        refresh=refresh,
        offline=offline,
        limit=limit,
    )
    for name, rows in counts.items():
        typer.echo(f"{name:<18} {rows:>10}")


@import_app.command("irg-ws-archive")
def import_irg_ws_archive(
    cache: Annotated[Path | None, typer.Option(help="cache directory for TSV, ORT JSON, evidence, and crops")] = None,
    tsv: Annotated[Path | None, typer.Option(help="path to a local irg-ws-archive.tsv")] = None,
    ws: Annotated[list[str] | None, typer.Option(help="working set to import (ws2017 or ws2021, repeatable)")] = None,
    refresh: Annotated[bool, typer.Option(help="re-download TSV and ORT metadata")] = False,
    offline: Annotated[bool, typer.Option(help="use only already-cached ORT and evidence files")] = False,
    limit: Annotated[int | None, typer.Option(help="stop after this many crops")] = None,
    out: Annotated[Path, typer.Option(help="directory for the tables")] = Path("work/irg-ws-archive"),
) -> None:
    """Import archived IRG WS2017 & WS2021 evidence glyph crops from hc.jsecs.org/irg/."""
    from .importers import irg_ws_archive

    sets = {w.strip().lower() for w in ws if w.strip()} if ws else None
    counts = irg_ws_archive.import_all(
        out,
        cache=cache,
        tsv_path=tsv,
        sets=sets,
        refresh=refresh,
        offline=offline,
        limit=limit,
    )
    for name, rows in counts.items():
        typer.echo(f"{name:<18} {rows:>10}")


@import_app.command("nijl-kokusho")
def import_nijl_kokusho(
    bid: Annotated[list[str] | None, typer.Option(help="国書データベース BID to import (repeatable)")] = None,
    limit: Annotated[int, typer.Option(help="books to discover when --bid is not given (0 for all)")] = 10,
    cache: Annotated[Path | None, typer.Option(help="directory for cloned <BID>_text repositories")] = None,
    offline: Annotated[bool, typer.Option(help="read only already-cached clones and manifests")] = False,
    out: Annotated[Path, typer.Option(help="directory for the tables")] = Path("work/nijl-kokusho"),
) -> None:
    """Import NIJL「日本古典籍体現系オープンデータセット」(NDL古典籍OCR v3) line tables."""
    from .importers import nijl_kokusho

    counts = nijl_kokusho.import_all(out, bids=bid, limit=limit, cache=cache, offline=offline)
    for name, rows in counts.items():
        typer.echo(f"{name:<18} {rows:>10}")
    typer.echo(f"-> {out}")


@import_app.command("tangut-coins")
def import_tangut_coins(
    source: Annotated[Path | None, typer.Option(help="the source record")] = None,
    out: Annotated[Path, typer.Option(help="directory for the tables")] = Path("work/tangut-coins"),
    cache: Annotated[Path | None, typer.Option(help="image cache directory")] = None,
) -> None:
    """Import West's Tangut coin photographs and drawings, to crop and identify their characters."""
    from .importers import tangut_coins

    try:
        summary = tangut_coins.collect(source or tangut_coins.DEFAULT_SOURCE, out, cache=cache)
    except tangut_coins.CoinSourceError as error:
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(1) from error
    typer.echo(f"documents     {summary['documents']:>10}")
    typer.echo(f"pages         {summary['pages']:>10}")
    typer.echo(f"photographs   {summary['photographs']:>10}")
    typer.echo(f"skipped       {len(summary['skipped']):>10}")
    typer.echo(f"-> {out}")


@import_app.command("tangut-tongyin")
def import_tangut_tongyin(
    scans: Annotated[Path, typer.Argument(help="directory of the volume's page scans, 00000040.jpg onwards")],
    out: Annotated[Path, typer.Option(help="directory for the tables")] = Path("work/tangut-tongyin"),
    cache: Annotated[Path | None, typer.Option(help="image cache directory")] = None,
) -> None:
    """Import the head characters of 同音 (甲種本 and 乙種本) from the plates of 俄藏黑水城文獻 vol. 7."""
    from .importers import tangut_tongyin

    try:
        summary = tangut_tongyin.collect(scans, out, cache=cache)
    except tangut_tongyin.TongyinSourceError as error:
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(1) from error
    typer.echo(f"pages         {summary['pages']:>10}")
    typer.echo(f"lines         {summary['lines']:>10}")
    typer.echo(f"units         {summary['units']:>10}")
    for quality, count in summary["left_out"].items():
        typer.echo(f"{quality:<13} {count:>10}")
    typer.echo(f"-> {out}")


@import_app.command("tensho")
def import_tensho(
    books: Annotated[list[str], typer.Argument(help="books of the dataset, such as TE00039 or TE00024")],
    scans: Annotated[
        Path | None, typer.Option(help="directory of the page images of a book whose pages are files (TE00039)")
    ] = None,
    out: Annotated[Path, typer.Option(help="directory for the tables")] = Path("work/codh-tensho"),
    cache: Annotated[Path | None, typer.Option(help="image cache directory")] = None,
) -> None:
    """Import the seal forms of books of CODH's 篆書字体データセット, each box on its page."""
    from .importers import tensho

    try:
        summary = tensho.collect(books, out, scans=scans, cache=cache)
    except tensho.TenshoSourceError as error:
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(1) from error
    typer.echo(f"pages         {summary['pages']:>10}")
    typer.echo(f"lines         {summary['lines']:>10}")
    typer.echo(f"units         {summary['units']:>10}")
    typer.echo(f"  seal        {summary['seal']:>10}")
    typer.echo(f"  on the 親字 {summary['parent']:>10}")
    typer.echo(f"not placed    {summary['left_out']:>10}")
    typer.echo(f"page replaced {summary['replaced']:>10}")
    typer.echo(f"-> {out}")


@audit_app.command("sample")
def audit_sample(
    directory: Annotated[Path, typer.Argument(help="dataset directory holding the run's units")],
    n: Annotated[int, typer.Option(help="units to draw")] = 2000,
    strata: Annotated[str, typer.Option(help="comma-separated strata: document, script, kind")] = "document,script",
    seed: Annotated[int, typer.Option(help="seed of the draw")] = 0,
    run: Annotated[str | None, typer.Option(help="only units of this alignment run")] = None,
    sample_id: Annotated[str | None, typer.Option("--id", help="name of the sample")] = None,
    replace: Annotated[bool, typer.Option("--replace", help="redraw over an existing sample")] = False,
) -> None:
    """Draw a blind audit sample of the units the pipeline accepted."""
    from . import audit

    counts = audit.sample(
        directory,
        n=n,
        strata=[name.strip() for name in strata.split(",") if name.strip()],
        seed=seed,
        run=run,
        sample_id=sample_id,
        replace=replace,
    )
    for name, value in counts.items():
        typer.echo(f"{name:<18} {value:>8}")


@audit_app.command("report")
def audit_report(
    directory: Annotated[Path, typer.Argument(help="dataset directory the sample was drawn from")],
    sample: Annotated[str, typer.Option(help="sample id")],
    out: Annotated[Path | None, typer.Option(help="write the Markdown here instead of stdout")] = None,
) -> None:
    """Score a stored audit sample and print the precision it shows."""
    from . import audit

    markdown = audit.report(directory, sample=sample, out=out)
    if out:
        typer.echo(f"-> {out}")
    else:
        typer.echo(markdown)


@ainu_app.command("derive")
def ainu_derive(
    directory: Annotated[Path, typer.Argument(help="dataset directory of the imported records")] = Path("work/ainu-records"),
    run: Annotated[str, typer.Option(help="run configuration under models/align/runs/<name>.yaml")] = "pilot-v1",
    onnx: Annotated[Path | None, typer.Option(help="detector export to derive the columns with")] = None,
    score: Annotated[float | None, typer.Option(help="detector score cutoff")] = None,
    limit: Annotated[int | None, typer.Option(help="stop after this many pages")] = None,
    align: Annotated[bool, typer.Option("--align/--no-align", help="place characters in the derived boxes")] = True,
    cache: Annotated[Path | None, typer.Option(help="read and write the page detections here")] = None,
    grouping: Annotated[str, typer.Option(help="how detections become columns: ink, or pitch for a ruled print")] = "ink",
    body_lines: Annotated[int | None, typer.Option(help="fewest lines a page needs to be paired")] = None,
) -> None:
    """Give the transcribed lines boxes, then align them: the plan's step 2.

    The boxes are a proposal: each one is the union of the ink columns the detector found, it is
    written only where every column holds enough ink for the line it is paired with, and the line
    records that the atlas derived it. A run that refuses a page withdraws the box an earlier run
    wrote there, so a stricter run leaves nothing of a looser one behind.
    """
    from . import ainu
    from . import align as align_module

    if limit is not None and limit < 0:
        raise typer.BadParameter(f"--limit must not be negative, got {limit}")
    onnx_path = onnx or ainu.DEFAULT_ONNX
    detector_score = score if score is not None else ainu.SCORE
    pages = None
    if limit is not None:
        # `--limit 0` selects no page and derives nothing, rather than everything.
        pages = [page.id for page in tables.Dataset(directory).read("pages")][:limit]
        if not pages:
            typer.echo("no page selected")
            return
    if grouping not in ainu.GROUPINGS:
        raise typer.BadParameter(f"--grouping must be one of {', '.join(ainu.GROUPINGS)}, got {grouping}")
    counts = ainu.derive_dataset(directory, pages=pages, cache=cache, onnx_path=onnx_path,
                                 score=detector_score, grouping=grouping,
                                 body_lines=body_lines if body_lines is not None else ainu.BODY_LINES)
    for name, value in counts.items():
        typer.echo(f"{name:<14} {value:>10}")
    if not align:
        return
    run_path = Path("models/align/runs") / f"{run}.yaml"
    if not run_path.exists():
        raise typer.BadParameter(f"{run_path} does not exist")
    config = align_module.load_run(run_path, run)
    for name, value in sorted(align_module.run_directory(directory, config, pages=pages).items()):
        typer.echo(f"{name:<14} {value:>10}")


@ainu_app.command("boxes")
def ainu_boxes(
    directory: Annotated[Path, typer.Argument(help="atlas dataset directory holding the Ainu records' units")],
    ledgers: Annotated[Path, typer.Argument(help="ainu-records' crop repair ledgers: data/editorial/character-crop-repairs, or one ledger")],
    out: Annotated[Path, typer.Option(help="write the proposals here")] = Path("out/ainu-boxes.json"),
    apply: Annotated[bool, typer.Option(help="record the new boxes in the review store")] = False,
) -> None:
    """Recut each `ar:` crop that ainu-records repaired and nobody has reviewed since.

    Import the site's reviews first: a crop recut before its review arrives would refuse it.
    """
    from . import ainu_boxes as boxes

    result = boxes.run(directory, ledgers, apply=apply)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for name, value in sorted(result["counts"].items()):
        typer.echo(f"{name:<20} {value:>8}")
    typer.echo(f"-> {out}")


@ainu_app.command("geometry")
def ainu_geometry(
    directory: Annotated[Path, typer.Argument(help="atlas dataset directory holding the Ainu records' units")],
    records: Annotated[Path, typer.Argument(help="ainu-records checkout, or a copy of its data/characters")],
    apply: Annotated[bool, typer.Option(help="write the flags to the dataset's crop-geometry.json")] = False,
) -> None:
    """Give each `ar:` crop the geometry flags ainu-records measured on its current box."""
    from . import ainu_geometry

    for name, value in sorted(ainu_geometry.run(directory, records, apply=apply)["counts"].items()):
        typer.echo(f"{name:<20} {value:>8}")


@ainu_app.command("merge")
def ainu_merge(
    atlas: Annotated[Path, typer.Argument(help="atlas dataset directory holding the Ainu records' units")],
    records: Annotated[Path, typer.Argument(help="ainu-records checkout whose character pages to merge")],
    out: Annotated[Path | None, typer.Option(help="write the merged dataset here; without it only the plan is printed")] = None,
    min_iou: Annotated[float, typer.Option(help="overlap at which an occurrence and a unit are the same ink")] = 0.5,
) -> None:
    """Merge ainu-records' character occurrences into the atlas, occurrence by occurrence.

    A unit a person decided is kept as the review store has it; a machine unit ainu-records confirms
    from its transcription is kept and released for review; one it reads differently gives way to its
    occurrence; occurrences only ainu-records has are imported. The source dataset is never written to.
    """
    from . import ainu_characters

    log = ainu_characters.read_log(atlas)
    result = ainu_characters.plan(atlas, records, min_iou=min_iou, log=log)
    for name, value in result.counts().items():
        typer.echo(f"{name:<40} {value}")
    if out is None:
        return
    for name, value in ainu_characters.build(result, atlas, records, out, log=log).items():
        typer.echo(f"{name:<40} {value}")
    typer.echo(f"-> {out}")


@lines_app.command("match")
def lines_match(
    directory: Annotated[Path, typer.Argument(help="dataset directory whose unboxed lines to place")],
    pages: Annotated[str | None, typer.Option("--pages", help="comma-separated page ids")] = None,
    limit: Annotated[int | None, typer.Option(help="stop after this many pages")] = None,
    cache: Annotated[Path | None, typer.Option(help="read and write line detections here")] = None,
) -> None:
    """Place currently unboxed lines by NDLkotenOCR-Lite line detection and OCR matching."""
    from . import line_match

    if limit is not None and limit < 0:
        raise typer.BadParameter(f"--limit must not be negative, got {limit}")
    selected = pages.split(",") if pages else None
    if limit is not None:
        limited = [page.id for page in tables.Dataset(directory).read("pages")][:limit]
        selected = limited if selected is None else [page_id for page_id in selected if page_id in set(limited)]
    if selected is not None and not selected:
        typer.echo("no page selected")
        return
    counts = line_match.match_dataset(directory, pages=selected, cache=cache)
    for name, value in counts.items():
        typer.echo(f"{name:<14} {value:>10}")


@lines_app.command("evaluate")
def lines_evaluate(
    directory: Annotated[Path, typer.Argument(help="boxed line dataset to evaluate without mutating")],
    limit: Annotated[int | None, typer.Option(help="stop after this many pages")] = None,
) -> None:
    """Measure line matching against existing boxes without writing the dataset."""
    from . import line_match

    if limit is not None and limit < 0:
        raise typer.BadParameter(f"--limit must not be negative, got {limit}")
    result = line_match.evaluate_dataset(directory, limit=limit)
    for name in ("pages", "skipped", "eligible", "matched", "iou_ge_0.5"):
        typer.echo(f"{name:<18} {result[name]:>10}")
    typer.echo(f"{'matched_share':<18} {result['matched_share']:.2%}")
    typer.echo(f"{'in_own_line_share':<18} {result['in_own_line_share']:.2%}")
    typer.echo(f"{'iou_ge_0.5_share':<18} {result['iou_ge_0.5_share']:.2%}")
    typer.echo(f"{'median_iou':<18} {result['median_iou']:.4f}")


@repair_app.command("diagnose")
def repair_diagnose(
    directory: Annotated[Path, typer.Argument(help="dataset directory to diagnose")] = Path("work/ainu-records"),
    out: Annotated[Path | None, typer.Option(help="where to write the plan")] = None,
    derived: Annotated[Path | None, typer.Option(help="write the derived dataset here as well")] = None,
    run: Annotated[str, typer.Option(help="run configuration under models/align/runs/<name>.yaml")] = "pilot-v1",
    cache: Annotated[Path | None, typer.Option(help="the detections the units came from")] = None,
    image_cache: Annotated[Path | None, typer.Option(help="the image cache to cut crops from")] = None,
    scores: Annotated[Path | None, typer.Option(help="keep the classifier's crop scores here and reuse them")] = None,
    backend: Annotated[str, typer.Option(help="classifier backend: torch (a device) or onnx (the run's export)")] = "torch",
    checkpoint: Annotated[Path | None, typer.Option(help="the checkpoint the ONNX export was made from")] = None,
    device: Annotated[str, typer.Option(help="torch device, cuda or cpu")] = "cuda",
    batch: Annotated[int, typer.Option(help="crops one forward pass takes")] = 256,
    pages: Annotated[str | None, typer.Option(help="comma-separated page ids, or one document id")] = None,
    limit: Annotated[int | None, typer.Option(help="stop after this many lines")] = None,
    confirm_margin: Annotated[float, typer.Option(help="nats by which a crop confirms its own character")] = 1.0,
    contradiction_margin: Annotated[float, typer.Option(help="nats by which a crop may contradict it")] = -1.0,
    min_phase_margin: Annotated[float, typer.Option(help="nats by which a rigid phase must win")] = 2.0,
    place_missing: Annotated[bool, typer.Option("--place/--no-place", help="place characters that have no box now")] = False,
) -> None:
    """Score every boxed line against the corrected reading order and write the repair plan.

    The plan is a proposal and nothing else: this command reads the source tables, the detections the
    units were aligned against and the cached page images, and writes a JSON file naming every box it
    would move, why, and what it was computed from. `--derived DIR` writes the derived dataset in the
    same run; the source is never written to.
    """
    from . import align as align_module
    from . import repair

    run_path = Path("models/align/runs") / f"{run}.yaml"
    if not run_path.exists():
        raise typer.BadParameter(f"{run_path} does not exist")
    config = align_module.load_run(run_path, run)
    found = repair.detections_for(directory, cache)
    classifier = repair.classifier_for(config, backend=backend, checkpoint=checkpoint, device=device,
                                       batch=batch)
    evidence = classifier.describe() if hasattr(classifier, "describe") else {
        "backend": "onnx", "path": str(getattr(classifier, "onnx_path", "")),
        "classes": len(getattr(classifier, "classes", ())),
        "providers": classifier.providers() if hasattr(classifier, "providers") else [],
    }
    if backend == "torch":
        onnx = repair.classifier_for(config, backend="onnx")
        crops = repair.sample_crops(directory, found, image_cache=image_cache)
        evidence["parity"] = repair.parity(onnx, classifier, crops)
        typer.echo(f"parity: {evidence['parity']}")
    selected = pages.split(",") if pages else None
    plan = repair.plan_directory(directory, run=config, classifier=classifier, cache=cache,
                                 image_cache=image_cache, scores=scores, pages=selected, limit=limit,
                                 confirm_margin=confirm_margin,
                                 contradiction_margin=contradiction_margin,
                                 min_phase_margin=min_phase_margin, place_missing=place_missing)
    plan.classifier = evidence
    target = out or Path(directory) / repair.PLAN_NAME
    target.write_text(plan.model_dump_json(indent=2), encoding="utf-8")
    typer.echo(f"-> {target}")
    for name, value in plan.counts.items():
        typer.echo(f"{name:<22} {value}")
    if derived is not None:
        counts = repair.apply_plan(plan, derived, source=directory)
        for name, value in counts.items():
            typer.echo(f"derived {name:<14} {value}")


@repair_app.command("relabel")
def repair_relabel(
    directory: Annotated[Path, typer.Argument(help="dataset whose units were aligned in the old order")],
    out: Annotated[Path, typer.Argument(help="where to write the derived dataset")],
    detections: Annotated[Path, typer.Option(help="the detections the units were cut from, by page")],
    run: Annotated[str, typer.Option(help="run configuration under models/align/runs/<name>.yaml")] = "collection-v2",
    classifier: Annotated[Path | None, typer.Option(help="the run's classifier export, if not at its path")] = None,
    reviews: Annotated[Path | None, typer.Option(help="review events made elsewhere, such as the site's, as JSON or JSON lines")] = None,
    forms: Annotated[Path | None, typer.Option(help="JSON object of unit id to the form a person decided for its cluster")] = None,
    every: Annotated[bool, typer.Option("--every-line", help="realign every aligned line, not only stale ones")] = False,
) -> None:
    """Give every box of a line aligned in the old detection order the character the current aligner
    places on it, keeping each unit id on its box. A unit a person confirmed or corrected keeps its
    label; one a review only called wrong takes the realigned label. The source is never written to."""
    from . import align as align_module
    from . import box_relabel
    from .classify import Classifier

    config = align_module.load_run(Path("models/align/runs") / f"{run}.yaml", run)
    if classifier is not None:
        config = config.model_copy(update={"classifier": str(classifier)})
    align_module.check_classifier(config)
    events = box_relabel.read_reviews(reviews) if reviews else []
    decided = json.loads(forms.read_text(encoding="utf-8")) if forms else {}
    if not isinstance(decided, dict) or not all(isinstance(key, str) and isinstance(value, str)
                                                for key, value in decided.items()):
        raise typer.BadParameter("--forms takes a JSON object of unit id to a character or a U+ code point")
    result = box_relabel.relabel_directory(directory, out, run=config, classifier=Classifier(config.classifier),
                                           detections=detections, reviews=events, forms=decided, every=every)
    for name, value in result.items():
        typer.echo(f"{name:<14} {value:>10}")


@repair_app.command("apply")
def repair_apply(
    plan: Annotated[Path, typer.Argument(help="the plan to apply")],
    out: Annotated[Path, typer.Option(help="the derived dataset to write")],
    source: Annotated[Path | None, typer.Option(help="the dataset the plan was made from")] = None,
    statuses: Annotated[str, typer.Option(help="comma-separated record statuses to apply")] = "applied,confirmed",
) -> None:
    """Write a derived dataset with a reviewed plan's corrections applied."""
    from . import repair

    chosen = repair.read_plan(Path(plan))
    counts = repair.apply_plan(chosen, out, source=source, statuses=tuple(statuses.split(",")))
    for name, value in counts.items():
        typer.echo(f"{name:<18} {value}")


@repair_app.command("verify")
def repair_verify(
    directory: Annotated[Path, typer.Argument(help="the derived dataset to check")],
) -> None:
    """Check that a derived dataset keeps the invariants a repair must not break.

    Two active units of one line holding one box, a repaired unit still naming a crop file of the box
    it no longer has, and a human-reviewed unit whose recorded box disagrees with the corrected order
    are the three ways a repair can be wrong in a way its own plan would not show.
    """
    from . import repair

    result = repair.verify_dataset(directory)
    for name, value in result.items():
        if name in ("collisions", "stale-crops"):
            typer.echo(f"{name:<18} {len(value)}")
            for key, ids in list(value.items())[:5] if isinstance(value, dict) else []:
                typer.echo(f"    {key}: {ids}")
            for item in (value if isinstance(value, list) else [])[:5]:
                typer.echo(f"    {item}")
        else:
            typer.echo(f"{name:<18} {value}")


@repair_app.command("undo")
def repair_undo(
    directory: Annotated[Path, typer.Argument(help="the derived dataset to reverse")],
) -> None:
    """Reverse this pass's box corrections in a derived dataset, from its own log."""
    from . import repair

    for name, value in repair.undo_plan(directory).items():
        typer.echo(f"{name:<18} {value}")


@repair_app.command("replay")
def repair_replay(
    directory: Annotated[Path, typer.Argument(help="the derived dataset to apply again")],
) -> None:
    """Apply a derived dataset's undone corrections again, from the same log."""
    from . import repair

    for name, value in repair.replay_plan(directory).items():
        typer.echo(f"{name:<18} {value}")


@app.command()
def export(
    datasets: Annotated[list[Path], typer.Argument(help="dataset directories to merge into the release")],
    out: Annotated[Path, typer.Option(help="release directory to write")],
    licence: Annotated[str, typer.Option(help="licence the release claims")] = "CC-BY-SA-4.0",
    review: Annotated[str, typer.Option(help="comma-separated review states to admit")] = "reviewed,double-reviewed,adjudicated",
    include_machine: Annotated[bool, typer.Option("--include-machine", help="also admit machine units")] = False,
    crops: Annotated[bool, typer.Option("--crops", help="materialise crops where the image rights allow")] = False,
    normalisation: Annotated[str, typer.Option(help="named normalisation policy")] = "export-v1",
    version: Annotated[str | None, typer.Option(help="release version, e.g. 0.1")] = None,
    limit: Annotated[int | None, typer.Option(help="cap the units, for a scratch build")] = None,
) -> None:
    """Write a release directory: the tables, the crops, and the release documents."""
    from . import export as export_module

    counts = export_module.release(
        list(datasets),
        out,
        licence=licence,
        review=[state.strip() for state in review.split(",") if state.strip()],
        include_machine=include_machine,
        crops=crops,
        normalisation=normalisation,
        version=version,
        limit=limit,
        command="atlas export " + " ".join(str(path) for path in datasets) + f" --out {out}",
    )
    for name, value in sorted(counts.items()):
        typer.echo(f"{name:<14} {value:>10}")
    typer.echo(f"-> {out}")


@app.command()
def align(
    directory: Annotated[Path, typer.Argument(help="dataset directory holding the lines to align")],
    run: Annotated[str, typer.Option(help="run configuration under models/align/runs/<name>.yaml")] = "pilot-v1",
    document: Annotated[str | None, typer.Option(help="only this document id")] = None,
    page_ids: Annotated[str | None, typer.Option("--pages", help="comma-separated page ids")] = None,
    limit: Annotated[int | None, typer.Option(help="stop after this many lines")] = None,
    group: Annotated[str | None, typer.Option(help="a pilot group: calibration or heldout")] = None,
    per_item: Annotated[int | None, typer.Option(help="with a group, the first n pages of each item")] = None,
) -> None:
    """Align the transcription lines of a dataset to the character boxes a detector finds.

    A vertical line's detections are matched in the order the line is read — columns right to left,
    down each — which is what `atlas repair diagnose` repairs on units that were aligned before that
    was the order.
    """
    from . import align as align_module

    run_path = Path("models/align/runs") / f"{run}.yaml"
    if not run_path.exists():
        raise typer.BadParameter(f"{run_path} does not exist")
    config = align_module.load_run(run_path, run)
    chosen = page_ids.split(",") if page_ids else None
    if group:
        from . import pilot

        chosen = [row["page_id"] for row in pilot.pages_for(group, per_item=per_item)]
    counts = align_module.run_directory(
        directory,
        config,
        document=document,
        pages=chosen,
        limit=limit,
    )
    for name, value in counts.items():
        typer.echo(f"{name:<14} {value:>10}")


@app.command("rubies")
def rubies(
    directory: Annotated[Path, typer.Argument(help="dataset directory with lines and units")],
) -> None:
    """Write the dataset's rubies table: each 振り仮名 with the units of the base it stands over."""
    from . import rubies as rubies_module

    count = rubies_module.build_dataset(directory, command=f"atlas rubies {directory}")
    typer.echo(f"rubies {count:>10}")


@app.command("rare-chars")
def rare_chars(
    clone: Annotated[Path | None, typer.Option(help="みんなで翻刻データ clone; cache/honkoku-data when unset")] = None,
    lines: Annotated[Path | None, typer.Option(help="Honkoku-Lines lines.jsonl.gz; cache/honkoku-lines when unset")] = None,
    out: Annotated[Path, typer.Option(help="report TSV")] = Path("work/rare-chars/rare-chars.tsv"),
    max_documents: Annotated[int, typer.Option(help="rare means attested in at most this many entries")] = 1,
    examples: Annotated[int, typer.Option(help="example lines per character, each from a different entry")] = 5,
    project: Annotated[list[str] | None, typer.Option(help="only these projects")] = None,
    workers: Annotated[int, typer.Option(help="processes reading the entries")] = 4,
) -> None:
    """List the Han characters the transcriptions attest in few documents, with readings and line boxes."""
    from . import rare_chars as rare
    from .importers import honkoku_data

    clone = clone or honkoku_data.default_clone()
    lines = lines or honkoku_data.cache_root() / "honkoku-lines" / "lines.jsonl.gz"
    rows, counts = rare.report(clone, lines, max_documents=max_documents, examples=examples, projects=project, workers=workers)
    rare.write(rows, out)
    summary = {
        "entries": counts.entries,
        "pages": counts.pages,
        "lines": counts.lines,
        "han_characters": len(counts.documents),
        "han_occurrences": sum(counts.occurrences.values()),
        "rare_characters": len({row["char"] for row in rows}),
        "rows": len(rows),
        "rows_with_reading": sum(1 for row in rows if row["reading"]),
        "rows_with_line_box": sum(1 for row in rows if row["line_box"]),
    }
    typer.echo(json.dumps(summary, ensure_ascii=False))
    typer.echo(f"-> {out}")


@app.command("ruby-spellings")
def ruby_spellings(
    clone: Annotated[Path | None, typer.Option(help="みんなで翻刻データ clone; cache/honkoku-data when unset")] = None,
    word: Annotated[list[str] | None, typer.Option(help="a reading to collect; ruby_spellings.WORDS when unset")] = None,
    out: Annotated[Path, typer.Option(help="spellings TSV")] = Path("data/vocab/ruby-spellings.tsv"),
    project: Annotated[list[str] | None, typer.Option(help="only these projects")] = None,
    workers: Annotated[int, typer.Option(help="processes reading the entries")] = 4,
) -> None:
    """Count the spellings the transcriptions' 振り仮名 give each reading, by documents and occurrences."""
    from . import ruby_spellings as spellings
    from .importers import honkoku_data

    clone = clone or honkoku_data.default_clone()
    found = spellings.rows(spellings.count(clone, word or spellings.WORDS, projects=project, workers=workers))
    spellings.write(found, out, revision=honkoku_data.clone_revision(clone))
    typer.echo(json.dumps({"rows": len(found), "occurrences": sum(row["occurrences"] for row in found)}, ensure_ascii=False))
    typer.echo(f"-> {out}")


@text_app.command("build")
def text_build(
    dictionary: Annotated[Path, typer.Option(envvar="GLYPH_ATLAS_UNIDIC",
                                             help="a period UniDic for MeCab (unidic-kinsei-edo-v202512)")],
    clone: Annotated[Path | None, typer.Option(help="みんなで翻刻データ clone; cache/honkoku-data when unset")] = None,
    out: Annotated[Path, typer.Option(help="the text layer")] = Path("work/text/text.sqlite"),
    project: Annotated[list[str] | None, typer.Option(help="only these projects")] = None,
    workers: Annotated[int, typer.Option(help="processes parsing the entries")] = 4,
) -> None:
    """Parse every line of the clone into tokens, steered by its rubies, and write the rubies and
    tokens to text.sqlite (decisions 0009, 0010)."""
    from . import text_build as builder
    from .importers import honkoku_data

    out.parent.mkdir(parents=True, exist_ok=True)
    figures = builder.build(clone or honkoku_data.default_clone(), out, dictionary, projects=project, workers=workers)
    typer.echo(json.dumps(figures, ensure_ascii=False))
    typer.echo(f"-> {out}")


@quality_app.command("index")
def quality_index(
    store: Annotated[Path, typer.Option(help="review store whose crops are measured")] = Path("work/ainu-gallery"),
    out: Annotated[Path, typer.Option(help="the quality index")] = Path("work/crop-quality/index.sqlite"),
) -> None:
    """Measure every active crop of a review store that the index lacks, from the cached page images,
    and drop the rows of its retired crops."""
    from . import images
    from .image_quality import connect, forget, index_units
    from .review.store import Store

    source = Store(store)
    units = [unit for unit, _ in source.unit_snapshot()]
    db = connect(out)
    counts = index_units(db, (u for u in units if u.active), source.pages(), images.resolver())
    counts["forgotten"] = forget(db, (u.id for u in units if not u.active))
    typer.echo(json.dumps({"image_cache": str(images.images_root()), **counts}, ensure_ascii=False))


@similar_app.command("index")
def similar_index(
    export: Annotated[list[Path], typer.Option(help="catalogue export the site serves, repeated in publication order; a later one wins")],
    root: Annotated[Path, typer.Option(help="corpus root")] = Path("work"),
    out: Annotated[Path, typer.Option(help="directory the revisions and `current` are written to")] = Path("work/similar"),
    checkpoint: Annotated[Path, typer.Option(help="classifier checkpoint")] = Path("models/classifier/artifacts/best.pt"),
    workers: Annotated[int, typer.Option(help="processes cutting crops")] = 8,
    base: Annotated[str, typer.Option(help="site that serves display crops whose packs are gone")] = "https://glyphatlas.org",
) -> None:
    """Embed every corpus glyph and published local crop, reusing unchanged vectors."""
    from .similar import index

    typer.echo(json.dumps(index(root, list(export), out, checkpoint=checkpoint, workers=workers, base=base),
                          ensure_ascii=False))


@similar_app.command("neighbours")
def similar_neighbours(
    out: Annotated[Path, typer.Option(help="directory holding the revisions and `current`")] = Path("work/similar"),
    k: Annotated[int, typer.Option(help="neighbours kept per crop, in each list")] = 20,
    mirror: Annotated[Path, typer.Option(help="v3 migration mirror mapping source ids to public crops")] = Path("work/atlas-v3/out/mirror.sqlite"),
) -> None:
    """Write each crop's nearest crops, and its nearest filed under another character, as shards."""
    from .similar import neighbours

    typer.echo(json.dumps(neighbours((out / "current").resolve(), k=k, mirror=mirror)))


@similar_app.command("vectorize")
def similar_vectorize(
    out: Annotated[Path, typer.Option(help="directory holding the revisions and `current`")] = Path("work/similar"),
    state: Annotated[Path | None, typer.Option(help="what the Vectorize index holds; default work/similar/vectorize/<index>/state.parquet")] = None,
    mirror: Annotated[Path, typer.Option(help="v3 migration mirror mapping source ids to public crops")] = Path("work/atlas-v3/out/mirror.sqlite"),
    plan: Annotated[Path, typer.Option(help="directory the upsert files and the plan are written to")] = Path("work/similar/vectorize/plan"),
) -> None:
    """Write the Vectorize upserts and deletions that bring the image-search index to `current`."""
    from .similar import vectorize_index_name, vectorize_plan

    directory = (out / "current").resolve()
    if state is None:
        encoder = json.loads((directory / "manifest.json").read_text())["encoder"]
        state = out / "vectorize" / vectorize_index_name(encoder) / "state.parquet"
    typer.echo(json.dumps(vectorize_plan(directory, state, plan, mirror=mirror)))


@similar_app.command("sync")
def similar_sync(
    store: Annotated[Path, typer.Option(help="incremental v3 similarity store directory")] = Path("work/similar/v3"),
    atlas_out: Annotated[Path, typer.Option(help="atlas-v3 output directory holding atlas.sqlite, mirror.sqlite, pages/")] = Path("work/atlas-v3/out"),
    checkpoint: Annotated[Path, typer.Option(help="classifier checkpoint")] = Path("models/classifier/artifacts/best.pt"),
    legacy: Annotated[list[Path] | None, typer.Option(help="legacy work/similar/<rev> directories to bootstrap vectors from")] = None,
    work_root: Annotated[Path, typer.Option(help="root directory searched for local media packs")] = Path("work"),
    max_embed: Annotated[int, typer.Option(help="maximum pending crops to embed per tick")] = 50000,
    k: Annotated[int, typer.Option(help="neighbours kept per crop, in each list")] = 20,
    min_delta: Annotated[int, typer.Option(help="minimum dirty crops before publishing a delta")] = 500,
    force_publish: Annotated[bool, typer.Option(help="publish even when below debounce threshold")] = False,
    force_rebase: Annotated[bool, typer.Option(help="force a full base shard rebase from local arrays")] = False,
    dry_run: Annotated[bool, typer.Option(help="build shards without uploading to R2 or mutating published state")] = False,
    max_minutes: Annotated[float | None, typer.Option(help="stop within this many minutes; the next run goes on from there")] = None,
    prune: Annotated[bool, typer.Option("--prune", help="delete published versions past their 48 hours of grace; without it the log names them")] = False,
) -> None:
    """Run one resumable continuous-sync tick from atlas-v3 to R2 bin-v1 shards."""
    from .similar_sync import tick

    result = tick(
        store, atlas_out, checkpoint=checkpoint, legacy_dirs=list(legacy or ()),
        work_root=work_root, max_embed=max_embed, k=k, min_delta=min_delta,
        force_publish=force_publish, force_rebase=force_rebase, dry_run=dry_run,
        max_minutes=max_minutes, prune=prune,
    )
    typer.echo(json.dumps(result, ensure_ascii=False))


@forms_app.command("audit")
def forms_audit(
    root: Annotated[Path, typer.Option(help="corpus root")] = Path("work"),
    reviews: Annotated[Path | None, typer.Option(help="current character-review export")] = None,
    out: Annotated[Path | None, typer.Option(help="write the per-document report as JSON")] = None,
) -> None:
    """Explain which glyphs can enter form clustering; no image loading or inference."""
    from .form_quality import audit

    result = audit(root, reviews=reviews)
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    typer.echo(json.dumps(result["counts"], ensure_ascii=False))


@forms_app.command("cluster")
def forms_cluster(
    root: Annotated[Path, typer.Option(help="corpus root holding the clustered corpora")] = Path("work"),
    out: Annotated[Path, typer.Option(help="directory the revisions and `current` are written to")] = Path("work/forms"),
    checkpoint: Annotated[Path, typer.Option(help="classifier checkpoint")] = Path("models/classifier/artifacts/best.pt"),
    workers: Annotated[int, typer.Option(help="processes cutting crops from the page scans")] = 8,
    reviews: Annotated[Path | None, typer.Option(help="current character-review export")] = None,
) -> None:
    """Embed the glyphs of every multi-form family and cluster them by shape (needs CUDA)."""
    from . import form_clusters

    summary = form_clusters.run(root, out, checkpoint=checkpoint, workers=workers, reviews=reviews)
    for name, value in summary.items():
        if isinstance(value, dict):
            for corpus, count in value.items():
                typer.echo(f"{name + ' ' + corpus:<32} {count:>10}")
        else:
            typer.echo(f"{name:<32} {value:>10}")


@forms_app.command("clean")
def forms_clean(
    source: Annotated[Path, typer.Argument(help="existing clustering revision")],
    out: Annotated[Path, typer.Option(help="directory for the filtered revision")],
    root: Annotated[Path, typer.Option(help="corpus root")] = Path("work"),
    reviews: Annotated[Path | None, typer.Option(help="current character-review export")] = None,
) -> None:
    """Remove unsafe crops from existing shape proposals without running a model."""
    from .form_clusters import clean

    typer.echo(json.dumps(clean(root, source, out, reviews=reviews), ensure_ascii=False))


@forms_app.command("pack")
def forms_pack(
    code: Annotated[str, typer.Argument(help="family code point, such as U+5019")],
    root: Annotated[Path, typer.Option(help="corpus root")] = Path("work"),
    forms: Annotated[Path, typer.Option(help="form clustering revision")] = Path("work/forms/current"),
    out: Annotated[Path, typer.Option(help="directory the pack is written to")] = Path("work/allograph-packs"),
) -> None:
    """Write one family's crops as a pack for allograph-clustering (https://github.com/mkpoli/allograph-clustering)."""
    from . import allograph_pack

    stats = allograph_pack.write(root, forms, code, out)
    if stats["changed"]:
        typer.echo(f"changed since clustering: {', '.join(stats['changed'])}; crops cut again no longer match their embedding", err=True)
    typer.echo(json.dumps(stats, ensure_ascii=False))


for name, module in (
    ("tables", tables_app),
    ("images", images_app),
    ("rights", rights_app),
    ("import", import_app),
    ("pilot", pilot_app),
    ("eval", eval_app),
    ("review", review_app),
    ("audit", audit_app),
    ("ainu", ainu_app),
    ("lines", lines_app),
    ("repair", repair_app),
    ("forms", forms_app),
    ("quality", quality_app),
    ("similar", similar_app),
    ("text", text_app),
):
    app.add_typer(module, name=name)


if __name__ == "__main__":
    app()
