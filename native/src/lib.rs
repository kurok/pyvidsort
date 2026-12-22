#![forbid(unsafe_code)]

use std::collections::VecDeque;

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyList, PyTuple};

const MAX_RECORDS: usize = 64;
const MAX_FRAMES: usize = 16;
const MAX_DISTANCE: u32 = 40;
const EDIT_FRAME_SIZE: usize = 64;
const MAX_EDIT_FRAMES: usize = 256;
const SIGNATURE_SIZE: usize = 18;

type Hit = (usize, usize, u32);
type Match = (usize, Vec<Hit>);

struct Frame {
    time: f64,
    fingerprint: [u64; 4],
}

#[pyclass(module = "pyvidsort_native")]
struct Window {
    previous: VecDeque<Vec<Frame>>,
}

#[pymethods]
impl Window {
    #[new]
    fn new() -> Self {
        Self {
            previous: VecDeque::with_capacity(MAX_RECORDS),
        }
    }

    fn push(
        &mut self,
        keep: usize,
        frames: &Bound<'_, PyList>,
        length: f64,
        tolerance: f64,
        minimum: usize,
    ) -> PyResult<Vec<Match>> {
        if keep > MAX_RECORDS {
            return Err(PyValueError::new_err("keep must be between 0 and 64"));
        }
        if !length.is_finite() || length <= 0.0 {
            return Err(PyValueError::new_err("length must be finite and positive"));
        }
        if !tolerance.is_finite() || tolerance < 0.0 {
            return Err(PyValueError::new_err(
                "tolerance must be finite and nonnegative",
            ));
        }
        if !(1..=MAX_FRAMES).contains(&minimum) {
            return Err(PyValueError::new_err("minimum must be between 1 and 16"));
        }

        let count = frames.len();
        if count > MAX_FRAMES {
            return Err(PyValueError::new_err(
                "frames must contain at most 16 entries",
            ));
        }
        let mut current = Vec::with_capacity(count);
        for index in 0..count {
            let row = frames.get_item(index)?;
            let (time, code): (f64, Bound<'_, PyBytes>) = row.cast::<PyTuple>()?.extract()?;
            // Stream timestamps can be outside the nominal playback interval.
            if !time.is_finite() {
                return Err(PyValueError::new_err("normalized time must be finite"));
            }
            let bytes: &[u8; 32] = code
                .as_bytes()
                .try_into()
                .map_err(|_| PyValueError::new_err("fingerprint must contain 32 bytes"))?;
            let fingerprint = std::array::from_fn(|word| {
                u64::from_be_bytes(std::array::from_fn(|byte| bytes[word * 8 + byte]))
            });
            current.push(Frame { time, fingerprint });
        }

        self.previous
            .drain(..self.previous.len().saturating_sub(keep));
        let mut matches = Vec::new();
        // Indices are relative to the kept records, before the new one is appended.
        for (index, reference) in self.previous.iter().enumerate() {
            if current.len().min(reference.len()) < minimum {
                continue;
            }
            let hits = match_frames(reference, &current, length, tolerance, minimum);
            if hits.len() >= minimum {
                matches.push((index, hits));
            }
        }
        if self.previous.len() == MAX_RECORDS {
            self.previous.pop_front();
        }
        self.previous.push_back(current);
        Ok(matches)
    }
}

fn match_frames(
    reference: &[Frame],
    current: &[Frame],
    length: f64,
    tolerance: f64,
    minimum: usize,
) -> Vec<Hit> {
    let mut hits = Vec::new();
    let mut next = 0;
    for (current_index, frame) in current.iter().enumerate() {
        let possible = (current.len() - current_index).min(reference.len() - next);
        if hits.len() + possible < minimum || possible == 0 {
            break;
        }
        for (previous_index, other) in reference.iter().enumerate().skip(next) {
            if (frame.time - other.time).abs() * length > tolerance {
                continue;
            }
            let distance = frame
                .fingerprint
                .iter()
                .zip(other.fingerprint)
                .map(|(left, right)| (left ^ right).count_ones())
                .sum();
            if distance <= MAX_DISTANCE {
                hits.push((previous_index, current_index, distance));
                next = previous_index + 1;
                break;
            }
        }
    }
    hits
}

fn rounded_average(sum: u16) -> u8 {
    let quotient = sum / EDIT_FRAME_SIZE as u16;
    let remainder = sum % EDIT_FRAME_SIZE as u16;
    let half = EDIT_FRAME_SIZE as u16 / 2;
    (quotient + u16::from(remainder > half || (remainder == half && quotient % 2 == 1))) as u8
}

#[pyfunction]
fn edit_signatures<'py>(
    py: Python<'py>,
    data: &Bound<'_, PyBytes>,
) -> PyResult<Bound<'py, PyBytes>> {
    let data = data.as_bytes();
    let frames = data.chunks_exact(EDIT_FRAME_SIZE);
    if !frames.remainder().is_empty() || frames.len() > MAX_EDIT_FRAMES {
        return Err(PyValueError::new_err(
            "data must contain 0 to 256 complete 64-byte frames",
        ));
    }

    let mut output = Vec::with_capacity(frames.len() * SIGNATURE_SIZE);
    for frame in frames {
        let mean = rounded_average(frame.iter().map(|&pixel| u16::from(pixel)).sum());
        let spread = rounded_average(
            frame
                .iter()
                .map(|&pixel| u16::from(pixel.abs_diff(mean)))
                .sum(),
        );
        let mut bright = 0u64;
        let mut dark = 0u64;
        for &pixel in frame {
            let delta = i16::from(pixel) - i16::from(mean);
            bright = (bright << 1) | u64::from(delta > 5);
            dark = (dark << 1) | u64::from(delta < -5);
        }
        output.extend([mean, spread]);
        output.extend(bright.to_be_bytes());
        output.extend(dark.to_be_bytes());
    }
    Ok(PyBytes::new(py, &output))
}

