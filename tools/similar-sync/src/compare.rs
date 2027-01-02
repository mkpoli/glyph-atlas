//! The `k` nearest crops of every waiting crop, and its place in the lists of the crops it is near to.

use crate::Spent;
use anyhow::{Context, Result, ensure};
use half::f16;
use memmap2::{Advice, Mmap};
use rayon::prelude::*;
use rusqlite::Connection;
use std::cmp::Reverse;
use std::collections::HashMap;
use std::fs::{File, OpenOptions};
use std::io::{Read, Seek, SeekFrom};
use std::os::unix::fs::FileExt;
use std::path::Path;
use tch::{Device, Kind, Tensor};

/// Neighbours kept for a crop.
const K: usize = 20;
/// Crops scored in one go, and the crops of the gallery they are scored against.
const BLOCK: usize = 1024;
const GALLERY: usize = 131_072;
/// Blocks between two saves.
const SAVE_EVERY: usize = 5;
const EMPTY: i16 = -32768;
const NO_MATCH: f64 = -2.0;
/// The floor of a list that takes no candidates.
const NO_FLOOR: i32 = 1 << 20;

/// One kind of neighbour list: `K` ids and scores a vector row, read and written a row at a time. Rows lie
/// far apart, and a call costs less than the page faults of a mapping.
struct Lists {
    ids: File,
    scores: File,
}

type Row = ([u64; K], [i16; K]);

impl Lists {
    fn open(folder: &Path, kind: &str, rows: usize) -> Result<Lists> {
        let open = |name: String, width: usize| -> Result<File> {
            let file = OpenOptions::new().read(true).write(true).open(folder.join(&name)).with_context(|| name.clone())?;
            ensure!(file.metadata()?.len() as usize == rows * K * width, "{name} is not of {rows} rows");
            Ok(file)
        };
        Ok(Lists { ids: open(format!("{kind}_ids.u64"), 8)?, scores: open(format!("{kind}_scores.i16"), 2)? })
    }

    fn read(&self, row: usize) -> Result<Row> {
        let (mut ids, mut scores) = ([0u8; K * 8], [0u8; K * 2]);
        self.ids.read_exact_at(&mut ids, (row * K * 8) as u64)?;
        self.scores.read_exact_at(&mut scores, (row * K * 2) as u64)?;
        Ok((std::array::from_fn(|i| u64::from_le_bytes(ids[i * 8..i * 8 + 8].try_into().unwrap())),
            std::array::from_fn(|i| i16::from_le_bytes([scores[i * 2], scores[i * 2 + 1]]))))
    }

    fn write(&self, row: usize, (ids, scores): &Row) -> Result<()> {
        self.ids.write_all_at(ids.map(u64::to_le_bytes).as_flattened(), (row * K * 8) as u64)?;
        Ok(self.scores.write_all_at(scores.map(i16::to_le_bytes).as_flattened(), (row * K * 2) as u64)?)
    }

    /// The score at place `width` of every row.
    fn last(&self, width: usize) -> Result<Vec<i16>> {
        let mut raw = Vec::new();
        (&self.scores).seek(SeekFrom::Start(0))?;
        (&self.scores).read_to_end(&mut raw)?;
        Ok(raw.chunks_exact(K * 2).map(|row| i16::from_le_bytes([row[width * 2 - 2], row[width * 2 - 1]])).collect())
    }

    fn save(&self) -> Result<()> {
        self.ids.sync_data()?;
        Ok(self.scores.sync_data()?)
    }
}

/// The crops with a vector, in the order of their vectors.
struct Crops {
    ids: Vec<i64>,
    rows: Vec<usize>,
    labels: Vec<i64>,
    waiting: Vec<usize>,
}

