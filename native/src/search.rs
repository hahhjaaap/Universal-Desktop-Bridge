//! The ASCII subset of splitlines() and casefold() on an already checked source file.
use pyo3::prelude::*;

#[pyfunction]
pub fn source_hits(py: Python<'_>, data: &[u8], needle: &str) -> Option<Vec<(usize, String)>> {
    py.detach(|| {
        if !data.is_ascii() {
            return None; // Python owns UTF-8 validation, BOMs and Unicode case folding.
        }
        let source = std::str::from_utf8(data).ok()?;
        let folded = source.to_ascii_lowercase();
        let mut hits = Vec::new();
        // Avoid splitting the file at all for the common no-match case.
        if !folded.contains(needle) {
            return Some(hits);
        }
        for (i, (line, lower)) in source.lines().zip(folded.lines()).enumerate() {
            // Rust lines handles LF and CRLF. Python recognizes extra separators.
            if line.bytes().any(|b| matches!(b, 11..=13 | 28..=30)) {
                return None;
            }
            if lower.contains(needle) {
                hits.push((i + 1, line[..line.len().min(300)].to_owned()));
                if hits.len() == 10 {
                    break;
                }
            }
        }
        Some(hits)
    })
}