#[pymodule(gil_used = true)]
fn pyvidsort_native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add("API_VERSION", 1)?;
    module.add_class::<Window>()?;
    module.add_function(wrap_pyfunction!(edit_signatures, module)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use pyo3::types::PyTuple;

    fn frames<'py>(py: Python<'py>, rows: &[(f64, [u8; 32])]) -> Bound<'py, PyList> {
        PyList::new(
            py,
            rows.iter()
                .map(|(time, data)| (*time, PyBytes::new(py, data))),
        )
        .unwrap()
    }

    #[test]
    fn takes_first_eligible_reference_in_order_without_reuse() {
        Python::attach(|py| {
            let mut window = Window::new();
            let zero = [0; 32];
            let mut distance_40 = [0; 32];
            distance_40[..5].fill(255);
            let mut distance_41 = distance_40;
            distance_41[5] = 1;
            let reference = frames(
                py,
                &[
                    (0.0, zero),
                    (0.25, distance_41),
                    (0.25, distance_40),
                    (0.375, zero),
                ],
            );
            let current = frames(py, &[(0.375, zero), (0.375, zero), (0.375, zero)]);
            assert!(window.push(0, &reference, 4.0, 0.5, 1).unwrap().is_empty());
            assert_eq!(
                window.push(1, &current, 4.0, 0.5, 2).unwrap(),
                [(0, vec![(2, 0, 40), (3, 1, 0)])]
            );
        });
    }

    #[test]
    fn hides_pairs_below_the_minimum_and_accepts_empty_frames() {
        Python::attach(|py| {
            let mut window = Window::new();
            let empty = frames(py, &[]);
            let one = frames(py, &[(0.0, [0; 32])]);
            let two = frames(py, &[(0.0, [0; 32]); 2]);
            assert!(window.push(0, &empty, 1.0, 0.0, 1).unwrap().is_empty());
            assert!(window.push(1, &one, 1.0, 0.0, 1).unwrap().is_empty());
            assert!(window.push(2, &two, 1.0, 0.0, 2).unwrap().is_empty());
            assert_eq!(
                window.push(3, &two, 1.0, 0.0, 2).unwrap(),
                [(2, vec![(0, 0, 0), (1, 1, 0)])]
            );
        });
    }

    #[test]
    fn caps_window_and_drops_old_records_when_keep_shrinks() {
        Python::attach(|py| {
            let mut window = Window::new();
            let one = frames(py, &[(0.0, [0; 32])]);
            for index in 0..70 {
                let matches = window.push(64, &one, 1.0, 0.0, 1).unwrap();
                assert!(matches.iter().all(|(_, hits)| hits == &[(0, 0, 0)]));
                assert_eq!(
                    matches
                        .into_iter()
                        .map(|(index, _)| index)
                        .collect::<Vec<_>>(),
                    (0..index.min(64)).collect::<Vec<_>>()
                );
            }
            assert_eq!(
                window.push(2, &one, 1.0, 0.0, 1).unwrap(),
                [(0, vec![(0, 0, 0)]), (1, vec![(0, 0, 0)])]
            );
            assert_eq!(
                window.push(64, &one, 1.0, 0.0, 1).unwrap(),
                [
                    (0, vec![(0, 0, 0)]),
                    (1, vec![(0, 0, 0)]),
                    (2, vec![(0, 0, 0)])
                ]
            );
        });
    }

    #[test]
    fn accepts_finite_negative_times_and_all_sixteen_hits() {
        Python::attach(|py| {
            let mut window = Window::new();
            let reference = frames(py, &[(-0.125, [0; 32]); 16]);
            let current = frames(py, &[(0.0, [0; 32]); 16]);
            window.push(0, &reference, 4.0, 0.5, 16).unwrap();
            let expected = (0..16).map(|index| (index, index, 0)).collect();
            assert_eq!(
                window.push(1, &current, 4.0, 0.5, 16).unwrap(),
                [(0, expected)]
            );
        });
    }

    #[test]
    fn rejects_invalid_window_inputs_without_mutating_the_window() {
        Python::attach(|py| {
            let mut window = Window::new();
            let one = frames(py, &[(0.0, [0; 32])]);
            window.push(0, &one, 1.0, 0.0, 1).unwrap();
            let too_many = frames(py, &[(0.0, [0; 32]); 17]);
            let nan_time = frames(py, &[(f64::NAN, [0; 32])]);
            let short_hash = PyList::new(py, [(0.0, PyBytes::new(py, &[0; 31]))]).unwrap();
            let long_tuple = PyTuple::new(py, [0, 1, 2]).unwrap();
            let bad_frame = PyList::new(py, [long_tuple]).unwrap();
            for (keep, input, length, tolerance, minimum) in [
                (65, &one, 1.0, 0.0, 1),
                (0, &one, 0.0, 0.0, 1),
                (0, &one, f64::INFINITY, 0.0, 1),
                (0, &one, 1.0, f64::NAN, 1),
                (0, &one, 1.0, -1.0, 1),
                (0, &one, 1.0, 0.0, 0),
                (0, &one, 1.0, 0.0, 17),
                (0, &too_many, 1.0, 0.0, 1),
                (0, &nan_time, 1.0, 0.0, 1),
                (0, &short_hash, 1.0, 0.0, 1),
                (0, &bad_frame, 1.0, 0.0, 1),
            ] {
                assert!(window
                    .push(keep, input, length, tolerance, minimum)
                    .is_err());
            }
            assert_eq!(
                window.push(1, &one, 1.0, 0.0, 1).unwrap(),
                [(0, vec![(0, 0, 0)])]
            );
            assert_eq!(
                window.push(1, &one, 1.0, 0.0, 1).unwrap(),
                [(0, vec![(0, 0, 0)])]
            );
        });
    }

    #[test]
    fn matches_python_signature_rounding_and_big_endian_masks() {
        Python::attach(|py| {
            let mut data = [0; 64 * 4];
            data[..32].fill(1); // Python mean 0, spread 0 (both round from 0.5).
            data[64..96].fill(1);
            data[96..128].fill(2); // Python mean 2, spread 0.
            data[128..192].fill(100);
            data[128] = 132;
            data[129] = 4;
            data[130] = 94;
            data[131] = 104;
            data[132] = 105;
            data[133] = 106;
            data[191] = 1; // Python mean 98, spread 6.
            data[192..208].fill(97);
            data[208..224].fill(103);
            data[224..].fill(100); // Python spread 2 (rounds from 1.5).
            let output = edit_signatures(py, &PyBytes::new(py, &data)).unwrap();
            assert_eq!(
                output.as_bytes(),
                [
                    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2, 0, 0, 0, 0, 0, 0, 0,
                    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 98, 6, 156, 0, 0, 0, 0, 0, 0, 0, 64, 0, 0, 0, 0,
                    0, 0, 1, 100, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
                ],
            );
        });
    }

    #[test]
    fn rejects_partial_and_over_capacity_edit_blocks() {
        Python::attach(|py| {
            let run = |data: &[u8]| edit_signatures(py, &PyBytes::new(py, data));
            assert!(run(&[]).unwrap().as_bytes().is_empty());
            assert_eq!(run(&[0; 64 * 256]).unwrap().as_bytes().len(), 18 * 256);
            assert!(run(&[0; 63]).is_err());
            assert!(run(&[0; 64 * 257]).is_err());
        });
    }
}
