//! Encode only the caller's top-down, already acquired 32-bit DIB.
use flate2::{write::ZlibEncoder, Compression};
use pyo3::{
    buffer::PyBuffer,
    exceptions::PyValueError,
    prelude::*,
    types::{PyBytes, PyMemoryView, PySlice},
};
use std::io::Write;

const IDAT_LENGTH: usize = 8 + 12 + 13; // Signature and IHDR.
const IDAT_TAG: usize = IDAT_LENGTH + 4;
const IDAT_PAYLOAD: usize = IDAT_TAG + 4;
const PNG_OVERHEAD: usize = IDAT_LENGTH + 2 * 12; // Single IDAT and IEND.
const STRIPE_BYTES: usize = 128 * 1024;

// Fixed groups let LLVM vectorize this shuffle. Never compare or encode X.
#[inline]
fn pack(src: &[u8], row: &mut [u8]) {
    for (&[b, g, r, _], rgb) in src
        .as_chunks::<4>()
        .0
        .iter()
        .zip(row[1..].as_chunks_mut::<3>().0)
    {
        *rgb = [r, g, b];
    }
}

// Two adjacent BGRX pixels in each of two rows. Average all four in
// one pass, rounding once, before channel packing or change detection.
fn half_row(pair: &[u8], row: &mut [u8]) {
    let (top, bottom) = pair.split_at(pair.len() / 2);
    for ((a, b), out) in top
        .as_chunks::<8>()
        .0
        .iter()
        .zip(bottom.as_chunks::<8>().0)
        .zip(row[1..].as_chunks_mut::<3>().0)
    {
        let mean = |i: usize| {
            ((a[i] as u16 + a[i + 4] as u16 + b[i] as u16 + b[i + 4] as u16 + 2) / 4) as u8
        };
        *out = [mean(2), mean(1), mean(0)];
    }
}

fn header(width: usize, height: usize) -> Vec<u8> {
    let mut png = Vec::with_capacity(4096);
    png.extend_from_slice(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR");
    png.extend_from_slice(&(width as u32).to_be_bytes());
    png.extend_from_slice(&(height as u32).to_be_bytes());
    png.extend_from_slice(&[8, 2, 0, 0, 0]); // 8-bit RGB, no interlace
    png.extend_from_slice(&crc32fast::hash(&png[12..]).to_be_bytes());
    png.extend_from_slice(b"\0\0\0\0IDAT");
    png
}

#[pyfunction]
pub fn encode_bgrx_png<'py>(
    py: Python<'py>,
    src: &Bound<'py, PyMemoryView>,
    width: usize,
    height: usize,
    limit: usize,
) -> PyResult<Option<Bound<'py, PyBytes>>> {
    FrameEncoder::default().encode(py, src, width, height, limit)
}

/// A single cached RGB frame and its independently compressed bands per
/// persistent surface. One-shot encoding uses only the stripe buffers.
/// A mutable PyO3 borrow prevents concurrent reuse while the GIL is released.
#[pyclass(module = "udb._native")]
#[derive(Default)]
pub struct FrameEncoder {
    bgrx: Vec<u8>,
    stripe: Vec<u8>,
    rows: Vec<u8>,
    bands: Vec<Band>,
    filtered: Vec<u8>,
    key: Option<(usize, usize, usize)>,
    png: Option<Py<PyBytes>>,
}

#[pymethods]
impl FrameEncoder {
    #[new]
    fn new() -> Self {
        Self::default()
    }

