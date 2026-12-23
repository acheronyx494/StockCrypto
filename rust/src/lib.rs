use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

#[pyfunction]
fn normalize_history(
    dates: Vec<i64>,
    closes: Vec<f64>,
    volumes: Vec<f64>,
) -> PyResult<(Vec<i64>, Vec<f64>, Vec<f64>)> {
    if dates.len() != closes.len() {
        return Err(PyValueError::new_err(
            "History dates and closing prices must have the same length.",
        ));
    }

    let has_aligned_volumes = volumes.len() == closes.len();
    let mut rows: Vec<(i64, usize, f64, f64)> = Vec::with_capacity(closes.len());

    for (position, (date, close)) in dates.into_iter().zip(closes.into_iter()).enumerate() {
        // Stock and spot-crypto prices must be positive.
        if !close.is_finite() || close <= 0.0 {
            continue;
        }

        let volume = if has_aligned_volumes {
            let value = volumes[position];
            if value.is_finite() && value >= 0.0 { value } else { f64::NAN }
        } else {
            f64::NAN
        };

        rows.push((date, position, close, volume));
    }

    // The original position is part of the key, so every key is unique.
    // An unstable sort is therefore deterministic while avoiding stable-sort
    // bookkeeping. The position tie-breaker preserves provider order for
    // duplicate timestamps, allowing the last provider row to win below.
    rows.sort_unstable_by_key(|row| (row.0, row.1));

    let mut dates_out: Vec<i64> = Vec::with_capacity(rows.len());
    let mut closes_out: Vec<f64> = Vec::with_capacity(rows.len());
    let mut volumes_out: Vec<f64> = Vec::with_capacity(rows.len());

    for (date, _position, close, volume) in rows {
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

    Ok((dates_out, closes_out, volumes_out))
}

#[pymodule]
fn _rust(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(normalize_history, module)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::normalize_history;

    #[test]
    fn sorts_rows_and_keeps_last_provider_row_for_duplicate_dates() {
        let (dates, closes, volumes) = normalize_history(
            vec![20, 10, 20, 30, 40, 50],
            vec![2.0, 1.0, 3.0, 0.0, -4.0, f64::NAN],
            vec![200.0, 100.0, 300.0, 400.0, 500.0, 600.0],
        )
        .expect("valid date/close lengths");

        assert_eq!(dates, vec![10, 20]);
        assert_eq!(closes, vec![1.0, 3.0]);
        assert_eq!(volumes, vec![100.0, 300.0]);
    }

    #[test]
    fn mismatched_volume_length_marks_every_volume_missing() {
        let (dates, closes, volumes) = normalize_history(
            vec![1, 2, 3],
            vec![10.0, 11.0, 12.0],
            vec![100.0],
        )
        .expect("valid date/close lengths");

        assert_eq!(dates, vec![1, 2, 3]);
        assert_eq!(closes, vec![10.0, 11.0, 12.0]);
        assert!(volumes.iter().all(|value| value.is_nan()));
    }

    #[test]
    fn invalid_volume_is_missing_but_zero_volume_is_valid() {
        let (_, _, volumes) = normalize_history(
            vec![1, 2, 3, 4],
            vec![10.0, 11.0, 12.0, 13.0],
            vec![0.0, -1.0, f64::INFINITY, f64::NAN],
        )
        .expect("valid date/close lengths");

        assert_eq!(volumes[0], 0.0);
        assert!(volumes[1].is_nan());
        assert!(volumes[2].is_nan());
        assert!(volumes[3].is_nan());
    }

    #[test]
    fn rejects_mismatched_date_and_close_lengths() {
        let result = normalize_history(vec![1, 2], vec![10.0], vec![]);
        assert!(result.is_err());
    }

    #[test]
    fn accepts_empty_history() {
        let (dates, closes, volumes) =
            normalize_history(vec![], vec![], vec![]).expect("empty input is valid");
        assert!(dates.is_empty());
        assert!(closes.is_empty());
        assert!(volumes.is_empty());
    }
}
