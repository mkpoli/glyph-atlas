//! Which crops a release holds, and what it says about each.

use crate::store::{Database, Files};
use anyhow::{Context, Result, bail};
use flate2::read::GzDecoder;
use futures::stream::{self, StreamExt, TryStreamExt};
use serde::Deserialize;
use serde_json::{Value, json};
use std::collections::{BTreeMap, HashMap, HashSet};
use std::io::Read;
use std::sync::Arc;

const PAGE_SHIFT: u32 = 24;
const SLOT_MASK: i64 = (1 << PAGE_SHIFT) - 1;
const ROWS: usize = 5_000;
/// D1 answers at most 1,200 requests in five minutes, so few run at once.
const QUERIES_AT_ONCE: usize = 6;
/// Page files read at once. They are taken in order, and one slow file must not hold up the others.
const PAGES_AT_ONCE: usize = 512;
const EXCLUDED_LICENCES: [&str; 3] = ["restricted", "unknown", "all-rights-reserved"];

pub type Text = Arc<str>;

/// One copy of each repeated text: a large script names its books and holders over a million times.
#[derive(Default)]
struct Interner(HashSet<Text>);

impl Interner {
    fn get(&mut self, text: &str) -> Text {
        if let Some(held) = self.0.get(text) {
            return held.clone();
        }
        let new: Text = text.into();
        self.0.insert(new.clone());
        new
    }
}

pub struct Place {
    /// The object that holds the image: `packs/<sha256>.bin`, or `pack-0001.bin` for the first ones.
    pub pack: Text,
    pub start: u64,
    pub size: u64,
}

pub struct Record {
    pub id: Box<str>,
    pub public_id: Box<str>,
    pub char: Text,
    pub book_id: Text,
    pub book_title: Text,
    pub page_id: Text,
    pub page_number: Option<i32>,
    pub line_id: Option<Box<str>>,
    pub bounds: [Option<i32>; 4],
    pub image_size: [Option<i32>; 2],
    pub production: Option<Text>,
    pub year: Option<i32>,
    pub state: Text,
    pub licence: Text,
    pub holder: Option<Text>,
    pub holder_terms: Option<Text>,
    pub attribution: Option<Text>,
    pub rights_url: Option<Text>,
    pub image_sha256: Option<Box<str>>,
    /// Bounding box, grapheme, form, style: whether a person verified it, and which model version read it.
    pub verified: [bool; 4],
    pub versions: [Text; 4],
    pub recut: bool,
    pub place: Option<Place>,
    pub image: Option<Box<str>>,
}

impl Record {
    /// True when the image is read by its address: a recut crop, or one without a place in a pack.
    pub fn outside_packs(&self) -> bool {
        self.recut || self.place.is_none()
    }
}

#[derive(Default)]
pub struct Stats {
    pub scanned: u64,
    pub unlabeled: u64,
    pub flagged: u64,
    pub withheld: u64,
    pub licence: u64,
    pub missing_bundle: u64,
}

#[derive(Deserialize)]
struct CropRow {
    id: i64,
    book: i64,
    char_text: Option<String>,
    production: Option<i64>,
    state: i64,
    quiz: i64,
    year: Option<i32>,
    cut: i64,
    bbox_run: Option<i64>,
    grapheme_run: Option<i64>,
    form_run: Option<i64>,
    style_run: Option<i64>,
}

struct Crop {
    id: i64,
    book: i64,
    char: Text,
    production: Option<Text>,
    state: Text,
    year: Option<i32>,
    recut: bool,
    versions: [Text; 4],
}

#[derive(Deserialize, Default)]
struct PageMeta {
    document: Option<String>,
    licence: Option<String>,
    holder: Option<String>,
    holder_terms: Option<String>,
    attribution: Option<String>,
    rights_url: Option<String>,
    page_number: Option<i32>,
}

#[derive(Deserialize, Default)]
struct Bounds {
    x: Option<f64>,
    y: Option<f64>,
    w: Option<f64>,
    h: Option<f64>,
}

#[derive(Deserialize)]
struct Entry {
    slot: Option<i64>,
    id: Option<String>,
    licence: Option<String>,
    source: Option<Value>,
    #[serde(rename = "box")]
    bounds: Option<Bounds>,
    image_size: Option<Vec<Option<f64>>>,
    image_place: Option<(String, u64, u64)>,
    image: Option<String>,
    page_number: Option<i32>,
    line_id: Option<String>,
    production_label: Option<String>,
    holder: Option<String>,
    holder_terms: Option<String>,
    attribution: Option<String>,
    rights_url: Option<String>,
    image_sha256: Option<String>,
}

