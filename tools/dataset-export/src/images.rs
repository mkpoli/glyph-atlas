//! Image bytes: ranges of the packs that hold them, or the place the site's key map gives.

use crate::records::{Record, gunzip};
use crate::store::Files;
use anyhow::{Context, Result, bail};
use futures::stream::{self, StreamExt, TryStreamExt};
use serde_json::Value;
use std::collections::HashMap;
use std::sync::Arc;
use std::sync::atomic::{AtomicU64, Ordering};

/// Two images nearer than this are read together. For Kana, 64 KB reads 3 GB in 199,000 requests and 128 KB reads 7.7 GB in 151,000.
const GAP: u64 = 64 << 10;
/// No more than this is read together. R2 can send a pack in blocks of 128 KB with some 15 seconds before each (2 January 2027):
/// 4 MB in one answer then take eight minutes, while short ranges asked side by side wait for two blocks.
const SPAN: u64 = 256 << 10;

type Spot = (String, u64, u64);

pub struct Images {
    files: Arc<Files>,
    origin: String,
    /// Where the images outside the packs are, by media key.
    spots: HashMap<String, Spot>,
    pub from_pack: AtomicU64,
    pub from_media: AtomicU64,
    pub from_http: AtomicU64,
}

/// The key in `/atlas/media/<key>.webp`.
fn media_key(address: &str) -> Option<&str> {
    let key = address.rsplit_once("/atlas/media/")?.1.strip_suffix(".webp")?;
    (key.len() == 64 && key.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))).then_some(key)
}

/// Spans (start, end) that cover every (start, size), joined where the gap is small.
fn spans(mut places: Vec<(u64, u64)>) -> Vec<(u64, u64)> {
    places.sort_unstable();
    let mut out: Vec<(u64, u64)> = Vec::new();
    for (start, size) in places {
        match out.last_mut() {
            Some(last) if start < last.1 || (start <= last.1 + GAP && start + size <= last.0 + SPAN) => last.1 = last.1.max(start + size),
            _ => out.push((start, start + size)),
        }
    }
    out
}

/// Where the key map puts `keys`, which share their first three digits; a key it lacks is left out.
async fn look_up(files: &Files, prefix: &str, keys: Vec<String>) -> Result<Vec<(String, Spot)>> {
    let Some(data) = files.get(&format!("v3/media/{prefix}.json.gz"), None).await? else {
        return Ok(Vec::new());
    };
    let shard: Value = serde_json::from_slice(&gunzip(data)?).with_context(|| format!("key map {prefix}"))?;
    let spot = |key: String| {
        let place = shard["keys"].get(&key[3..])?;
        let object = shard["objects"].get(place.get(0)?.as_u64()? as usize)?.as_str()?.to_owned();
        Some((key, (object, place.get(1)?.as_u64()?, place.get(2)?.as_u64()?)))
    };
    Ok(keys.into_iter().filter_map(spot).collect())
}

impl Images {
    /// Looks up every image that is read by its address, asking for each part of the key map once.
    pub async fn locate(files: Arc<Files>, origin: String, records: &[Record]) -> Result<Self> {
        let mut wanted: HashMap<String, Vec<String>> = HashMap::new();
        for key in records.iter().filter(|r| r.outside_packs()).filter_map(|r| media_key(r.image.as_deref()?)) {
            wanted.entry(key[..3].to_owned()).or_default().push(key.to_owned());
        }
        let mut spots = HashMap::new();
        let mut found = stream::iter(wanted.into_iter().map(|(prefix, keys)| {
            let files = files.clone();
            tokio::spawn(async move { look_up(&files, &prefix, keys).await })
        }))
        .buffer_unordered(32);
        while let Some(shard) = found.next().await {
            spots.extend(shard??);
        }
        drop(found);
        Ok(Self { files, origin, spots, from_pack: 0.into(), from_media: 0.into(), from_http: 0.into() })
    }

    /// The images of `records`, which name one pack, in their order.
    pub async fn read(&self, records: &[Record]) -> Result<Vec<Vec<u8>>> {
        let packed = |r: &&Record| !r.outside_packs() && r.place.is_some();
        let pack = records.iter().find(packed).and_then(|r| r.place.as_ref()).map(|p| p.pack.clone());
        let spans = spans(records.iter().filter(packed).filter_map(|r| r.place.as_ref()).map(|p| (p.start, p.size)).collect());
        let parts: Vec<Option<Vec<u8>>> = match &pack {
            Some(pack) => stream::iter(spans.clone().into_iter().map(|span| self.files.get(pack, Some(span)))).buffered(64).try_collect().await?,
            None => Vec::new(),
        };
        stream::iter((0..records.len()).map(|index| {
            let (record, spans, parts) = (&records[index], &spans, &parts);
            async move {
                if let (false, Some(place)) = (record.outside_packs(), &record.place) {
                    let span = spans.partition_point(|s| s.0 <= place.start) - 1;
                    if let Some(part) = &parts[span] {
                        let start = (place.start - spans[span].0) as usize;
                        self.from_pack.fetch_add(1, Ordering::Relaxed);
                        return Ok(part[start..start + place.size as usize].to_vec());
                    }
                }
                self.by_address(record).await
            }
        }))
        .buffered(64)
        .try_collect()
        .await
    }

    async fn by_address(&self, record: &Record) -> Result<Vec<u8>> {
        let Some(address) = record.image.as_deref() else {
            bail!("crop {} has no image", record.id);
        };
        let spot = match media_key(address) {
            Some(key) => match self.spots.get(key) {
                Some(spot) => Some(spot.clone()),
                // The pack its page names is gone; the key map says where the image is now.
                None => look_up(&self.files, &key[..3], vec![key.to_owned()]).await?.pop().map(|found| found.1),
            },
            None => None,
        };
        if let Some((object, start, size)) = spot
            && let Some(image) = self.files.get(&object, Some((start, start + size))).await? {
                self.from_media.fetch_add(1, Ordering::Relaxed);
                return Ok(image);
            }
        let url = if address.starts_with("http") { address.to_owned() } else { format!("{}{address}", self.origin) };
        let image = self.files.get_url(&url).await.with_context(|| format!("crop {}", record.id))?;
        self.from_http.fetch_add(1, Ordering::Relaxed);
        Ok(image)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn near_images_are_read_together_and_far_ones_apart() {
        assert_eq!(spans(vec![(1000 + GAP, 10), (0, 1000), (3 * GAP, 5)]), [(0, 1010 + GAP), (3 * GAP, 3 * GAP + 5)]);
        assert_eq!(spans(vec![(0, 100), (10, 5)]), [(0, 100)]);
        assert_eq!(spans(vec![(0, SPAN), (SPAN, 10), (SPAN + 5, 10)]), [(0, SPAN), (SPAN, SPAN + 15)]);
    }

    #[test]
    fn only_media_addresses_have_a_key() {
        let key = "a".repeat(64);
        assert_eq!(media_key(&format!("/atlas/media/{key}.webp")), Some(key.as_str()));
        assert_eq!(media_key("/atlas/media/abc.webp"), None);
    }
}
