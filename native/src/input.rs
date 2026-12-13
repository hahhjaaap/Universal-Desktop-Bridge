//! Pack Win32 INPUT records only. Dispatch, target checks and cleanup stay in Python.
use pyo3::{exceptions::PyValueError, prelude::*, types::PyBytes};
use std::mem::{offset_of, size_of};
use windows_sys::Win32::UI::Input::KeyboardAndMouse::{
    INPUT, INPUT_KEYBOARD, KEYBDINPUT, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, MOUSEINPUT,
};

pub const INPUT_SIZE: usize = size_of::<INPUT>();
const UNION: usize = offset_of!(INPUT, Anonymous);

#[pyfunction]
pub fn unicode_events<'py>(py: Python<'py>, data: &[u8]) -> PyResult<Bound<'py, PyBytes>> {
    if data.is_empty() || data.len() > 64 || !data.len().is_multiple_of(2) {
        return Err(PyValueError::new_err("Expected 1..32 UTF-16 code units"));
    }
    // PyBytes::new_with zeroes the whole array, including padding and unused union fields.
    PyBytes::new_with(py, INPUT_SIZE * data.len(), |out| {
        const SCAN: usize = UNION + offset_of!(KEYBDINPUT, wScan);
        const FLAGS: usize = UNION + offset_of!(KEYBDINPUT, dwFlags);
        let (events, _) = out.as_chunks_mut::<INPUT_SIZE>();
        let (units, _) = data.as_chunks::<2>();
        for (unit, pair) in units.iter().zip(events.as_chunks_mut::<2>().0) {
            for (event, flag) in pair.iter_mut().zip([0, KEYEVENTF_KEYUP]) {
                event[..4].copy_from_slice(&INPUT_KEYBOARD.to_le_bytes());
                event[SCAN..SCAN + 2].copy_from_slice(unit);
                event[FLAGS..FLAGS + 4].copy_from_slice(&(KEYEVENTF_UNICODE | flag).to_le_bytes());
            }
        }
        Ok(())
    })
}

#[pyfunction]
pub fn mouse_events(py: Python<'_>, flags: Vec<(u32, u32)>) -> PyResult<Bound<'_, PyBytes>> {
    if !(1..=4).contains(&flags.len()) {
        return Err(PyValueError::new_err("Expected 1..4 mouse events"));
    }
    PyBytes::new_with(py, INPUT_SIZE * flags.len(), |out| {
        const DATA: usize = UNION + offset_of!(MOUSEINPUT, mouseData);
        const FLAGS: usize = UNION + offset_of!(MOUSEINPUT, dwFlags);
        for (event, (flag, data)) in out.as_chunks_mut::<INPUT_SIZE>().0.iter_mut().zip(flags) {
            event[DATA..DATA + 4].copy_from_slice(&data.to_le_bytes());
            event[FLAGS..FLAGS + 4].copy_from_slice(&flag.to_le_bytes());
        }
        Ok(())
    })
}