fn crops(db: &Connection) -> Result<Crops> {
    let mut out = Crops { ids: vec![], rows: vec![], labels: vec![], waiting: vec![] };
    let mut codes: HashMap<String, i64> = HashMap::new();
    let mut found = db.prepare("SELECT crop_id, vector_row, label, dirty_nb FROM crops WHERE status='active' AND vector_row IS NOT NULL ORDER BY vector_row")?;
    let mut rows = found.query([])?;
    while let Some(row) = rows.next()? {
        if row.get::<_, i64>(3)? != 0 {
            out.waiting.push(out.ids.len());
        }
        out.ids.push(row.get(0)?);
        out.rows.push(row.get::<_, i64>(1)? as usize);
        let label = row.get_ref(2)?.as_str_or_null()?.unwrap_or("");
        let code = if label.is_empty() {
            -1
        } else if let Some(&code) = codes.get(label) {
            code
        } else {
            let code = codes.len() as i64;
            codes.insert(label.to_string(), code);
            code
        };
        out.labels.push(code);
    }
    Ok(out)
}

fn milli(score: f32) -> i16 {
    (score * 1000.0).round_ties_even().clamp(-32767.0, 32767.0) as i16
}

/// What a block of queries gives: the best matches of each query, and the pairs that beat a crop's floor.
struct Matches {
    best: Vec<(f32, u32)>,
    over: Vec<(u32, u32, i16)>,
}

struct Gallery<'a> {
    vectors: Tensor,
    labels: Tensor,
    crops: &'a Crops,
    width: usize,
    /// For each kind, a score just under the least one that beats each crop's floor.
    bars: [Tensor; 2],
}

/// A pair over `floor` has a score of at least half a step above it; the margin is for rounding.
fn bar(floor: i32) -> f32 {
    ((floor as f32 + 0.5) / 1000.0 - 2e-4).max(NO_MATCH as f32)
}

