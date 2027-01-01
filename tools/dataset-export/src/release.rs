//! The files of a release: the archive, the Parquet shards, the manifest and the documents.

use crate::records::{Record, Stats, Text};
use anyhow::{Context, Result, anyhow};
use arrow_array::builder::{BinaryBuilder, Int32Builder, StringBuilder};
use arrow_array::{ArrayRef, RecordBatch, StructArray};
use arrow_schema::{DataType, Field, Fields, Schema};
use flate2::Compression;
use flate2::write::GzEncoder;
use parquet::arrow::ArrowWriter;
use parquet::basic::{Compression as Codec, ZstdLevel};
use parquet::file::properties::WriterProperties;
use parquet::schema::types::ColumnPath;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::collections::{HashMap, HashSet};
use std::fs::File;
use std::io::{BufReader, BufWriter, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::sync::mpsc::{Receiver, SyncSender, sync_channel};
use std::thread::{self, JoinHandle};

const LICENCE: &[u8] = include_bytes!("../../../LICENSE-DATA");

/// Records in release order with their images.
pub struct Batch {
    pub records: Vec<Record>,
    pub images: Vec<Vec<u8>>,
}

pub struct Target {
    pub script: String,
    pub version: String,
    pub origin: String,
    pub folder: PathBuf,
    pub shard_rows: usize,
    pub total: usize,
}

struct About {
    title: &'static str,
    languages: &'static [&'static str],
    description: &'static str,
}

fn about(script: &str) -> Option<About> {
    Some(match script {
        "tangut" => About { title: "Tangut", languages: &["txg"], description: "Historical Tangut (Western Xia) character crop image-label pairs from Glyph Atlas." },
        "kanji" => About { title: "Sinographs", languages: &["ja", "zh", "lzh", "ko", "vi"], description: "Historical Sinograph crop image-label pairs from Glyph Atlas." },
        "kana" => About { title: "Kana", languages: &["ja"], description: "Historical Japanese kana and hentaigana crop image-label pairs from Glyph Atlas." },
        "hangul" => About { title: "Hangul", languages: &["ko"], description: "Historical Hangul character crop image-label pairs from Glyph Atlas." },
        "seal" => About { title: "Small Seal", languages: &["lzh"], description: "Historical Small Seal character crop image-label pairs from Glyph Atlas." },
        _ => return None,
    })
}

/// Whether there is a dataset card for `script`.
pub fn describes(script: &str) -> bool {
    about(script).is_some()
}

enum Cell<'a> {
    Text(Option<&'a str>),
    Number(Option<i32>),
}

const COLUMNS: [(&str, bool); 34] = [
    ("id", false), ("public_id", false), ("char", false), ("codepoint", false), ("script", false),
    ("book_id", false), ("book_title", false), ("page_id", false), ("page_number", true), ("line_id", false),
    ("box_x", true), ("box_y", true), ("box_w", true), ("box_h", true), ("image_w", true), ("image_h", true),
    ("production", false), ("year", true), ("state", false), ("licence", false), ("holder", false),
    ("holder_terms", false), ("attribution", false), ("rights_url", false), ("image_sha256", false), ("url", false),
    ("bbox_status", false), ("grapheme_status", false), ("form_status", false), ("style_status", false),
    ("bbox_version", false), ("grapheme_version", false), ("form_version", false), ("style_version", false),
];

fn codepoints(text: &str) -> String {
    text.chars().map(|c| format!("U+{:04X}", c as u32)).collect::<Vec<_>>().join(" ")
}