    fn encode<'py>(
        &mut self,
        py: Python<'py>,
        src: &Bound<'py, PyMemoryView>,
        width: usize,
        height: usize,
        limit: usize,
    ) -> PyResult<Option<Bound<'py, PyBytes>>> {
        if !(1..=1920).contains(&width) || !(1..=1440).contains(&height) {
            return Err(PyValueError::new_err(
                "Invalid bounded screenshot dimensions",
            ));
        }
        let stride = width * 4;
        if src.len()? != stride * height {
            return Err(PyValueError::new_err("Mismatched BGRX buffer length"));
        }
        let row_len = width * 3 + 1;
        let rows = height.min(STRIPE_BYTES / row_len);
        let Self { bgrx, stripe, .. } = self;
        bgrx.resize(rows * stride, 0);
        stripe.resize(rows * row_len, 0);
        // A resize can move a former RGB byte into the PNG filter column.
        for row in stripe.chunks_exact_mut(row_len) {
            row[0] = 0;
        }
        let mut encoder = ZlibEncoder::new(header(width, height), Compression::new(3));
        for y in (0..height).step_by(rows) {
            let bottom = (y + rows).min(height);
            // Snapshot only the next stripe. A ctypes or bytearray exporter can be
            // mutable, so no Python-owned pixels are borrowed while the GIL is released.
            let span = PySlice::new(py, (y * stride) as isize, (bottom * stride) as isize, 1);
            let block = &mut bgrx[..(bottom - y) * stride];
            PyBuffer::<u8>::get(&src.get_item(span)?)?.copy_to_slice(py, block)?;
            py.detach(|| {
                for (src, row) in block
                    .chunks_exact(stride)
                    .zip(stripe.chunks_exact_mut(row_len))
                {
                    pack(src, row);
                }
                encoder.write_all(&stripe[..(bottom - y) * row_len])
            })?;
            if limit != 0 && encoder.total_out() as usize + PNG_OVERHEAD > limit {
                return Ok(None);
            }
        }
        finish(py, encoder, limit)
    }

    /// Only for persistent surfaces. Compare fresh RGB scanlines, including
    /// every pixel in the requested region, before reusing a lossless PNG.
    #[pyo3(signature=(src,width,height,limit,half=false))]
    fn latest<'py>(
        &mut self,
        py: Python<'py>,
        src: &Bound<'py, PyMemoryView>,
        width: usize,
        height: usize,
        limit: usize,
        half: bool,
    ) -> PyResult<Option<Bound<'py, PyBytes>>> {
        if !(1..=1920).contains(&width) || !(1..=1440).contains(&height) {
            return Err(PyValueError::new_err(
                "Invalid bounded screenshot dimensions",
            ));
        }
        if half && (width > 960 || height > 720) {
            return Err(PyValueError::new_err(
                "Half-size source exceeds surface limit",
            ));
        }
        let stride = width * if half { 16 } else { 4 };
        if src.len()? != stride * height {
            return Err(PyValueError::new_err("Mismatched BGRX buffer length"));
        }
        let row_len = width * 3 + 1;
        let key = (width, height, limit);
        let changed = self.key.take() != Some(key);
        if changed {
            self.bands.clear();
        }
        let band_size = (3 * STRIPE_BYTES / row_len) * row_len;
        self.bands
            .resize_with(height.div_ceil(band_size / row_len), Band::default);
        self.rows.resize(row_len * height, 0);
        self.stripe.resize(row_len, 0);
        self.stripe[0] = 0;
        let mut dirty = changed;
        let n = (STRIPE_BYTES / stride).min(height);
        self.bgrx.resize(n * stride, 0);
        for (i, part) in self.rows.chunks_mut(n * row_len).enumerate() {
            let start = i * n * stride;
            let block = &mut self.bgrx[..part.len() / row_len * stride];
            let span = PySlice::new(py, start as isize, (start + block.len()) as isize, 1);
            PyBuffer::<u8>::get(&src.get_item(span)?)?.copy_to_slice(py, block)?;
            // Only owned data crosses the GIL boundary.
            py.detach(|| {
                for (y, (input, row)) in block
                    .chunks_exact(stride)
                    .zip(part.chunks_exact_mut(row_len))
                    .enumerate()
                {
                    if half {
                        half_row(input, &mut self.stripe);
                    } else {
                        pack(input, &mut self.stripe);
                    }
                    if row != self.stripe {
                        row.copy_from_slice(&self.stripe);
                        self.bands[(i * n + y) * row_len / band_size].valid = false;
                        dirty = true;
                    }
                }
            });
        }
        if dirty {
            let Self {
                rows,
                bands,
                filtered,
                ..
            } = self;
            self.png = py
                .detach(|| compose(rows, bands, filtered, band_size, width, height, limit))?
                .map(|png| PyBytes::new(py, &png).unbind());
        }
        self.key = Some(key);
        Ok(self.png.as_ref().map(|p| p.bind(py).clone()))
    }
}

// Sync-flushed DEFLATE bands have independent dictionaries and end on
// byte boundaries. A changed card need only recompress its own band.
#[derive(Default)]
struct Band {
    bytes: Vec<u8>,
    adler: u32,
    valid: bool,
}

impl Band {
    fn update(&mut self, data: &[u8], last: bool, level: Compression) -> std::io::Result<()> {
        self.bytes.clear();
        let mut stream = ZlibEncoder::new(std::mem::take(&mut self.bytes), level);
        stream.write_all(data)?;
        if !last {
            stream.flush()?;
        }
        let end = stream.get_ref().len();
        let mut bytes = stream.finish()?;
        let trailer = bytes.len() - 4;
        self.adler = u32::from_be_bytes(bytes[trailer..].try_into().unwrap());
        bytes.truncate(if last { trailer } else { end });
        self.bytes = bytes;
        self.valid = true;
        Ok(())
    }
}

