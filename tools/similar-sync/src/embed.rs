//! Vectors of images. Images are decoded on the processor while the GPU works on the batch before.

use crate::{Spent, image};
use anyhow::{Context, Result, ensure};
use half::f16;
use rayon::prelude::*;
use std::io::Write;
use std::path::Path;
use std::sync::mpsc::sync_channel;
use tch::{CModule, Device, Kind, Tensor};

/// Images the GPU takes at once, as in `embed_pending`.
const BATCH: usize = 512;

/// `model` holds `encoder.pt`, traced from grey bytes to vectors, and `encoder.json` with the size it takes.
/// `images` holds `images.bin` and the end of each image in it, `images.u64`.
pub fn run(model: &Path, images: &Path, output: &Path) -> Result<serde_json::Value> {
    let mut spent = Spent::default();
    let about: serde_json::Value = serde_json::from_slice(&std::fs::read(model.join("encoder.json"))?)?;
    let size = about["size"].as_u64().context("encoder.json names no size")? as usize;
    ensure!(size > 0, "encoder.json names no size");
    let raw = std::fs::read(images.join("images.bin"))?;
    let ends: Vec<usize> = std::fs::read(images.join("images.u64"))?.chunks_exact(8).map(|b| u64::from_le_bytes(b.try_into().unwrap()) as usize).collect();
    tch::jit::f_set_profiling_mode(false)?;
    let encoder = spent.time("load the encoder", || CModule::load_on_device(model.join("encoder.pt"), Device::Cuda(0)))?;
    let begun = std::time::Instant::now();
    let (send, batches) = sync_channel::<Result<(Vec<u8>, f64)>>(2);
    let mut out = std::io::BufWriter::new(std::fs::File::create(output)?);
    let mut prepared = 0.0;
    std::thread::scope(|scope| -> Result<()> {
        let (raw, ends) = (&raw, &ends);
        // The thread owns the sender, so that the batches end with it.
        scope.spawn(move || {
            for start in (0..ends.len()).step_by(BATCH) {
                let begun = std::time::Instant::now();
                let n = BATCH.min(ends.len() - start);
                let mut pixels = vec![0u8; n * size * size];
                let done = pixels.par_chunks_exact_mut(size * size).enumerate().try_for_each(|(i, out)| {
                    let at = start + i;
                    image::prepare(&raw[at.checked_sub(1).map_or(0, |before| ends[before])..ends[at]], size, out).with_context(|| format!("image {at}"))
                });
                if send.send(done.map(|()| (pixels, begun.elapsed().as_secs_f64()))).is_err() {
                    return;
                }
            }
        });
        for batch in batches {
            let (pixels, seconds) = batch?;
            prepared += seconds;
            let n = (pixels.len() / (size * size)) as i64;
            let vectors = spent.time("GPU", || -> Result<Vec<f32>> {
                let input = Tensor::from_data_size(&pixels, &[n, size as i64, size as i64], Kind::Uint8).to_device(Device::Cuda(0));
                let vectors = tch::no_grad(|| encoder.forward_ts(&[input]))?.to_device(Device::Cpu).contiguous().view(-1);
                let mut numbers = vec![0f32; vectors.numel()];
                vectors.copy_data(&mut numbers, vectors.numel());
                Ok(numbers)
            })?;
            for number in vectors {
                out.write_all(&f16::from_f32(number).to_le_bytes())?;
            }
        }
        Ok(())
    })?;
    out.flush()?;
    Ok(serde_json::json!({"images": ends.len(), "seconds": begun.elapsed().as_secs_f64(), "prepare_seconds": prepared, "spent": spent.report()}))
}