/// Calls `each` with the value of every column, in the order of `COLUMNS`.
fn cells(record: &Record, target: &Target, mut each: impl FnMut(usize, Cell<'_>)) {
    let (points, url) = (codepoints(&record.char), format!("{}/crop/{}", target.origin, record.public_id));
    let status = |n: usize| Cell::Text(Some(if record.verified[n] { "human_verified" } else { "machine_predicted" }));
    fn text(t: &str) -> Cell<'_> {
        Cell::Text(Some(t))
    }
    fn maybe(t: &Option<Text>) -> Cell<'_> {
        Cell::Text(t.as_deref())
    }
    let row: [Cell<'_>; 34] = [
        text(&record.id), text(&record.public_id), text(&record.char), text(&points), text(&target.script),
        text(&record.book_id), text(&record.book_title), text(&record.page_id), Cell::Number(record.page_number), Cell::Text(record.line_id.as_deref()),
        Cell::Number(record.bounds[0]), Cell::Number(record.bounds[1]), Cell::Number(record.bounds[2]), Cell::Number(record.bounds[3]),
        Cell::Number(record.image_size[0]), Cell::Number(record.image_size[1]),
        maybe(&record.production), Cell::Number(record.year), text(&record.state), text(&record.licence), maybe(&record.holder),
        maybe(&record.holder_terms), maybe(&record.attribution), maybe(&record.rights_url), Cell::Text(record.image_sha256.as_deref()), text(&url),
        status(0), status(1), status(2), status(3),
        text(&record.versions[0]), text(&record.versions[1]), text(&record.versions[2]), text(&record.versions[3]),
    ];
    for (index, cell) in row.into_iter().enumerate() {
        each(index, cell);
    }
}

fn image_name(record: &Record) -> String {
    format!("images/{}.webp", record.public_id)
}

/// A TSV field, quoted as Python's `csv` quotes it.
fn write_field(out: &mut Vec<u8>, field: &str) {
    if field.contains(['\t', '"', '\n', '\r']) {
        out.push(b'"');
        out.extend(field.replace('"', "\"\"").bytes());
        out.push(b'"');
    } else {
        out.extend(field.bytes());
    }
}

struct Book {
    id: Text,
    title: Text,
    crops: u64,
    chars: HashSet<Text>,
    licence: Text,
    holder: Option<Text>,
    holder_terms: Option<Text>,
    attribution: Option<Text>,
    rights_url: Option<Text>,
}

/// What the rows add up to, and the two metadata files, kept on disk until the images are in the archive.
struct Summary {
    books: Vec<Book>,
    states: HashMap<Text, u64>,
    chars: HashSet<Text>,
    content_sha256: String,
    jsonl: File,
    tsv: File,
}

fn write_metadata(batches: Receiver<Arc<Batch>>, target: Arc<Target>) -> Result<Summary> {
    let spill = |name: &str| -> Result<File> {
        let path = target.folder.join(name);
        let file = File::options().read(true).write(true).create_new(true).open(&path)?;
        // Unlinked at once: the open handle keeps it, and no failure leaves it in the release.
        std::fs::remove_file(path)?;
        Ok(file)
    };
    let (jsonl_file, tsv_file) = (spill(".metadata.jsonl")?, spill(".metadata.tsv")?);
    let mut jsonl = BufWriter::with_capacity(1 << 20, jsonl_file);
    let mut tsv = BufWriter::with_capacity(1 << 20, tsv_file);
    // Rows and images: an image can change while its row stays the same.
    let mut content = Sha256::new();
    let header: Vec<&str> = std::iter::once("file_name").chain(COLUMNS.iter().map(|c| c.0)).collect();
    let header = header.join("\t") + "\n";
    tsv.write_all(header.as_bytes())?;

    let mut books: HashMap<Text, Book> = HashMap::new();
    let (mut states, mut chars) = (HashMap::<Text, u64>::new(), HashSet::new());
    let (mut line, mut object) = (Vec::new(), Vec::new());
    for batch in batches {
        for (record, image) in batch.records.iter().zip(&batch.images) {
            line.clear();
            object.clear();
            let name = image_name(record);
            write_field(&mut line, &name);
            write!(object, "{{\"file_name\": \"{name}\"")?;
            cells(record, &target, |index, cell| {
                line.push(b'\t');
                write!(object, ", \"{}\": ", COLUMNS[index].0).expect("writing to memory");
                match cell {
                    Cell::Text(Some(text)) => {
                        write_field(&mut line, text);
                        serde_json::to_writer(&mut object, text).expect("a string is JSON");
                    }
                    Cell::Number(Some(number)) => {
                        write!(line, "{number}").expect("writing to memory");
                        write!(object, "{number}").expect("writing to memory");
                    }
                    _ => object.extend(b"null"),
                }
            });
            line.push(b'\n');
            object.extend(b"}\n");
            tsv.write_all(&line)?;
            content.update(&object);
            content.update(Sha256::digest(image));
            jsonl.write_all(&object)?;

            *states.entry(record.state.clone()).or_default() += 1;
            let book = books.entry(record.book_id.clone()).or_insert_with(|| Book {
                id: record.book_id.clone(),
                title: record.book_title.clone(),
                crops: 0,
                chars: HashSet::new(),
                licence: record.licence.clone(),
                holder: record.holder.clone(),
                holder_terms: record.holder_terms.clone(),
                attribution: record.attribution.clone(),
                rights_url: record.rights_url.clone(),
            });
            book.crops += 1;
            book.chars.insert(record.char.clone());
            chars.insert(record.char.clone());
        }
    }
    let mut books: Vec<Book> = books.into_values().collect();
    books.sort_by(|a, b| b.crops.cmp(&a.crops).then_with(|| a.id.cmp(&b.id)));
    let rewound = |writer: BufWriter<File>| -> Result<File> {
        let mut file = writer.into_inner().map_err(|e| anyhow!("{e}"))?;
        file.seek(SeekFrom::Start(0))?;
        Ok(file)
    };
    Ok(Summary { books, states, chars, content_sha256: hex::encode(content.finalize()), jsonl: rewound(jsonl)?, tsv: rewound(tsv)? })
}