#[derive(Deserialize)]
struct Bundle {
    page: Option<PageMeta>,
    #[serde(default)]
    crops: Vec<Entry>,
}

pub fn public_id(mut id: i64) -> Box<str> {
    const DIGITS: &[u8] = b"0123456789abcdefghjkmnpqrstvwxyz";
    let mut out = Vec::with_capacity(11);
    loop {
        out.push(DIGITS[(id % 32) as usize]);
        id /= 32;
        if id == 0 {
            break;
        }
    }
    out.reverse();
    String::from_utf8(out).expect("ASCII digits").into()
}

pub fn gunzip(data: Vec<u8>) -> Result<Vec<u8>> {
    if !data.starts_with(b"\x1f\x8b") {
        return Ok(data);
    }
    let mut out = Vec::with_capacity(data.len() * 8);
    GzDecoder::new(&data[..]).read_to_end(&mut out)?;
    Ok(out)
}

/// A text, unless it is absent or empty.
fn given(text: Option<String>) -> Option<String> {
    text.filter(|t| !t.is_empty())
}

/// The crops of a script; kind 2 is a candidate, which the site lists nowhere.
async fn crops_between(db: &Database, category: i64, mut after: i64, last: i64) -> Result<Vec<CropRow>> {
    let mut rows = Vec::new();
    loop {
        let batch: Vec<CropRow> = db
            .rows(
                "SELECT c.id, c.book, g.text AS char_text, c.production, c.state, c.quiz, c.year, c.cut, \
                 c.bbox_run, c.grapheme_run, c.form_run, c.style_run \
                 FROM crops c LEFT JOIN graphemes g ON g.id = c.char \
                 WHERE c.category = ? AND c.kind < 2 AND c.id > ? AND c.id <= ? ORDER BY c.id LIMIT ?",
                json!([category, after, last, ROWS]),
            )
            .await?;
        let full = batch.len() == ROWS;
        if let Some(row) = batch.last() {
            after = row.id;
        }
        rows.extend(batch);
        if !full {
            return Ok(rows);
        }
    }
}

/// Rows of `sql` for many ids, asked a few thousand at a time as one JSON parameter.
async fn by_ids<T: serde::de::DeserializeOwned>(db: &Database, sql: &str, ids: &[i64]) -> Result<Vec<T>> {
    let parts: Vec<Vec<T>> = stream::iter(ids.chunks(2_000).map(|chunk| db.rows(sql, json!([json!(chunk).to_string()]))))
        .buffered(QUERIES_AT_ONCE)
        .try_collect()
        .await?;
    Ok(parts.into_iter().flatten().collect())
}

#[derive(Deserialize)]
struct Lock {
    crop: i64,
    field: usize,
}

async fn locks_between(db: &Database, after: i64, last: i64) -> Result<Vec<Lock>> {
    let mut locks = Vec::new();
    let mut after = (after, 3);
    loop {
        let batch: Vec<Lock> = db
            .rows(
                "SELECT crop, field FROM crop_field_locks WHERE (crop, field) > (?, ?) AND crop <= ? ORDER BY crop, field LIMIT ?",
                json!([after.0, after.1, last, ROWS]),
            )
            .await?;
        let full = batch.len() == ROWS;
        if let Some(lock) = batch.last() {
            after = (lock.crop, lock.field);
        }
        locks.extend(batch);
        if !full {
            return Ok(locks);
        }
    }
}

/// Which fields of the `wanted` crops a person verified.
async fn field_locks(db: &Database, wanted: &HashSet<i64>, spans: &[(i64, i64)]) -> Result<HashMap<i64, [bool; 4]>> {
    let mut found = stream::iter(spans.iter().map(|&(after, last)| locks_between(db, after, last))).buffer_unordered(QUERIES_AT_ONCE);
    let mut locks: HashMap<i64, [bool; 4]> = HashMap::new();
    while let Some(batch) = found.next().await {
        for lock in batch? {
            if lock.field < 4 && wanted.contains(&lock.crop) {
                locks.entry(lock.crop).or_default()[lock.field] = true;
            }
        }
    }
    Ok(locks)
}

