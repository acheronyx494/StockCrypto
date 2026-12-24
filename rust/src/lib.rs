use numpy::{IntoPyArray, PyArray1, PyReadonlyArray1};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

const LENGTH_MISMATCH: &str = "History dates and closing prices must have the same length.";

/// Normalize provider history from contiguous slices.
///
/// Rows with invalid closes are dropped, invalid volumes become NaN, unsorted
/// input is ordered by timestamp while preserving provider order for duplicate
/// dates, and the last provider row wins for each timestamp.
fn normalize_core(
    dates: &[i64],
    closes: &[f64],
    volumes: &[f64],
) -> Result<(Vec<i64>, Vec<f64>, Vec<f64>), &'static str> {
    if dates.len() != closes.len() {
        return Err(LENGTH_MISMATCH);
    }

    let len = closes.len();
    let has_aligned_volumes = volumes.len() == len;
    let volume_at = |position: usize| -> f64 {
        if !has_aligned_volumes {
            return f64::NAN;
        }
        let value = volumes[position];
        if value.is_finite() && value >= 0.0 {
            value
        } else {
            f64::NAN
        }
    };

    // Providers normally return chronologically sorted history. Skip the row
    // allocation and sort entirely in that common case.
    let sorted = dates.windows(2).all(|pair| pair[0] <= pair[1]);
    if sorted {
        let mut dates_out = Vec::with_capacity(len);
        let mut closes_out = Vec::with_capacity(len);
        let mut volumes_out = Vec::with_capacity(len);
        for position in 0..len {
            let close = closes[position];
            // Stock and spot-crypto prices must be positive.
            if !close.is_finite() || close <= 0.0 {
                continue;
            }
            let volume = volume_at(position);
            let date = dates[position];
            if dates_out.last().copied() == Some(date) {
                let last = closes_out.len() - 1;
                closes_out[last] = close;
                volumes_out[last] = volume;
            } else {
                dates_out.push(date);
                closes_out.push(close);
                volumes_out.push(volume);
            }
        }
        return Ok((dates_out, closes_out, volumes_out));
    }

    // Sort compact row indices by timestamp instead of moving full rows. The
    // sort only keys on the date; within a duplicate-date group we scan for
    // the highest original position, which is the provider's last row.
    let mut order: Vec<usize> = Vec::with_capacity(len);
    for position in 0..len {
        let close = closes[position];
        if close.is_finite() && close > 0.0 {
            order.push(position);
        }
    }
    order.sort_unstable_by_key(|&position| dates[position]);

    let mut dates_out: Vec<i64> = Vec::with_capacity(order.len());
    let mut closes_out: Vec<f64> = Vec::with_capacity(order.len());
    let mut volumes_out: Vec<f64> = Vec::with_capacity(order.len());

    let mut cursor = 0;
    while cursor < order.len() {
        let date = dates[order[cursor]];
        let mut winner = order[cursor];
        cursor += 1;
        while cursor < order.len() && dates[order[cursor]] == date {
            let position = order[cursor];
            if position > winner {
                winner = position;
            }
            cursor += 1;
        }
        dates_out.push(date);
        closes_out.push(closes[winner]);
        volumes_out.push(volume_at(winner));
    }

    Ok((dates_out, closes_out, volumes_out))
}

type NormalizedArrays<'py> = (
    Bound<'py, PyArray1<i64>>,
    Bound<'py, PyArray1<f64>>,
    Bound<'py, PyArray1<f64>>,
);

#[pyfunction]
fn normalize_history<'py>(
    py: Python<'py>,
    dates: &Bound<'py, PyAny>,
    closes: &Bound<'py, PyAny>,
    volumes: &Bound<'py, PyAny>,
) -> PyResult<NormalizedArrays<'py>> {
    // The fast path borrows contiguous NumPy arrays without copying. Lists are
    // still accepted for compatibility with older direct callers.
    let dates_array = dates.extract::<PyReadonlyArray1<'py, i64>>();
    let closes_array = closes.extract::<PyReadonlyArray1<'py, f64>>();
    let volumes_array = volumes.extract::<PyReadonlyArray1<'py, f64>>();

    let normalized = if let (Ok(dates_ref), Ok(closes_ref), Ok(volumes_ref)) =
        (&dates_array, &closes_array, &volumes_array)
    {
        match (
            dates_ref.as_slice(),
            closes_ref.as_slice(),
            volumes_ref.as_slice(),
        ) {
            (Ok(dates_slice), Ok(closes_slice), Ok(volumes_slice)) => {
                normalize_core(dates_slice, closes_slice, volumes_slice)
            }
            _ => {
                // Strided views: copy through contiguous buffers so callers do
                // not have to remember to call np.ascontiguousarray.
                let dates_vec: Vec<i64> = dates_ref.as_array().iter().copied().collect();
                let closes_vec: Vec<f64> = closes_ref.as_array().iter().copied().collect();
                let volumes_vec: Vec<f64> = volumes_ref.as_array().iter().copied().collect();
                normalize_core(&dates_vec, &closes_vec, &volumes_vec)
            }
        }
    } else {
        let dates_vec: Vec<i64> = dates.extract()?;
        let closes_vec: Vec<f64> = closes.extract()?;
        let volumes_vec: Vec<f64> = volumes.extract()?;
        normalize_core(&dates_vec, &closes_vec, &volumes_vec)
    }
    .map_err(|message| PyValueError::new_err(message))?;

    let (dates_out, closes_out, volumes_out) = normalized;
    Ok((
        dates_out.into_pyarray(py),
        closes_out.into_pyarray(py),
        volumes_out.into_pyarray(py),
    ))
}