type Archive = tar::Builder<GzEncoder<BufWriter<File>>>;

fn add(archive: &mut Archive, name: &str, size: u64, data: impl Read) -> Result<()> {
    let mut header = tar::Header::new_ustar();
    header.set_size(size);
    header.set_mode(0o644);
    header.set_mtime(0);
    archive.append_data(&mut header, name, data)?;
    Ok(())
}

fn write_images(batches: Receiver<Arc<Batch>>, path: PathBuf) -> Result<Archive> {
    let file = BufWriter::with_capacity(1 << 20, File::create(path)?);
    let mut archive = tar::Builder::new(GzEncoder::new(file, Compression::new(6)));
    for batch in batches {
        for (record, image) in batch.records.iter().zip(&batch.images) {
            add(&mut archive, &image_name(record), image.len() as u64, &image[..])?;
        }
    }
    Ok(archive)
}

fn schema() -> Arc<Schema> {
    let image = Fields::from(vec![Field::new("bytes", DataType::Binary, true), Field::new("path", DataType::Utf8, true)]);
    let mut fields = vec![Field::new("image", DataType::Struct(image), true)];
    let mut features = serde_json::Map::from_iter([("image".to_owned(), json!({"_type": "Image"}))]);
    for (name, number) in COLUMNS {
        fields.push(Field::new(name, if number { DataType::Int32 } else { DataType::Utf8 }, true));
        features.insert(name.into(), json!({"dtype": if number { "int32" } else { "string" }, "_type": "Value"}));
    }
    let metadata = HashMap::from([("huggingface".to_owned(), json!({"info": {"features": features}}).to_string())]);
    Arc::new(Schema::new_with_metadata(fields, metadata))
}

enum Column {
    Text(StringBuilder),
    Number(Int32Builder),
}

struct Shard {
    rows: usize,
    images: BinaryBuilder,
    paths: StringBuilder,
    columns: Vec<Column>,
}

impl Shard {
    fn new() -> Self {
        let column = |&(_, number): &(&str, bool)| if number { Column::Number(Int32Builder::new()) } else { Column::Text(StringBuilder::new()) };
        Self { rows: 0, images: BinaryBuilder::new(), paths: StringBuilder::new(), columns: COLUMNS.iter().map(column).collect() }
    }

    fn push(&mut self, record: &Record, image: &[u8], target: &Target) {
        self.rows += 1;
        self.images.append_value(image);
        self.paths.append_value(image_name(record));
        cells(record, target, |index, cell| match (&mut self.columns[index], cell) {
            (Column::Text(column), Cell::Text(text)) => column.append_option(text),
            (Column::Number(column), Cell::Number(number)) => column.append_option(number),
            _ => unreachable!("COLUMNS names the type of each cell"),
        });
    }