/// Every eligible crop of `script`, in the order of the release: by pack, book, page and id.
pub async fn collect(db: &Database, files: &Arc<Files>, script: &str) -> Result<(Vec<Record>, Stats)> {
    #[derive(Deserialize)]
    struct Code {
        field: String,
        code: i64,
        key: String,
    }
    #[derive(Deserialize)]
    struct Run {
        id: i64,
        version: String,
    }
    #[derive(Deserialize)]
    struct Book {
        id: i64,
        key: String,
        title: Option<String>,
    }
    #[derive(Deserialize)]
    struct Page {
        id: i64,
        key: String,
        rev: i64,
    }
    #[derive(Deserialize)]
    struct Last {
        last: i64,
    }

    let codes: Vec<Code> = db.rows("SELECT field, code, key FROM codes WHERE field IN ('category', 'state', 'production')", json!([])).await?;
    let named = |field: &str| -> HashMap<i64, Text> { codes.iter().filter(|c| c.field == field).map(|c| (c.code, c.key.as_str().into())).collect() };
    let Some(category) = codes.iter().find(|c| c.field == "category" && c.key == script).map(|c| c.code) else {
        bail!("unknown script category {script:?}");
    };
    let (states, productions) = (named("state"), named("production"));
    let runs: Vec<Run> =
        db.rows("SELECT r.id, m.version FROM pipeline_runs r JOIN model_versions m ON m.id = r.model_version", json!([])).await?;
    let runs: HashMap<i64, Text> = runs.into_iter().map(|r| (r.id, r.version.into())).collect();

    // The ids are cut into spans that are paged side by side.
    let last = db.rows::<Last>("SELECT MAX(id) AS last FROM crops", json!([])).await?.first().context("no crops")?.last;
    let pages_per_span = (last >> PAGE_SHIFT) / 24 + 1;
    let spans: Vec<(i64, i64)> = (0..24).map(|i| (((i * pages_per_span) << PAGE_SHIFT) - 1, (((i + 1) * pages_per_span) << PAGE_SHIFT) - 1)).collect();
    let mut found = stream::iter(spans.iter().map(|&(after, last)| crops_between(db, category, after, last))).buffered(QUERIES_AT_ONCE);

    let mut stats = Stats::default();
    let mut text = Interner::default();
    let legacy = text.get("legacy");
    let mut pages: BTreeMap<i64, Vec<Crop>> = BTreeMap::new();
    let mut wanted = HashSet::new();
    while let Some(rows) = found.next().await {
        for row in rows? {
            stats.scanned += 1;
            let state = states.get(&row.state).cloned().unwrap_or_else(|| text.get(&row.state.to_string()));
            if row.quiz == 0 {
                stats.withheld += 1;
                continue;
            }
            if matches!(&*state, "flagged" | "hard") {
                stats.flagged += 1;
                continue;
            }
            let Some(char) = row.char_text.as_deref().filter(|c| !c.trim().is_empty()) else {
                stats.unlabeled += 1;
                continue;
            };
            let version = |run: Option<i64>| run.and_then(|r| runs.get(&r)).unwrap_or(&legacy).clone();
            wanted.insert(row.id);
            pages.entry(row.id >> PAGE_SHIFT).or_default().push(Crop {
                id: row.id,
                book: row.book,
                char: text.get(char),
                production: row.production.and_then(|p| productions.get(&p).cloned()),
                state,
                year: row.year,
                recut: row.cut > 0,
                versions: [version(row.bbox_run), version(row.grapheme_run), version(row.form_run), version(row.style_run)],
            });
        }
    }
    drop(found);
    eprintln!("{} crop rows, {} kept, on {} pages", stats.scanned, wanted.len(), pages.len());

    let page_ids: Vec<i64> = pages.keys().copied().collect();
    let book_ids: Vec<i64> = pages.values().flatten().map(|c| c.book).collect::<HashSet<_>>().into_iter().collect();
    let begun = std::time::Instant::now();
    let (locks, books, page_rows) = tokio::try_join!(
        field_locks(db, &wanted, &spans),
        by_ids::<Book>(db, "SELECT id, key, title FROM books WHERE id IN (SELECT value FROM json_each(?))", &book_ids),
        by_ids::<Page>(db, "SELECT id, key, rev FROM pages WHERE id IN (SELECT value FROM json_each(?))", &page_ids),
    )?;
    drop(wanted);
    eprintln!("locks, books and pages read in {:.0?}", begun.elapsed());
    let books: HashMap<i64, Book> = books.into_iter().map(|b| (b.id, b)).collect();
    let page_rows: HashMap<i64, Page> = page_rows.into_iter().map(|p| (p.id, p)).collect();

    // A bundle lists every crop of its page; only this script's are kept once it is parsed.
    let mut bundles = stream::iter(pages.into_iter().map(|(id, crops)| {
        let files = files.clone();
        let key = page_rows.get(&id).map(|p| format!("v3/pages/{id}-{}.json.gz", p.rev));
        tokio::spawn(async move {
            let data = match key {
                Some(key) => files.get(&key, None).await?,
                None => None,
            };
            let slots: HashSet<i64> = crops.iter().map(|c| c.id & SLOT_MASK).collect();
            let bundle = data
                .map(|data| -> Result<Bundle> {
                    let mut bundle: Bundle = serde_json::from_slice(&gunzip(data)?).with_context(|| format!("page {id}"))?;
                    bundle.crops.retain(|e| e.slot.is_some_and(|s| slots.contains(&s)));
                    Ok(bundle)
                })
                .transpose()?;
            Ok::<_, anyhow::Error>((id, crops, bundle))
        })
    }))
    .buffered(PAGES_AT_ONCE);

    let mut records = Vec::new();
    while let Some(joined) = bundles.next().await {
        let (page_id, crops, bundle) = joined??;
        let (Some(page), Some(bundle)) = (page_rows.get(&page_id), bundle) else {
            stats.missing_bundle += crops.len() as u64;
            continue;
        };
        let meta = bundle.page.unwrap_or_default();
        let mut entries: HashMap<i64, Entry> = bundle.crops.into_iter().filter_map(|e| Some((e.slot?, e))).collect();
        for crop in crops {
            let Some(entry) = entries.remove(&(crop.id & SLOT_MASK)) else {
                stats.missing_bundle += 1;
                continue;
            };
            let licence = given(entry.licence).or_else(|| given(meta.licence.clone())).unwrap_or_else(|| "unknown".into());
            if EXCLUDED_LICENCES.contains(&licence.to_lowercase().as_str()) {
                stats.licence += 1;
                continue;
            }
            let source = match entry.source {
                None | Some(Value::Null) => String::new(),
                Some(Value::String(source)) => source,
                Some(other) => other.to_string(),
            };
            let (book_id, title) = match books.get(&crop.book) {
                Some(book) => (book.key.clone(), given(book.title.clone())),
                None => (meta.document.clone().unwrap_or_default(), None),
            };
            let mut shared = |own: Option<String>, page: &Option<String>| match given(own) {
                Some(own) => Some(text.get(&own)),
                None => page.as_deref().map(|p| text.get(p)),
            };
            let (holder, holder_terms) = (shared(entry.holder, &meta.holder), shared(entry.holder_terms, &meta.holder_terms));
            let (attribution, rights_url) = (shared(entry.attribution, &meta.attribution), shared(entry.rights_url, &meta.rights_url));
            let bounds = entry.bounds.unwrap_or_default();
            let size = entry.image_size.filter(|s| s.len() >= 2).unwrap_or_else(|| vec![None, None]);
            let whole = |n: Option<f64>| n.map(|n| n as i32);
            let public_id = public_id(crop.id);
            records.push(Record {
                id: given(entry.id).map_or_else(|| public_id.clone(), Into::into),
                public_id,
                char: crop.char,
                book_id: text.get(&book_id),
                book_title: text.get(&title.unwrap_or(source)),
                page_id: text.get(&page.key),
                page_number: entry.page_number.or(meta.page_number),
                line_id: entry.line_id.map(Into::into),
                bounds: [bounds.x, bounds.y, bounds.w, bounds.h].map(whole),
                image_size: [whole(size[0]), whole(size[1])],
                production: crop.production.or_else(|| entry.production_label.map(|p| text.get(&p))),
                year: crop.year,
                state: crop.state,
                licence: text.get(&licence),
                holder,
                holder_terms,
                attribution,
                rights_url,
                image_sha256: entry.image_sha256.map(Into::into),
                verified: locks.get(&crop.id).copied().unwrap_or_default(),
                versions: crop.versions,
                recut: crop.recut,
                place: entry.image_place.map(|(pack, start, size)| Place { pack: text.get(&pack), start, size }),
                image: given(entry.image).map(Into::into),
            });
        }
    }
    fn order(r: &Record) -> (&str, &str, &str, &str) {
        (r.place.as_ref().map_or("", |p| p.pack.rsplit('/').next().unwrap_or_default()), &r.book_id, &r.page_id, &r.id)
    }
    records.sort_by(|a, b| order(a).cmp(&order(b)));
    Ok((records, stats))
}

#[cfg(test)]
mod tests {
    use super::public_id;

    #[test]
    fn public_ids_are_crockford_base32() {
        assert_eq!(&*public_id(0), "0");
        assert_eq!(&*public_id(7 << 24), "3g0000");
        assert_eq!(&*public_id((1 << 24) + 31), "g000z");
    }
}