impl Gallery<'_> {
    fn load<'a>(vectors: &[u8], dim: usize, crops: &'a Crops, width: usize, floors: &[Vec<i32>; 2]) -> Gallery<'a> {
        let n = crops.rows.len();
        let on_gpu = Tensor::empty([n as i64, dim as i64], (Kind::Half, Device::Cuda(0)));
        let bytes = dim * size_of::<f16>();
        let mut part = Vec::with_capacity(GALLERY * bytes);
        for (at, rows) in crops.rows.chunks(GALLERY).enumerate() {
            // Rows that follow each other go up straight from the file.
            let straight = rows[rows.len() - 1] - rows[0] + 1 == rows.len();
            let from = if straight {
                &vectors[rows[0] * bytes..(rows[0] + rows.len()) * bytes]
            } else {
                part.clear();
                rows.iter().for_each(|&row| part.extend_from_slice(&vectors[row * bytes..(row + 1) * bytes]));
                &part
            };
            // SAFETY: `from` outlives the tensor, which is only read.
            let from = unsafe { Tensor::from_blob(from.as_ptr(), &[rows.len() as i64, dim as i64], &[], Kind::Half, Device::Cpu) };
            on_gpu.narrow(0, (at * GALLERY) as i64, rows.len() as i64).copy_(&from);
        }
        let labels = Tensor::from_slice(&crops.labels).to_device(Device::Cuda(0));
        let bars = floors.each_ref().map(|floors| Tensor::from_slice(&floors.iter().map(|&f| bar(f)).collect::<Vec<_>>()).to_device(Device::Cuda(0)));
        Gallery { vectors: on_gpu, labels, crops, width, bars }
    }

    /// Take over the floors of the crops whose lists changed.
    fn raise(&mut self, kind: usize, changed: &[(u32, i32)]) {
        if changed.is_empty() {
            return;
        }
        let at = Tensor::from_slice(&changed.iter().map(|c| i64::from(c.0)).collect::<Vec<_>>()).to_device(Device::Cuda(0));
        let to = Tensor::from_slice(&changed.iter().map(|c| bar(c.1)).collect::<Vec<_>>()).to_device(Device::Cuda(0));
        let _ = self.bars[kind].index_copy_(0, &at, &to);
    }

    fn score(&self, queries: &[usize], floors: [&[i32]; 2]) -> [Matches; 2] {
        let n = self.crops.rows.len();
        let at = Tensor::from_slice(&queries.iter().map(|&q| q as i64).collect::<Vec<_>>()).to_device(Device::Cuda(0));
        let query = self.vectors.index_select(0, &at);
        let ours = self.labels.index_select(0, &at).unsqueeze(1);
        let mut out = [(); 2].map(|()| Matches { best: vec![(NO_MATCH as f32, 0); 0], over: vec![] });
        let mut parts: [Vec<(Vec<f32>, Vec<i64>, usize)>; 2] = Default::default();
        for start in (0..n).step_by(GALLERY) {
            let end = n.min(start + GALLERY);
            let len = (end - start) as i64;
            let mut scores = query.matmul(&self.vectors.narrow(0, start as i64, len).tr()).to_kind(Kind::Float);
            let own: Vec<(i64, i64)> = queries.iter().enumerate().filter(|(_, q)| (start..end).contains(q))
                .map(|(n, &q)| (n as i64, (q - start) as i64)).collect();
            if !own.is_empty() {
                let (a, b): (Vec<i64>, Vec<i64>) = own.into_iter().unzip();
                let index = [Some(Tensor::from_slice(&a).to_device(Device::Cuda(0))), Some(Tensor::from_slice(&b).to_device(Device::Cuda(0)))];
                let _ = scores.index_put_(&index, &Tensor::from(NO_MATCH as f32).to_device(Device::Cuda(0)), false);
            }
            for kind in 0..2 {
                if kind == 1 {
                    let theirs = self.labels.narrow(0, start as i64, len).unsqueeze(0);
                    let barred = theirs.eq_tensor(&ours).logical_or(&theirs.lt(0)).logical_or(&ours.lt(0));
                    let _ = scores.masked_fill_(&barred, NO_MATCH);
                }
                let width = self.width.min(end - start);
                let (best, near) = scores.topk(width as i64, 1, true, true);
                parts[kind].push((numbers(&best), numbers(&near), start));
                let over = scores.gt_tensor(&self.bars[kind].narrow(0, start as i64, len).unsqueeze(0)).nonzero();
                if over.size()[0] > 0 {
                    let (q, g) = (over.select(1, 0), over.select(1, 1));
                    let values: Vec<f32> = numbers(&scores.index(&[Some(&q), Some(&g)]));
                    let (q, g): (Vec<i64>, Vec<i64>) = (numbers(&q), numbers(&g));
                    out[kind].over.extend(q.iter().zip(&g).zip(&values).map(|((&q, &g), &v)| (q as u32, g as u32 + start as u32, milli(v)))
                        .filter(|&(_, g, score)| i32::from(score) > floors[kind][g as usize]));
                }
            }
        }
        let keep = self.width;
        for (kind, parts) in parts.iter().enumerate() {
            out[kind].best = (0..queries.len()).into_par_iter().flat_map_iter(|q| {
                let mut all: Vec<(f32, u32)> = parts.iter().flat_map(|(best, near, start)| {
                    let width = best.len() / queries.len();
                    (q * width..(q + 1) * width).map(move |i| (best[i], near[i] as u32 + *start as u32))
                }).collect();
                all.sort_by(|a, b| b.0.total_cmp(&a.0));
                all.truncate(keep);
                all
            }).collect();
        }
        out
    }
}

fn numbers<T: tch::kind::Element + Default + Clone>(from: &Tensor) -> Vec<T> {
    let from = from.to_device(Device::Cpu).contiguous().view(-1);
    let n = from.numel();
    let mut out = vec![T::default(); n];
    from.copy_data(&mut out, n);
    out
}