    fn write(mut self, schema: Arc<Schema>, path: &Path) -> Result<()> {
        let DataType::Struct(parts) = schema.field(0).data_type().clone() else { unreachable!("the image column is a struct") };
        let image = StructArray::new(parts, vec![Arc::new(self.images.finish()) as ArrayRef, Arc::new(self.paths.finish())], None);
        let mut arrays: Vec<ArrayRef> = vec![Arc::new(image)];
        for column in &mut self.columns {
            arrays.push(match column {
                Column::Text(column) => Arc::new(column.finish()),
                Column::Number(column) => Arc::new(column.finish()),
            });
        }
        // WebP is compressed already, and no two images are the same.
        let pixels = ColumnPath::new(vec!["image".into(), "bytes".into()]);
        let options = WriterProperties::builder()
            .set_compression(Codec::ZSTD(ZstdLevel::try_new(1)?))
            .set_column_dictionary_enabled(pixels.clone(), false)
            .set_column_compression(pixels, Codec::UNCOMPRESSED)
            .build();
        let mut writer = ArrowWriter::try_new(File::create(path)?, schema.clone(), Some(options))?;
        writer.write(&RecordBatch::try_new(schema, arrays)?)?;
        writer.close()?;
        Ok(())
    }
}

fn write_parquet(batches: Receiver<Arc<Batch>>, target: Arc<Target>) -> Result<Vec<String>> {
    const AT_ONCE: usize = 2;
    let (schema, count) = (schema(), target.total.div_ceil(target.shard_rows).max(1));
    let (mut names, mut running) = (Vec::new(), Vec::<JoinHandle<Result<()>>>::new());
    let mut finish = |shard: Shard, running: &mut Vec<JoinHandle<Result<()>>>| -> Result<()> {
        let name = format!("data/train-{:05}-of-{count:05}.parquet", names.len());
        let (schema, path) = (schema.clone(), target.folder.join(&name));
        names.push(name);
        if running.len() == AT_ONCE {
            joined(running.remove(0))?;
        }
        running.push(thread::spawn(move || shard.write(schema, &path)));
        Ok(())
    };
    let mut shard = Shard::new();
    for batch in batches {
        for (record, image) in batch.records.iter().zip(&batch.images) {
            shard.push(record, image, &target);
            if shard.rows == target.shard_rows {
                finish(std::mem::replace(&mut shard, Shard::new()), &mut running)?;
            }
        }
    }
    if shard.rows > 0 {
        finish(shard, &mut running)?;
    }
    running.into_iter().try_for_each(joined)?;
    Ok(names)
}

fn joined<T>(handle: JoinHandle<Result<T>>) -> Result<T> {
    handle.join().map_err(|_| anyhow!("a writer panicked"))?
}

/// The three writers, each on its own thread; a full queue holds the reader back.
pub struct Writer {
    target: Arc<Target>,
    queues: Vec<SyncSender<Arc<Batch>>>,
    metadata: JoinHandle<Result<Summary>>,
    images: JoinHandle<Result<Archive>>,
    parquet: JoinHandle<Result<Vec<String>>>,
}

fn thousands(n: u64) -> String {
    let digits = n.to_string();
    let mut out = String::new();
    for (i, c) in digits.chars().enumerate() {
        if i > 0 && (digits.len() - i).is_multiple_of(3) {
            out.push(',');
        }
        out.push(c);
    }
    out
}

fn size_category(n: usize) -> &'static str {
    match n {
        0..1_000 => "n<1K",
        1_000..10_000 => "1K<n<10K",
        10_000..100_000 => "10K<n<100K",
        100_000..1_000_000 => "100K<n<1M",
        _ => "1M<n<10M",
    }
}

fn sha256_of(path: &Path) -> Result<String> {
    let (mut hash, mut file, mut part) = (Sha256::new(), BufReader::new(File::open(path)?), vec![0; 1 << 20]);
    loop {
        match file.read(&mut part)? {
            0 => return Ok(hex::encode(hash.finalize())),
            n => hash.update(&part[..n]),
        }
    }
}

