//! An image as the grey square the encoder takes, to the same bytes as `classify.preprocess` makes with Pillow.

use anyhow::{Result, bail};
use libwebp_sys as webp;

/// Pillow's fixed point: 22 bits after the point leave room for sums of 8-bit values.
const BITS: u32 = 32 - 8 - 2;

/// The grey values of a WebP image, as Pillow's `convert("L")` gives them, and its size.
fn grey(raw: &[u8]) -> Result<(Vec<u8>, usize, usize)> {
    // SAFETY: `features` is plain data that the call fills; `raw` outlives both calls.
    unsafe {
        let mut features: webp::WebPBitstreamFeatures = std::mem::zeroed();
        if webp::WebPGetFeatures(raw.as_ptr(), raw.len(), &mut features) != webp::VP8StatusCode::VP8_STATUS_OK {
            bail!("not a WebP image");
        }
        if features.has_animation != 0 {
            bail!("an animation");
        }
        let (width, height) = (features.width as usize, features.height as usize);
        let mut pixels = vec![0u8; width * height * 4];
        if webp::WebPDecodeRGBAInto(raw.as_ptr(), raw.len(), pixels.as_mut_ptr(), pixels.len(), (width * 4) as i32).is_null() {
            bail!("a damaged image");
        }
        if features.has_alpha != 0 {
            pixels.chunks_exact_mut(4).for_each(on_white);
        }
        let grey = pixels.chunks_exact(4).map(|p| ((u32::from(p[0]) * 19595 + u32::from(p[1]) * 38470 + u32::from(p[2]) * 7471 + 0x8000) >> 16) as u8).collect();
        Ok((grey, width, height))
    }
}

/// Pillow's `alpha_composite` over opaque white.
fn on_white(pixel: &mut [u8]) {
    let alpha = u32::from(pixel[3]);
    // Over an opaque ground the blend is (colour * alpha + white * (255 - alpha)) / 255, with 7 bits more.
    let over = alpha * 255 * 128 / 255;
    let under = 255 * 128 - over;
    for channel in &mut pixel[..3] {
        let sum = u32::from(*channel) * over + 255 * under + (0x80 << 7);
        *channel = ((((sum >> 8) + sum) >> 8) >> 7) as u8;
    }
}

/// For each output pixel, the first input pixel it draws on and the weights.
fn weights(from: usize, to: usize) -> Vec<(usize, Vec<i32>)> {
    let scale = from as f64 / to as f64;
    let support = scale.max(1.0);
    let step = 1.0 / support;
    (0..to).map(|out| {
        let center = (out as f64 + 0.5) * scale;
        let first = ((center - support + 0.5) as i64).max(0) as usize;
        let end = ((center + support + 0.5) as i64).min(from as i64) as usize;
        let mut line: Vec<f64> = (first..end).map(|x| (1.0 - ((x as f64 - center + 0.5) * step).abs()).max(0.0)).collect();
        let sum: f64 = line.iter().sum();
        if sum != 0.0 {
            line.iter_mut().for_each(|w| *w /= sum);
        }
        (first, line.iter().map(|w| (w.signum() * 0.5 + w * f64::from(1 << BITS)) as i32).collect())
    }).collect()
}

fn clip(sum: i32) -> u8 {
    (sum >> BITS).clamp(0, 255) as u8
}

/// `raw` decoded, padded with white to a square and scaled to `size`, written to `out`.
pub fn prepare(raw: &[u8], size: usize, out: &mut [u8]) -> Result<()> {
    let (grey, width, height) = grey(raw)?;
    let side = width.max(height);
    let (left, top) = ((side - width) / 2, (side - height) / 2);
    let mut square = vec![255u8; side * side];
    for (y, line) in grey.chunks_exact(width).enumerate() {
        let at = (top + y) * side + left;
        square[at..at + width].copy_from_slice(line);
    }
    if side == size {
        out.copy_from_slice(&square);
        return Ok(());
    }
    let weights = weights(side, size);
    let half = 1 << (BITS - 1);
    let mut across = vec![0u8; side * size];
    for (line, to) in square.chunks_exact(side).zip(across.chunks_exact_mut(size)) {
        for ((first, weights), to) in weights.iter().zip(to) {
            *to = clip(weights.iter().zip(&line[*first..]).fold(half, |sum, (w, &p)| sum + w * i32::from(p)));
        }
    }
    let mut sums = vec![0i32; size];
    for ((first, weights), to) in weights.iter().zip(out.chunks_exact_mut(size)) {
        sums.fill(half);
        for (w, line) in weights.iter().zip(across[first * size..].chunks_exact(size)) {
            sums.iter_mut().zip(line).for_each(|(sum, &p)| *sum += w * i32::from(p));
        }
        to.iter_mut().zip(&sums).for_each(|(to, &sum)| *to = clip(sum));
    }
    Ok(())
}
