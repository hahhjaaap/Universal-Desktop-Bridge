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

// Signed virtual keys: positive presses, negative releases. VK_LBUTTON,
// VK_RBUTTON and VK_MBUTTON are encoded as mouse records, never as keys.
fn packet<'py>(py: Python<'py>, codes: &[i16], dx: i32, dy: i32) -> PyResult<Bound<'py, PyBytes>> {
    use windows_sys::Win32::UI::Input::KeyboardAndMouse::{
        KEYEVENTF_EXTENDEDKEY, KEYEVENTF_SCANCODE, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP,
        MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP, MOUSEEVENTF_MOVE, MOUSEEVENTF_RIGHTDOWN,
        MOUSEEVENTF_RIGHTUP,
    };
    const FLAGS: usize = UNION + offset_of!(MOUSEINPUT, dwFlags);
    let count = codes.len() + usize::from(dx != 0 || dy != 0);
    PyBytes::new_with(py, INPUT_SIZE * count, |out| {
        if codes.is_empty() && count == 1 {
            out[UNION..UNION + 4].copy_from_slice(&dx.to_le_bytes());
            out[UNION + 4..UNION + 8].copy_from_slice(&dy.to_le_bytes());
            out[FLAGS..FLAGS + 4].copy_from_slice(&MOUSEEVENTF_MOVE.to_le_bytes());
        }
        for (event, &code) in out.as_chunks_mut::<INPUT_SIZE>().0.iter_mut().zip(codes) {
            let flag = match code {
                1 => MOUSEEVENTF_LEFTDOWN,
                -1 => MOUSEEVENTF_LEFTUP,
                2 => MOUSEEVENTF_RIGHTDOWN,
                -2 => MOUSEEVENTF_RIGHTUP,
                4 => MOUSEEVENTF_MIDDLEDOWN,
                -4 => MOUSEEVENTF_MIDDLEUP,
                _ => {
                    const KEY_FLAGS: usize = UNION + offset_of!(KEYBDINPUT, dwFlags);
                    // The low byte retains the approved VK for ownership checks.
                    let vk = code.unsigned_abs() & 255;
                    let scan = code.unsigned_abs() >> 8;
                    let mut flags = if code < 0 { KEYEVENTF_KEYUP } else { 0 };
                    if (33..=46).contains(&vk) {
                        flags |= KEYEVENTF_EXTENDEDKEY;
                    }
                    event[..4].copy_from_slice(&INPUT_KEYBOARD.to_le_bytes());
                    if scan != 0 {
                        flags |= KEYEVENTF_SCANCODE;
                        event[UNION + 2..UNION + 4].copy_from_slice(&scan.to_le_bytes());
                    } else {
                        event[UNION..UNION + 2].copy_from_slice(&vk.to_le_bytes());
                    }
                    event[KEY_FLAGS..KEY_FLAGS + 4].copy_from_slice(&flags.to_le_bytes());
                    continue;
                }
            };
            event[FLAGS..FLAGS + 4].copy_from_slice(&flag.to_le_bytes());
        }
        Ok(())
    })
}

type Step = (Vec<i16>, i32, i32, u32, bool);

/// Timing and interpolation only. The Python callback owns policy and dispatch.
/// Empty packets are checkpoints so long holds can be interrupted.
#[pyfunction]
pub fn run_timeline(py: Python<'_>, steps: Vec<Step>, emit: &Bound<'_, PyAny>) -> PyResult<()> {
    use std::time::{Duration, Instant};
    if steps.is_empty()
        || steps.len() > 12
        || steps.iter().map(|s| u64::from(s.3)).sum::<u64>() > 5000
        || steps.iter().any(|(codes, x, y, ms, hold)| {
            let drag = *hold && matches!(codes.as_slice(), [1 | 2 | 4]) && (*x != 0 || *y != 0);
            codes.len() > 5
                || codes
                    .iter()
                    .any(|c| c.unsigned_abs() > 32767 || c.unsigned_abs() & 255 == 0)
                || x.unsigned_abs() > 4096
                || y.unsigned_abs() > 4096
                || (drag && *ms < 40)
                || (!drag && !codes.is_empty() && (*x != 0 || *y != 0 || (!hold && *ms != 0)))
                || (*hold && (*ms == 0 || codes.is_empty() || codes.iter().any(|&c| c < 0)))
        })
    {
        return Err(PyValueError::new_err("Invalid bounded input timeline"));
    }
    let mut clock = Instant::now();
    for (i, (mut codes, dx, dy, ms, hold)) in steps.into_iter().enumerate() {
        let dispatch = |codes: &[i16], x, y, done: bool| -> PyResult<()> {
            emit.call1((i, codes, x, y, packet(py, codes, x, y)?, done))?;
            Ok(())
        };
        if !codes.is_empty() {
            dispatch(&codes, 0, 0, !hold)?;
            if !hold {
                clock = Instant::now();
                continue;
            }
            codes.reverse();
            for c in &mut codes {
                *c = -*c;
            }
        }
        // Use one absolute clock for consecutive movements. Re-anchor at
        // an acknowledged down so policy latency cannot shorten a hold.
        let moving = dx != 0 || dy != 0;
        let drag = hold && moving;
        if hold || !moving {
            clock = Instant::now();
        }
        let start = clock;
        clock += Duration::from_millis(ms.into());
        let interval = if moving { 6 } else { 5 };
        let ticks = ms.div_ceil(interval).max(1);
        let mut last = (0, 0);
        let mut tick = 1;
        while tick <= ticks {
            let due = start
                + Duration::from_micros(u64::from(ms) * 1000 * u64::from(tick) / u64::from(ticks));
            if let Some(delay) = due.checked_duration_since(Instant::now()) {
                py.detach(|| std::thread::sleep(delay));
            }
            // Coalesce overdue movement instead of bursting stale deltas.
            if ms > 0 {
                let elapsed = start.elapsed().as_micros().min(u128::from(ms) * 1000);
                tick = tick.max((elapsed * u128::from(ticks) / (u128::from(ms) * 1000)) as u32);
            }
            // A drag settles on the source and destination for two ticks
            // each. Deliver the exact endpoint before a separate button up,
            // even when overdue ticks were coalesced.
            let (at, span) = if drag {
                (tick.saturating_sub(2).min(ticks - 4), ticks - 4)
            } else {
                (tick, ticks)
            };
            let next = (dx * at as i32 / span as i32, dy * at as i32 / span as i32);
            let done = tick == ticks;
            let (x, y) = (next.0 - last.0, next.1 - last.1);
            if done && drag && (x != 0 || y != 0) {
                dispatch(&[], x, y, false)?;
                dispatch(&codes, 0, 0, true)?;
            } else {
                dispatch(if done { &codes } else { &[] }, x, y, done)?;
            }
            last = next;
            tick += 1;
        }
    }
    Ok(())
}