/// Insert the candidates `(crop, id, score)` into the lists of their crops: an id once, with its better score;
/// at the same score those there before come first, then the lower id. Returns how many found a place, and the
/// new floors.
fn insert(lists: &Lists, crops: &Crops, mut new: Vec<(u32, u64, i16)>, width: usize) -> Result<(usize, Vec<(u32, i32)>)> {
    new.par_sort_unstable();
    let groups: Vec<_> = new.chunk_by(|a, b| a.0 == b.0).collect();
    let changed = groups.into_par_iter().map(|group| {
        let crop = group[0].0;
        let at = crops.rows[crop as usize];
        let (mut ids, mut scores) = lists.read(at)?;
        let mut row: Vec<(u64, i16, bool)> = ids.iter().zip(&scores).map(|(&id, &score)| (id, score, false)).collect();
        row.extend(group.iter().map(|&(_, id, score)| (id, score, true)));
        row.sort_unstable_by_key(|&(id, score, new)| (id, Reverse(score), new));
        row.dedup_by_key(|entry| entry.0);
        row.sort_unstable_by_key(|&(id, score, new)| (Reverse(score), new, id));
        row.truncate(K);
        let added = row.iter().filter(|entry| entry.2).count();
        row.resize(K, (0, EMPTY, false));
        for (i, &(id, score, _)) in row.iter().enumerate() {
            (ids[i], scores[i]) = (id, score);
        }
        lists.write(at, &(ids, scores))?;
        Ok((added, (crop, i32::from(scores[width - 1]))))
    }).collect::<Result<Vec<_>>>()?;
    Ok((changed.iter().map(|c| c.0).sum(), changed.into_iter().map(|c| c.1).collect()))
}

