//! Bounded operations on already authorized data. No OS I/O or input injection.
#![forbid(unsafe_code)]

mod capture;
mod input;
mod search;
mod wire;

use pyo3::prelude::*;
use sha2::{Digest, Sha256};

#[pyfunction]
fn base64_text(py: Python<'_>, data: &[u8]) -> String {
    py.detach(|| base64_simd::STANDARD.encode_to_string(data))
}

#[pyfunction]
fn frame_digest(py: Python<'_>, prefix: &[u8], png_base64: &str) -> String {
    py.detach(|| {
        let digest = Sha256::new()
            .chain_update(prefix)
            .chain_update(png_base64.as_bytes())
            .finalize();
        const HEX: &[u8; 16] = b"0123456789abcdef";
        let mut hex = String::with_capacity(64);
        for byte in digest {
            hex.push(HEX[(byte >> 4) as usize] as char);
            hex.push(HEX[(byte & 15) as usize] as char);
        }
        hex
    })
}

#[pymodule]
fn _native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<capture::FrameEncoder>()?;
    m.add("INPUT_SIZE", input::INPUT_SIZE)?;
    m.add_function(wrap_pyfunction!(search::source_hits, m)?)?;
    m.add_function(wrap_pyfunction!(wire::json_line, m)?)?;
    m.add_function(wrap_pyfunction!(wire::ascii_json, m)?)?;
    m.add_function(wrap_pyfunction!(capture::encode_bgrx_png, m)?)?;
    m.add_function(wrap_pyfunction!(input::unicode_events, m)?)?;
    m.add_function(wrap_pyfunction!(input::mouse_events, m)?)?;
    m.add_function(wrap_pyfunction!(input::run_timeline, m)?)?;
    m.add_function(wrap_pyfunction!(base64_text, m)?)?;
    m.add_function(wrap_pyfunction!(frame_digest, m)?)?;
    Ok(())
}
