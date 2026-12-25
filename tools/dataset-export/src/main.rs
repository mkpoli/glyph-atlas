//! Exports a script's labelled crops as an open dataset release, from D1 and the site's file stores.
//!
//!     dataset-export <script> <version> <output folder>
//!
//! Writes `<output folder>/<script>/<version>/`, which `scripts/publish_open_dataset.py` publishes:
//!   - `data/train-00000-of-0000N.parquet`, read by Hugging Face Datasets, with the WebP images inside
//!   - `<script>-<version>.tar.gz`: `images/`, `metadata.jsonl`, `metadata.tsv` and the documents
//!   - `manifest.json`, `README.md`, `ATTRIBUTION.md`, `LICENSE-DATA`
//!
//! Images are read as ranges of their packs, and rows go to disk as their images arrive, so memory grows with the
//! number of crops and not with their images.

mod images;
mod records;
mod release;
mod store;

use anyhow::{Context, Result, bail};
use futures::stream::{self, StreamExt};
use images::Images;
use release::{Batch, Target, Writer};
use std::env::{self, var};
use std::path::PathBuf;
use std::sync::Arc;
use std::sync::atomic::Ordering::Relaxed;
use std::time::Instant;
use store::{Bucket, Database, Files};

const REQUESTS_AT_ONCE: usize = 512;
const PACKS_AT_ONCE: usize = 32;
/// The most records of one pack read together.
const BATCH: usize = 4_000;

fn needed(name: &str) -> Result<String> {
    var(name).ok().filter(|v| !v.is_empty()).with_context(|| format!("{name} is not set"))
}

fn buckets(account: &str) -> Result<Vec<Bucket>> {
    let mut buckets = vec![Bucket {
        host: format!("{account}.r2.cloudflarestorage.com"),
        region: "auto".into(),
        access_key: needed("RCLONE_CONFIG_R2_ACCESS_KEY_ID")?,
        secret_key: needed("RCLONE_CONFIG_R2_SECRET_ACCESS_KEY")?,
    }];
    if let (Ok(access_key), Ok(secret_key)) = (needed("RCLONE_CONFIG_B2_ACCESS_KEY_ID"), needed("RCLONE_CONFIG_B2_SECRET_ACCESS_KEY")) {
        buckets.push(Bucket { host: "s3.us-west-004.backblazeb2.com".into(), region: "us-west-004".into(), access_key, secret_key });
    }
    Ok(buckets)
}

fn plain(name: &str) -> bool {
    !name.is_empty() && name.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
}

#[tokio::main]
async fn main() -> Result<()> {
    let [script, version, out] = env::args().skip(1).collect::<Vec<_>>().try_into().ok().context("usage: dataset-export <script> <version> <output folder>")?;
    if !plain(&script) || !plain(&version) {
        bail!("invalid script or version: {script:?} {version:?}");
    }
    let begun = Instant::now();
    let account = needed("CLOUDFLARE_ACCOUNT_ID")?;
    let database = var("CLOUDFLARE_D1_DATABASE_ID").unwrap_or_else(|_| "0b475d45-dfe4-49a6-8c44-996289e82995".into());
    let origin = var("GLYPH_ATLAS_ORIGIN").unwrap_or_else(|_| "https://glyphatlas.org".into()).trim_end_matches('/').to_owned();
    let db = Database::new(&account, &database, needed("CLOUDFLARE_API_TOKEN")?)?;
    let files = Arc::new(Files::new(var("GLYPH_ATLAS_R2_BUCKET").unwrap_or_else(|_| "glyph-atlas".into()), buckets(&account)?, REQUESTS_AT_ONCE)?);

    let (records, stats) = records::collect(&db, &files, &script).await?;
    if records.is_empty() {
        bail!("no eligible crops for {script}");
    }
    eprintln!("{} records at {:.0?}", records.len(), begun.elapsed());
    let images = Arc::new(Images::locate(files.clone(), origin.clone(), &records).await?);

    let folder = PathBuf::from(out).join(&script).join(&version);
    if folder.exists() {
        std::fs::remove_dir_all(&folder)?;
    }
    let total = records.len();
    let writer = Writer::start(Target { script, version, origin, folder: folder.clone(), licence_file: "LICENSE-DATA".into(), shard_rows: 50_000, total })?;

    let mut batches: Vec<Vec<_>> = Vec::new();
    for record in records {
        let pack = |r: &records::Record| r.place.as_ref().map(|p| p.pack.clone());
        match batches.last_mut() {
            Some(batch) if batch.len() < BATCH && pack(&batch[0]) == pack(&record) => batch.push(record),
            _ => batches.push(vec![record]),
        }
    }
    let mut read = stream::iter(batches.into_iter().map(|records| {
        let images = images.clone();
        tokio::spawn(async move { images.read(&records).await.map(|images| Batch { records, images }) })
    }))
    .buffered(PACKS_AT_ONCE);
    let mut failed = None;
    while let Some(batch) = read.next().await {
        match batch.map_err(Into::into).and_then(|b| b) {
            Ok(batch) => {
                if !tokio::task::block_in_place(|| writer.write(batch)) {
                    break;
                }
            }
            Err(error) => {
                failed = Some(error);
                break;
            }
        }
    }
    if let Some(error) = failed {
        return Err(error);
    }
    eprintln!("images read at {:.0?}", begun.elapsed());
    let manifest = writer.finish(&stats, [&images.from_pack, &images.from_media, &images.from_http].map(|n| n.load(Relaxed)))?;
    println!(
        "Exported {} ({} crops, {} distinct chars, {} books) in {:.0?}; {} file requests, {:.2} GB read",
        folder.display(), total, manifest["counts"]["distinct_chars"], manifest["counts"]["books"],
        begun.elapsed(), files.requests.load(Relaxed), files.bytes.load(Relaxed) as f64 / 1e9
    );
    Ok(())
}
