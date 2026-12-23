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

    // Include the original position in the key so duplicate timestamps retain
    // provider order; the later provider row then wins during deduplication.
    rows.sort_by_key(|row| (row.0, row.1));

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
