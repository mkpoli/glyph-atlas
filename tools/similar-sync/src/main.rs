//! The two long steps of the similar-glyph sync, on the same store and with the same results as
//! `glyph_atlas.similar_sync`: `compare` finds the neighbours of the waiting crops, `embed` makes vectors of
//! images. Both run PyTorch's own GPU kernels through `tch`.

mod compare;
mod embed;
mod image;

use anyhow::{Result, bail};
use std::path::Path;

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let args: Vec<&str> = args.iter().map(String::as_str).collect();
    // Torch's own threads would only wait beside the GPU, at full load; the work here is shared out by rayon.
    tch::set_num_threads(1);
    let report = match args[..] {
        ["compare", store] => compare::run(Path::new(store))?,
        ["embed", model, images, output] => embed::run(Path::new(model), Path::new(images), Path::new(output))?,
        _ => bail!("similar-sync compare STORE | similar-sync embed MODEL IMAGES OUTPUT"),
    };
    println!("{}", serde_json::to_string_pretty(&report)?);
    Ok(())
}

/// Wall time by step.
#[derive(Default)]
pub struct Spent(Vec<(&'static str, f64)>);

impl Spent {
    pub fn time<T>(&mut self, name: &'static str, step: impl FnOnce() -> T) -> T {
        let begun = std::time::Instant::now();
        let out = step();
        let seconds = begun.elapsed().as_secs_f64();
        match self.0.iter_mut().find(|held| held.0 == name) {
            Some(held) => held.1 += seconds,
            None => self.0.push((name, seconds)),
        }
        out
    }

    /// The steps, the processor time and the peak memory of the whole process.
    pub fn report(&self) -> serde_json::Value {
        let stat = std::fs::read_to_string("/proc/self/stat").unwrap_or_default();
        let fields: Vec<&str> = stat.rsplit(')').next().unwrap_or("").split_whitespace().collect();
        let ticks = |n: usize| fields.get(n).and_then(|f| f.parse::<f64>().ok()).unwrap_or(0.0) / 100.0;
        let status = std::fs::read_to_string("/proc/self/status").unwrap_or_default();
        let peak = status.lines().find_map(|l| l.strip_prefix("VmHWM:")).and_then(|l| l.split_whitespace().next()?.parse::<f64>().ok());
        serde_json::json!({
            "wall": self.0.iter().map(|(name, s)| (name.to_string(), (s * 10.0).round() / 10.0)).collect::<std::collections::BTreeMap<_, _>>(),
            "cpu": ticks(11) + ticks(12),
            "peak_gib": peak.map(|kib| (kib / 1048576.0 * 100.0).round() / 100.0),
        })
    }
}