fn compose(
    rows: &[u8],
    bands: &mut [Band],
    filtered: &mut Vec<u8>,
    size: usize,
    width: usize,
    height: usize,
    limit: usize,
) -> std::io::Result<Option<Vec<u8>>> {
    let mut png = header(width, height);
    let count = bands.len();
    let (mut a, mut b) = (1u64, 0u64);
    for (i, (data, band)) in rows.chunks(size).zip(bands).enumerate() {
        if !band.valid {
            // Skip deflate searches on high-entropy relay thumbnails that
            // fit even uncompressed. Sample only for codec choice.
            let noisy = data
                .as_chunks::<256>()
                .0
                .iter()
                .take(64)
                .filter(|s| s[0].abs_diff(s[3]) > 12)
                .count()
                > 40;
            if noisy {
                // Avoid Up on noisy data: differencing can push an otherwise
                // lossless preview over the relay limit.
                let level = if rows.len() + 1024 <= limit {
                    Compression::none()
                } else {
                    Compression::new(3)
                };
                band.update(data, i + 1 == count, level)?;
            } else {
                // PNG Up improves vertical runs. Start each band with an
                // unfiltered row so the next band never depends on it.
                let stride = width * 3 + 1;
                filtered.resize(data.len(), 0);
                filtered[..stride].copy_from_slice(&data[..stride]);
                for ((out, here), above) in
                    filtered[stride..].iter_mut().zip(&data[stride..]).zip(data)
                {
                    *out = here.wrapping_sub(*above);
                }
                for filter in filtered[stride..].iter_mut().step_by(stride) {
                    *filter = 2;
                }
                band.update(filtered, i + 1 == count, Compression::fast())?;
            }
        }
        // Preserve one RFC 1950 header, combine the per-band Adler-32s
        // using the length of the suffix, and append one stream checksum.
        png.extend_from_slice(&band.bytes[if i == 0 { 0 } else { 2 }..]);
        if limit != 0 && png.len() + 20 > limit {
            return Ok(None);
        }
        const MOD: u64 = 65521;
        b = (b + (band.adler >> 16) as u64 + (a + MOD - 1) * data.len() as u64) % MOD;
        a = (a + u64::from(band.adler & 65535) + MOD - 1) % MOD;
    }
    png.extend_from_slice(&(((b << 16) | a) as u32).to_be_bytes());
    Ok(complete(png, limit))
}

fn finish(
    py: Python<'_>,
    encoder: ZlibEncoder<Vec<u8>>,
    limit: usize,
) -> PyResult<Option<Bound<'_, PyBytes>>> {
    let png = py.detach(|| encoder.finish())?;
    Ok(complete(png, limit).map(|data| PyBytes::new(py, &data)))
}

fn complete(mut png: Vec<u8>, limit: usize) -> Option<Vec<u8>> {
    let compressed = png.len() - IDAT_PAYLOAD;
    if limit != 0 && compressed + PNG_OVERHEAD > limit {
        return None;
    }
    png[IDAT_LENGTH..IDAT_TAG].copy_from_slice(&(compressed as u32).to_be_bytes());
    let crc = crc32fast::hash(&png[IDAT_TAG..]);
    png.extend_from_slice(&crc.to_be_bytes());
    png.extend_from_slice(b"\0\0\0\0IEND\xaeB\x60\x82");
    Some(png)
}

#[cfg(test)]
mod tests {
    use super::*;
    use flate2::read::ZlibDecoder;
    use std::io::Read;

    #[test]
    fn half_preserves_fine_contrast_and_ignores_padding() {
        let mut output = [0; 4];
        half_row(
            &[
                255, 255, 255, 0, 0, 0, 0, 255, 0, 0, 0, 3, 255, 255, 255, 64,
            ],
            &mut output,
        );
        assert_eq!(output, [0, 128, 128, 128]);
    }

    #[test]
    fn independently_replaced_bands_form_one_valid_stream() {
        let width = 321;
        let stride = 3 * width + 1;
        let size = stride * 64;
        let height = 190;
        let mut rows = vec![0; stride * height];
        let mut bands: Vec<_> = (0..3).map(|_| Band::default()).collect();
        let mut scratch = Vec::new();
        for (i, band) in [0, 2, 1, 0].into_iter().enumerate() {
            rows[band * size + stride + 7] = i as u8 + 1;
            bands[band].valid = false;
            let png = compose(&rows, &mut bands, &mut scratch, size, width, height, 0)
                .unwrap()
                .unwrap();
            let end = png.len() - 16;
            assert_eq!(
                &png[end..end + 4],
                &crc32fast::hash(&png[IDAT_TAG..end]).to_be_bytes()
            );
            let mut decoded = Vec::new();
            ZlibDecoder::new(&png[IDAT_PAYLOAD..end])
                .read_to_end(&mut decoded)
                .unwrap();
            assert_eq!(decoded.len(), rows.len());
            for y in 0..height {
                let start = y * stride;
                if decoded[start] == 2 {
                    decoded[start] = 0;
                    for j in start + 1..start + stride {
                        decoded[j] = decoded[j].wrapping_add(decoded[j - stride]);
                    }
                }
            }
            assert_eq!(decoded, rows);
            assert!(compose(
                &rows,
                &mut bands,
                &mut scratch,
                size,
                width,
                height,
                png.len() - 1
            )
            .unwrap()
            .is_none());
        }
    }
}