pub fn run(store: &Path) -> Result<serde_json::Value> {
    let mut spent = Spent::default();
    let whole = std::time::Instant::now();
    let db = Connection::open(store.join("inventory.sqlite"))?;
    let _: String = db.query_row("PRAGMA journal_mode=WAL", [], |r| r.get(0))?;
    db.execute_batch("PRAGMA synchronous=NORMAL")?;
    let dim: usize = db.query_row("SELECT value FROM meta WHERE key='dim'", [], |r| r.get::<_, String>(0))?.parse()?;
    let retired: i64 = db.query_row("SELECT count(*) FROM crops WHERE status='retired' AND dirty_nb=1", [], |r| r.get(0))?;
    ensure!(retired == 0, "{retired} retired crops are still to be taken out of the lists");
    let crops = spent.time("read the inventory", || crops(&db))?;
    ensure!(crops.ids.len() > 1 && !crops.waiting.is_empty(), "nothing waits");
    let file = File::open(store.join("vectors.f16"))?;
    // SAFETY: vectors are only ever appended.
    let vectors = unsafe { Mmap::map(&file)? };
    ensure!(dim > 0, "the store names no size of a vector");
    let rows = vectors.len() / (dim * 2);
    ensure!(crops.rows.iter().all(|&row| row < rows), "a crop names a vector that is not there");
    let width = K.min(crops.ids.len() - 1);
    let folder = store.join("neighbours");
    let lists = [Lists::open(&folder, "sim", rows)?, Lists::open(&folder, "diff", rows)?];
    let mut floors: [Vec<i32>; 2] = spent.time("read the floors", || {
        let mut waits = vec![false; crops.ids.len()];
        crops.waiting.iter().for_each(|&n| waits[n] = true);
        let floors = |kind: usize| -> Result<Vec<i32>> {
            let last = lists[kind].last(width)?;
            Ok(crops.rows.iter().enumerate().map(|(n, &row)| {
                if waits[n] || (kind == 1 && crops.labels[n] < 0) { NO_FLOOR } else { i32::from(last[row]) }
            }).collect())
        };
        Ok::<_, anyhow::Error>([floors(0)?, floors(1)?])
    })?;
    vectors.advise(Advice::Sequential)?;
    let mut gallery = spent.time("load the gallery", || Gallery::load(&vectors, dim, &crops, width, &floors));
    let (mut saved, mut done, mut reverse) = (0, 0, 0);
    for queries in crops.waiting.chunks(BLOCK) {
        let [floor_sim, floor_diff] = &floors;
        let found = spent.time("score", || gallery.score(queries, [floor_sim, floor_diff]));
        spent.time("merge into lists", || -> Result<()> {
            for (kind, found) in found.into_iter().enumerate() {
                let new = found.over.iter().map(|&(q, g, score)| (g, crops.ids[queries[q as usize]] as u64, score)).collect();
                let (added, changed) = insert(&lists[kind], &crops, new, width)?;
                reverse += added;
                changed.iter().for_each(|&(crop, floor)| floors[kind][crop as usize] = floor);
                gallery.raise(kind, &changed);
                for (&query, best) in queries.iter().zip(found.best.chunks(width)) {
                    let (mut ids, mut scores) = ([0; K], [EMPTY; K]);
                    for (i, &(score, crop)) in best.iter().enumerate().filter(|(_, held)| held.0 > NO_MATCH as f32) {
                        (ids[i], scores[i]) = (crops.ids[crop as usize] as u64, milli(score));
                    }
                    lists[kind].write(crops.rows[query], &(ids, scores))?;
                }
            }
            Ok(())
        })?;
        done += queries.len();
        if done - saved >= SAVE_EVERY * BLOCK || done == crops.waiting.len() {
            spent.time("save", || -> Result<()> {
                lists.iter().try_for_each(Lists::save)?;
                let change = db.unchecked_transaction()?;
                let mut mark = change.prepare("UPDATE crops SET dirty_nb=0, dirty_pub=1 WHERE crop_id=?")?;
                for &n in &crops.waiting[saved..done] {
                    mark.execute([crops.ids[n]])?;
                }
                drop(mark);
                Ok(change.commit()?)
            })?;
            saved = done;
        }
    }
    Ok(serde_json::json!({"updated": done, "reverse_updated": reverse, "gallery": crops.ids.len(),
                          "seconds": whole.elapsed().as_secs_f64(), "spent": spent.report()}))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_pair_over_the_floor_is_over_the_bar() {
        for floor in -1999..1000 {
            let least = (-2000..=1000).map(|n| n as f32 / 1000.0 - 0.0005).find(|&score| i32::from(milli(score)) > floor).unwrap();
            assert!(least > bar(floor), "{floor}");
        }
        assert_eq!(bar(i32::from(EMPTY)), NO_MATCH as f32);
        assert!(bar(NO_FLOOR) > 1.0);
    }

    #[test]
    fn a_list_takes_each_crop_once_and_keeps_the_best() {
        let folder = std::env::temp_dir().join(format!("similar-sync-{}", std::process::id()));
        std::fs::create_dir_all(&folder).unwrap();
        std::fs::write(folder.join("sim_ids.u64"), vec![0; 2 * K * 8]).unwrap();
        std::fs::write(folder.join("sim_scores.i16"), EMPTY.to_le_bytes().repeat(2 * K)).unwrap();
        let lists = Lists::open(&folder, "sim", 2).unwrap();
        let crops = Crops { ids: vec![7, 8], rows: vec![0, 1], labels: vec![0, 0], waiting: vec![] };
        let held: Row = (std::array::from_fn(|i| 100 + i as u64), std::array::from_fn(|i| 900 - i as i16));
        lists.write(1, &held).unwrap();
        // One crop better than before, one new at the score of another, one under the floor.
        let (added, floors) = insert(&lists, &crops, vec![(1, 105, 950), (1, 50, 898), (1, 51, 880), (0, 60, 500)], K).unwrap();
        let (ids, scores) = lists.read(1).unwrap();
        assert_eq!((ids[..5].to_vec(), scores[..5].to_vec()), (vec![105, 100, 101, 102, 50], vec![950, 900, 899, 898, 898]));
        assert_eq!((ids[K - 1], added, floors), (118, 3, vec![(0, i32::from(EMPTY)), (1, 882)]));
        assert_eq!(lists.read(0).unwrap().1[..2], [500, EMPTY]);
        assert_eq!(lists.last(1).unwrap(), [500, 950]);
        std::fs::remove_dir_all(folder).unwrap();
    }
}
