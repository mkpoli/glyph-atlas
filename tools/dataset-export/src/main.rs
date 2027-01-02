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
use tokio::sync::Semaphore;

const REQUESTS_AT_ONCE: usize = 512;
/// Far more than the network needs: R2 can hold back a pack it has not served lately for minutes, and these waits must overlap.
const PACKS_AT_ONCE: usize = 512;
/// Records whose images may be in memory at a time, about 4 KB each.
const RECORDS_AT_ONCE: usize = 400_000;
/// The most records of one pack read together.
const BATCH: usize = 4_000;
/// One crop in this many may be missing from its page's file; more than that is a fault and not a page being republished.
const MISSING: u64 = 200;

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

/// `YYYY-MM-DD`, or that and a suffix as in `2026-12-25-r2`: the form the site serves.
fn is_version(version: &str) -> bool {
    let bytes = version.as_bytes();
    let dated = bytes.len() >= 10 && bytes[..10].iter().enumerate().all(|(i, b)| if i == 4 || i == 7 { *b == b'-' } else { b.is_ascii_digit() });
    let suffixed = |suffix: &[u8]| {
        suffix[0] == b'-' && (2..=17).contains(&suffix.len()) && suffix[1..].iter().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit())
    };
    dated && (bytes.len() == 10 || suffixed(&bytes[10..]))
}

fn too_many_missing(missing: u64, kept: u64) -> bool {
    missing * MISSING > kept + missing
}

#[tokio::main]
async fn main() -> Result<()> {
    let [script, version, out] = env::args().skip(1).collect::<Vec<_>>().try_into().ok().context("usage: dataset-export <script> <version> <output folder>")?;
    if !release::describes(&script) {
        bail!("no dataset is described for {script:?}");
    }
    if !is_version(&version) {
        bail!("invalid version (expected YYYY-MM-DD or YYYY-MM-DD-suffix): {version:?}");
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
    eprintln!("left out: {} withheld, {} flagged, {} unlabelled, {} by licence, {} missing", stats.withheld, stats.flagged, stats.unlabeled, stats.licence, stats.missing_bundle);
    if too_many_missing(stats.missing_bundle, records.len() as u64) {
        bail!("{} of {} crops are missing from the files of their pages", stats.missing_bundle, records.len() as u64 + stats.missing_bundle);
    }
    eprintln!("{} records at {:.0?}", records.len(), begun.elapsed());
    eprintln!("{}", files.report());
    let images = Arc::new(Images::locate(files.clone(), origin.clone(), &records).await?);

    let folder = PathBuf::from(out).join(&script).join(&version);
    if folder.exists() {
        std::fs::remove_dir_all(&folder)?;
    }
    let total = records.len();
    let writer = Writer::start(Target { script, version, origin, folder: folder.clone(), shard_rows: 50_000, total })?;

    let mut batches: Vec<Vec<_>> = Vec::new();
    for record in records {
        let pack = |r: &records::Record| r.place.as_ref().map(|p| p.pack.clone());
        match batches.last_mut() {
            Some(batch) if batch.len() < BATCH && pack(&batch[0]) == pack(&record) => batch.push(record),
            _ => batches.push(vec![record]),
        }
    }
    let room = Arc::new(Semaphore::new(RECORDS_AT_ONCE));
    // Room is given in the order of writing: a later batch that took it first would wait for an earlier one that has none.
    let read = stream::iter(batches).then(|records| {
        let room = room.clone();
        async move { (room.acquire_many_owned(records.len() as u32).await, records) }
    })
    .map(|(room, records)| {
        let images = images.clone();
        tokio::spawn(async move {
            let room = room?;
            images.read(&records).await.map(|images| (Batch { records, images }, room))
        })
    })
    .buffered(PACKS_AT_ONCE);
    let mut failed = None;
    let mut read = std::pin::pin!(read);
    while let Some(batch) = read.next().await {
        match batch.map_err(Into::into).and_then(|b| b) {
            Ok((batch, _room)) => {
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
    eprintln!("{}", files.report());
    let manifest = writer.finish(&stats, [&images.from_pack, &images.from_media, &images.from_http].map(|n| n.load(Relaxed)))?;
    println!(
        "Exported {} ({} crops, {} distinct chars, {} books) in {:.0?}; {} file requests, {:.2} GB read",
        folder.display(), total, manifest["counts"]["distinct_chars"], manifest["counts"]["books"],
        begun.elapsed(), files.requests.load(Relaxed), files.bytes.load(Relaxed) as f64 / 1e9
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::{is_version, too_many_missing};

    #[test]
    fn one_crop_in_200_may_be_missing_and_no_more() {
        assert!(!too_many_missing(1, 199));
        assert!(too_many_missing(1, 198));
        assert!(!too_many_missing(0, 1));
    }

    #[test]
    fn versions_are_dates_with_an_optional_suffix() {
        assert!(["2026-12-25", "2026-12-25-r2"].into_iter().all(is_version));
        assert!(!["", "latest", "2026-12-2", "2026-12-25-", "2026-12-25r2", "2026-12-25-../x", "../2026-12"].into_iter().any(is_version));
    }
}