#[pymodule]
fn _rust(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(normalize_history, module)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::normalize_core;

    #[test]
    fn sorts_unsorted_rows_and_last_valid_duplicate_wins() {
        let (dates, closes, volumes) = normalize_core(
            &[20, 10, 20, 30, 40, 50],
            &[2.0, 1.0, 3.0, 0.0, -4.0, f64::NAN],
            &[200.0, 100.0, 300.0, 400.0, 500.0, 600.0],
        )
        .expect("valid lengths");
        assert_eq!(dates, vec![10, 20]);
        assert_eq!(closes, vec![1.0, 3.0]);
        assert_eq!(volumes, vec![100.0, 300.0]);
    }

    #[test]
    fn sorted_fast_path_matches_unsorted_semantics() {
        let (dates, closes, volumes) = normalize_core(
            &[10, 20, 20, 30, 40],
            &[1.0, 2.0, 3.0, 0.0, 4.0],
            &[100.0, 200.0, 300.0, 400.0, -1.0],
        )
        .expect("valid lengths");
        assert_eq!(dates, vec![10, 20, 40]);
        assert_eq!(closes, vec![1.0, 3.0, 4.0]);
        assert_eq!(volumes[0], 100.0);
        assert_eq!(volumes[1], 300.0);
        assert!(volumes[2].is_nan());

        let (dates_u, closes_u, volumes_u) = normalize_core(
            &[20, 10, 20, 30, 40],
            &[2.0, 1.0, 3.0, 0.0, 4.0],
            &[200.0, 100.0, 300.0, 400.0, -1.0],
        )
        .expect("valid lengths");
        assert_eq!(dates_u, dates);
        assert_eq!(closes_u, closes);
        assert_eq!(volumes_u[0], volumes[0]);
        assert_eq!(volumes_u[1], volumes[1]);
        assert!(volumes_u[2].is_nan());
    }

    #[test]
    fn duplicate_date_ignores_invalid_later_row() {
        let (dates, closes, volumes) = normalize_core(
            &[10, 20, 20],
            &[1.0, 2.0, f64::NAN],
            &[100.0, 200.0, 300.0],
        )
        .expect("valid lengths");
        assert_eq!(dates, vec![10, 20]);
        assert_eq!(closes, vec![1.0, 2.0]);
        assert_eq!(volumes, vec![100.0, 200.0]);
    }

    #[test]
    fn mismatched_volume_length_marks_every_volume_missing() {
        let (dates, closes, volumes) =
            normalize_core(&[1, 2, 3], &[10.0, 11.0, 12.0], &[100.0]).expect("valid lengths");
        assert_eq!(dates, vec![1, 2, 3]);
        assert_eq!(closes, vec![10.0, 11.0, 12.0]);
        assert!(volumes.iter().all(|value| value.is_nan()));
    }

    #[test]
    fn invalid_volume_is_missing_but_zero_volume_is_valid() {
        let (_, _, volumes) = normalize_core(
            &[1, 2, 3, 4],
            &[10.0, 11.0, 12.0, 13.0],
            &[0.0, -1.0, f64::INFINITY, f64::NAN],
        )
        .expect("valid lengths");
        assert_eq!(volumes[0], 0.0);
        assert!(volumes[1].is_nan());
        assert!(volumes[2].is_nan());
        assert!(volumes[3].is_nan());
    }

    #[test]
    fn rejects_mismatched_date_and_close_lengths() {
        assert!(!normalize_core(&[1, 2], &[10.0], &[]).is_ok());
    }

    #[test]
    fn unsorted_duplicate_groups_keep_highest_valid_position() {
        let (dates, closes, volumes) = normalize_core(
            &[20, 10, 20, 20, 5],
            &[2.0, 1.0, 99.0, f64::NAN, 3.0],
            &[200.0, 100.0, 999.0, 400.0, 300.0],
        )
        .expect("valid lengths");
        assert_eq!(dates, vec![5, 10, 20]);
        assert_eq!(closes, vec![3.0, 1.0, 99.0]);
        assert_eq!(volumes, vec![300.0, 100.0, 999.0]);
    }

    #[test]
    fn accepts_empty_history() {
        let (dates, closes, volumes) = normalize_core(&[], &[], &[]).expect("empty input");
        assert!(dates.is_empty());
        assert!(closes.is_empty());
        assert!(volumes.is_empty());
    }
}
