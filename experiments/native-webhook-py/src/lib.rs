use pyo3::{prelude::*, types::PyBytes};
use std::{collections::hash_map::RandomState, sync::OnceLock};

#[path = "../../native-webhook/src/parser.rs"]
mod parser;

/// Return the native value, deferring inputs outside the fast path to Python.
#[pyfunction]
fn extract(wire: &Bound<'_, PyBytes>) -> Option<String> {
    let wire = wire.as_bytes();
    // Here LF belongs to the input rather than the process protocol.
    if wire.len() > parser::MAX_INPUT {
        return None;
    }
    static HASHER: OnceLock<RandomState> = OnceLock::new();
    let response = parser::extract(wire, HASHER.get_or_init(RandomState::new))?;
    serde_json::from_slice(&response).ok()
}

#[pymodule]
fn distill_webhook_native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(extract, module)?)
}