fn attribution(books: &[Book]) -> String {
    let mut out = String::from(
        "# Attribution and rights\n\n\
         Dataset compilation and annotations: Glyph Atlas (`https://glyphatlas.org`), CC BY-SA 4.0 (`LICENSE-DATA`).\n\n\
         Each crop record carries its source image licence, holder, holder terms, rights URL, and attribution.\n\n\
         | Book | ID | Crops | Image licence | Holder | Attribution | Rights URL |\n\
         | --- | --- | ---: | --- | --- | --- | --- |\n",
    );
    for b in books {
        let or_none = |t: &Option<Text>| t.as_deref().unwrap_or_default().to_owned();
        out += &format!(
            "| {} | `{}` | {} | `{}` | {} | {} | {} |\n",
            b.title, b.id, thousands(b.crops), b.licence, or_none(&b.holder), or_none(&b.attribution), or_none(&b.rights_url)
        );
    }
    out
}

impl Writer {
    pub fn start(target: Target) -> Result<Self> {
        std::fs::create_dir_all(target.folder.join("data"))?;
        let target = Arc::new(target);
        let mut queues = Vec::new();
        let mut queue = || {
            let (sender, receiver) = sync_channel(4);
            queues.push(sender);
            receiver
        };
        let (rows, images, shards) = (queue(), queue(), queue());
        let archive = target.folder.join(format!("{}-{}.tar.gz", target.script, target.version));
        let (for_rows, for_shards) = (target.clone(), target.clone());
        Ok(Self {
            queues,
            metadata: thread::spawn(move || write_metadata(rows, for_rows)),
            images: thread::spawn(move || write_images(images, archive)),
            parquet: thread::spawn(move || write_parquet(shards, for_shards)),
            target,
        })
    }

    /// False when a writer has stopped; `finish` says why.
    pub fn write(&self, batch: Batch) -> bool {
        let batch = Arc::new(batch);
        self.queues.iter().all(|queue| queue.send(batch.clone()).is_ok())
    }

