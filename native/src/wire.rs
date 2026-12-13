//! The common compact JSON-RPC subset. Delegate unusual Python values to
//! json.dumps before any bytes are written, including non-string dict keys,
//! subclasses, circular/deep containers, unpaired surrogates and large ints.
use pyo3::{
    prelude::*,
    types::{PyBool, PyBytes, PyDict, PyFloat, PyInt, PyList, PyString, PyTuple},
};
use serde_core::Serializer as _;
use std::io::{self, Write};

// serde_json handles quoting and control bytes. Python's ensure_ascii additionally
// escapes DEL and each UTF-16 unit above it (including both halves of non-BMP text).
struct Ascii;
impl serde_json::ser::Formatter for Ascii {
    fn write_string_fragment<W: ?Sized + Write>(&mut self, w: &mut W, s: &str) -> io::Result<()> {
        if s.is_ascii() && !s.contains('\x7f') {
            return w.write_all(s.as_bytes());
        }
        for u in s.encode_utf16() {
            if u < 127 {
                w.write_all(&[u as u8])?;
            } else {
                let mut escaped = *b"\\u0000";
                for (digit, bits) in escaped[2..].iter_mut().zip([12, 8, 4, 0]) {
                    *digit = b"0123456789abcdef"[usize::from((u >> bits) & 15)];
                }
                w.write_all(&escaped)?;
            }
        }
        Ok(())
    }
}

fn string(out: &mut Vec<u8>, s: &Bound<'_, PyString>, ascii: bool) -> Option<()> {
    let text = s.to_str().ok()?;
    if ascii {
        serde_json::Serializer::with_formatter(out, Ascii)
            .serialize_str(text)
            .ok()
    } else {
        serde_json::to_writer(out, text).ok()
    }
}

fn append(out: &mut Vec<u8>, value: &Bound<'_, PyAny>, ascii: bool, depth: usize) -> Option<()> {
    if depth > 32 || out.len() > 16 * 1024 * 1024 {
        return None;
    }
    if let Ok(s) = value.cast_exact::<PyString>() {
        string(out, s, ascii)?;
    } else if let Ok(dict) = value.cast_exact::<PyDict>() {
        out.push(b'{');
        for (i, (key, item)) in dict.iter().enumerate() {
            if i != 0 {
                out.push(b',');
            }
            string(out, key.cast_exact::<PyString>().ok()?, ascii)?;
            out.push(b':');
            append(out, &item, ascii, depth + 1)?;
        }
        out.push(b'}');
    } else if value.is_exact_instance_of::<PyList>() || value.is_exact_instance_of::<PyTuple>() {
        out.push(b'[');
        for (i, item) in value.try_iter().ok()?.enumerate() {
            if i != 0 {
                out.push(b',');
            }
            append(out, &item.ok()?, ascii, depth + 1)?;
        }
        out.push(b']');
    } else if value.is_none() {
        out.extend_from_slice(b"null");
    } else if let Ok(b) = value.cast_exact::<PyBool>() {
        out.extend_from_slice(if b.is_true() { b"true" } else { b"false" });
    } else if value.is_exact_instance_of::<PyInt>() {
        serde_json::to_writer(out, &value.extract::<i64>().ok()?).ok()?;
    } else if let Ok(f) = value.cast_exact::<PyFloat>() {
        if !f.value().is_finite() {
            return None;
        }
        // Python preserves negative zero and uses its own exponent formatting.
        out.extend_from_slice(f.repr().ok()?.to_str().ok()?.as_bytes());
    } else {
        return None;
    }
    Some(())
}

#[pyfunction]
pub fn json_line<'py>(value: &Bound<'py, PyAny>, ascii: bool) -> Option<Bound<'py, PyBytes>> {
    let mut out = Vec::with_capacity(512);
    append(&mut out, value, ascii, 0)?;
    out.push(b'\n');
    Some(PyBytes::new(value.py(), &out))
}

#[pyfunction]
pub fn ascii_json(value: &Bound<'_, PyAny>) -> Option<String> {
    let mut out = Vec::with_capacity(512);
    append(&mut out, value, true, 0)?;
    String::from_utf8(out).ok()
}
