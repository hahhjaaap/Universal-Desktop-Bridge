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

/// One pair of bounded scratch buffers per persistent capture surface.
/// A mutable PyO3 borrow prevents concurrent reuse while the GIL is released.
#[pyclass(module = "udb._native")]
#[derive(Default)]
pub struct FrameEncoder {
    bgrx: Vec<u8>,
    stripe: Vec<u8>,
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
        let Self { bgrx, stripe } = self;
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
                    // Zero filter, RGB channels only. The X byte is unspecified.
                    let (pixels, _) = src.as_chunks::<4>();
                    let (bytes, _) = row[1..].as_chunks_mut::<3>();
                    for (&[b, g, r, _], rgb) in pixels.iter().zip(bytes) {
                        *rgb = [r, g, b];
                    }
                }
                encoder.write_all(&stripe[..(bottom - y) * row_len])
            })?;
            if limit != 0 && encoder.total_out() as usize + PNG_OVERHEAD > limit {
                return Ok(None);
            }
        }
        let mut png = py.detach(|| encoder.finish())?;
        let compressed = png.len() - IDAT_PAYLOAD;
        if limit != 0 && compressed + PNG_OVERHEAD > limit {
            return Ok(None);
        }
        png[IDAT_LENGTH..IDAT_TAG].copy_from_slice(&(compressed as u32).to_be_bytes());
        let crc = crc32fast::hash(&png[IDAT_TAG..]);
        png.extend_from_slice(&crc.to_be_bytes());
        png.extend_from_slice(b"\0\0\0\0IEND\xaeB\x60\x82");
        Ok(Some(PyBytes::new(py, &png)))
    }
}