    /// Closes the files and writes the documents and the manifest.
    pub fn finish(self, stats: &Stats, read: [u64; 3]) -> Result<Value> {
        drop(self.queues);
        let target = self.target;
        let summary = joined(self.metadata).context("writing the metadata")?;
        let mut archive = joined(self.images).context("writing the archive")?;
        let shards = joined(self.parquet).context("writing Parquet")?;

        let about = about(&target.script).with_context(|| format!("no description of {}", target.script))?;
        let repo = format!("mkpoli/glyph-atlas-{}", target.script);
        let state = |name: &str| summary.states.get(name).copied().unwrap_or(0);
        let books: Vec<Value> = summary
            .books
            .iter()
            .map(|b| {
                json!({
                    "id": &*b.id, "title": &*b.title, "crops": b.crops, "distinct_chars": b.chars.len(), "licence": &*b.licence,
                    "holder": b.holder.as_deref(), "holder_terms": b.holder_terms.as_deref(),
                    "attribution": b.attribution.as_deref(), "rights_url": b.rights_url.as_deref(),
                })
            })
            .collect();

        let archive_name = format!("{}-{}.tar.gz", target.script, target.version);
        let book_rows: Vec<String> = summary
            .books
            .iter()
            .map(|b| format!("| {} | `{}` | {} | {} | `{}` |", b.title, b.id, thousands(b.crops), thousands(b.chars.len() as u64), b.licence))
            .collect();
        let languages: Vec<String> = about.languages.iter().map(|code| format!("  - {code}")).collect();
        let readme = [
            ("{{languages}}", languages.join("\n")),
            ("{{size}}", size_category(target.total).into()),
            ("{{title}}", about.title.into()),
            ("{{description}}", about.description.into()),
            ("{{crops}}", thousands(target.total as u64)),
            ("{{checked}}", thousands(state("checked"))),
            ("{{pending}}", thousands(state("pending"))),
            ("{{chars}}", thousands(summary.chars.len() as u64)),
            ("{{books}}", thousands(books.len() as u64)),
            ("{{hf_repo}}", repo.clone()),
            ("{{archive_url}}", format!("{}/atlas/datasets/{}/{}/{archive_name}", target.origin, target.script, target.version)),
            ("{{archive}}", archive_name.clone()),
            ("{{origin}}", target.origin.clone()),
            ("{{script}}", target.script.clone()),
            ("{{version}}", target.version.clone()),
            ("{{book_rows}}", book_rows.join("\n")),
        ]
        .iter()
        .fold(include_str!("README.template.md").to_owned(), |text, (name, value)| text.replace(name, value));
        let attribution = attribution(&summary.books);

        for (name, mut file) in [("metadata.jsonl", summary.jsonl), ("metadata.tsv", summary.tsv)] {
            let size = file.metadata()?.len();
            add(&mut archive, name, size, &mut file)?;
        }
        for (name, data) in [("README.md", readme.as_bytes()), ("ATTRIBUTION.md", attribution.as_bytes()), ("LICENSE-DATA", LICENCE)] {
            add(&mut archive, name, data.len() as u64, data)?;
            std::fs::write(target.folder.join(name), data)?;
        }
        archive.into_inner()?.finish()?.into_inner().map_err(|e| anyhow!("{e}"))?;

        let mut named = vec![(archive_name, "archive")];
        named.extend(shards.into_iter().map(|name| (name, "parquet")));
        named.extend([("README.md", "readme"), ("ATTRIBUTION.md", "attribution"), ("LICENSE-DATA", "license")].map(|(n, k)| (n.to_owned(), k)));
        let folder = &target.folder;
        let hashed: Vec<_> = thread::scope(|scope| {
            let running: Vec<_> = named.iter().map(|(name, _)| scope.spawn(move || sha256_of(&folder.join(name)))).collect();
            running.into_iter().map(|h| h.join().expect("hashing does not panic")).collect::<Result<_>>()
        })?;
        let files = named
            .iter()
            .zip(hashed)
            .map(|((name, kind), sha256)| Ok(json!({"name": name, "kind": kind, "bytes": target.folder.join(name).metadata()?.len(), "sha256": sha256})))
            .collect::<Result<Vec<Value>>>()?;

        let manifest = json!({
            "schema_version": 2,
            "script": target.script,
            "title": about.title,
            "version": target.version,
            "generated_at": chrono::Utc::now().format("%Y-%m-%dT%H:%M:%SZ").to_string(),
            "content_sha256": summary.content_sha256,
            "counts": {
                "crops": target.total, "distinct_chars": summary.chars.len(), "books": books.len(),
                "checked": state("checked"), "pending": state("pending"), "seen": state("seen"),
            },
            "filters": {"labeled_only": true, "exclude_flagged": true, "exclude_withheld": true},
            "huggingface_repo": repo,
            "kaggle_dataset": repo,
            "books": books,
            "files": files,
            "stats": {
                "scanned": stats.scanned, "skipped_unlabeled": stats.unlabeled, "skipped_flagged": stats.flagged,
                "skipped_withheld": stats.withheld, "skipped_licence": stats.licence, "skipped_missing_bundle": stats.missing_bundle,
                "overlay_applied": 0, "images_from_pack": read[0], "images_from_http": read[2], "images_from_media": read[1],
            },
        });
        std::fs::write(target.folder.join("manifest.json"), serde_json::to_string_pretty(&manifest)? + "\n")?;
        Ok(manifest)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn record(id: &str, char: &str) -> Record {
        let text = |t: &str| -> Text { t.into() };
        Record {
            id: id.into(), public_id: id.into(), char: text(char), book_id: text("book"), book_title: text("音同"), page_id: text("page"),
            page_number: Some(3), line_id: None, bounds: [Some(1), Some(2), Some(30), None], image_size: [Some(30), Some(40)], production: None,
            year: Some(1132), state: text("checked"), licence: text("pd"), holder: None, holder_terms: None, attribution: None, rights_url: None,
            image_sha256: None, verified: [true, false, false, false], versions: ["a", "b", "c", "d"].map(text), recut: false, place: None, image: None,
        }
    }

    /// A release of two crops in two shards, with `second` as the image of the second and `line` as its line.
    fn release(name: &str, second: &[u8], line: Option<&str>) -> (PathBuf, Value) {
        let folder = std::env::temp_dir().join(format!("dataset-export-{}-{name}", std::process::id()));
        let _ = std::fs::remove_dir_all(&folder);
        let target = Target { script: "tangut".into(), version: "2026-12-25".into(), origin: "https://example.test".into(), folder: folder.clone(), shard_rows: 1, total: 2 };
        let writer = Writer::start(target).unwrap();
        let last = Record { line_id: line.map(Into::into), ..record("2", "𗃛") };
        assert!(writer.write(Batch { records: vec![record("1", "𗠜"), last], images: vec![b"first".to_vec(), second.to_vec()] }));
        let manifest = writer.finish(&Stats::default(), [2, 0, 0]).unwrap();
        (folder, manifest)
    }

    #[test]
    fn a_release_holds_every_image_twice_and_its_rows() {
        let (folder, manifest) = release("whole", b"second", None);
        assert_eq!(manifest["counts"]["crops"], 2);
        let mut archive = tar::Archive::new(flate2::read::GzDecoder::new(File::open(folder.join("tangut-2026-12-25.tar.gz")).unwrap()));
        let mut held = HashMap::new();
        for entry in archive.entries().unwrap() {
            let mut entry = entry.unwrap();
            let (name, mut data) = (entry.path().unwrap().display().to_string(), Vec::new());
            entry.read_to_end(&mut data).unwrap();
            held.insert(name, data);
        }
        assert_eq!((&held["images/1.webp"][..], &held["images/2.webp"][..]), (&b"first"[..], &b"second"[..]));
        assert_eq!(held["metadata.jsonl"].iter().filter(|b| **b == b'\n').count(), 2);
        assert_eq!(held.len(), 7);

        for (shard, pixels) in [(0, &b"first"[..]), (1, &b"second"[..])] {
            let shard = File::open(folder.join(format!("data/train-0000{shard}-of-00002.parquet"))).unwrap();
            let reader = parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder::try_new(shard).unwrap();
            let columns = reader.metadata().row_group(0).columns().to_vec();
            assert_eq!((columns[0].compression(), columns[0].dictionary_page_offset()), (Codec::UNCOMPRESSED, None));
            assert!(columns[1..].iter().all(|c| matches!(c.compression(), Codec::ZSTD(_))));
            let rows = reader.build().unwrap().next().unwrap().unwrap();
            let image = rows.column(0).as_any().downcast_ref::<StructArray>().unwrap();
            assert_eq!(image.column(0).as_any().downcast_ref::<arrow_array::BinaryArray>().unwrap().value(0), pixels);
        }
        std::fs::remove_dir_all(folder).unwrap();
    }

    #[test]
    fn a_new_image_or_a_new_value_is_new_content() {
        let hash = |name: &str, image: &[u8], line: Option<&str>| {
            let (folder, manifest) = release(name, image, line);
            std::fs::remove_dir_all(folder).unwrap();
            manifest["content_sha256"].as_str().unwrap().to_owned()
        };
        let first = hash("first", b"second", None);
        assert_eq!(first, hash("same", b"second", None));
        assert_ne!(first, hash("image", b"redrawn", None));
        assert_ne!(first, hash("empty", b"second", Some("")));
    }

    #[test]
    fn fields_are_quoted_as_python_quotes_them() {
        let mut out = Vec::new();
        for field in ["音同", "a\tb", "say \"a\"", "a\nb", " a"] {
            write_field(&mut out, field);
            out.push(b'|');
        }
        assert_eq!(String::from_utf8(out).unwrap(), "音同|\"a\tb\"|\"say \"\"a\"\"\"|\"a\nb\"| a|");
    }

    #[test]
    fn numbers_and_code_points_read_as_in_the_dataset_card() {
        assert_eq!([0, 999, 1_000, 1_598_171].map(thousands), ["0", "999", "1,000", "1,598,171"]);
        assert_eq!(codepoints("𗠜か゚"), "U+1781C U+304B U+309A");
    }
}
