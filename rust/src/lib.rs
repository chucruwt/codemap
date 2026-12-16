//! Bindings PyO3 do motor nativo do CodeMap.
//!
//! Expõe duas funções Python dentro do pacote `codemap._codemap_core`:
//!
//! - `scan(path)` -> JSON com a lista de análises por arquivo (multi-linguagem).
//! - `build_graph(analyses_json)` -> JSON com nós, arestas e criticidade.
//!
//! O retorno é JSON (via `serde_json`) para manter a ponte Rust<->Python
//! simples: `codemap/analyzer.py` reconstrói os dataclasses e `codemap/graph.py`
//! reaproveita exatamente a lógica atual.

mod analysis;
mod graph;
mod parser;

use std::path::Path;

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyModule;

use analysis::FileAnalysis;

/// Resultado serializável da varredura.
#[derive(serde::Serialize)]
struct ScanOutput {
    analyses: Vec<FileAnalysis>,
}

/// Varre `path` recursivamente e devolve as análises em JSON.
#[pyfunction]
fn scan(path: &str) -> PyResult<String> {
    let root = Path::new(path);
    if !root.is_dir() {
        return Err(PyValueError::new_err(format!(
            "O caminho {path} não é um diretório válido."
        )));
    }

    let result = parser::scan_directory(root);
    let output = ScanOutput {
        analyses: result.analyses,
    };
    serde_json::to_string(&output)
        .map_err(|e| PyValueError::new_err(format!("Falha ao serializar scan: {e}")))
}

/// Reconstrói as análises a partir do JSON para calcular o grafo.
fn deserialize_analyses(json: &str) -> PyResult<Vec<FileAnalysis>> {
    #[derive(serde::Deserialize)]
    struct ScanInput {
        analyses: Vec<FileAnalysis>,
    }
    serde_json::from_str::<ScanInput>(json)
        .map(|s| s.analyses)
        .map_err(|e| PyValueError::new_err(format!("JSON de análises inválido: {e}")))
}

/// Constrói o grafo de dependências (nós, arestas e criticidade) em JSON.
#[pyfunction]
fn build_graph(analyses_json: &str) -> PyResult<String> {
    let analyses = deserialize_analyses(analyses_json)?;
    let graph = graph::build_graph(&analyses);
    serde_json::to_string(&graph)
        .map_err(|e| PyValueError::new_err(format!("Falha ao serializar grafo: {e}")))
}

/// Descobre a linguagem de um caminho (extensão) — utilitário para o Python.
#[pyfunction]
fn detect_language(path: &str) -> Option<String> {
    parser::Lang::from_path(Path::new(path)).map(|l| l.name().to_string())
}

/// Registra as funções no módulo `codemap._codemap_core`.
#[pymodule]
fn _codemap_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(scan, m)?)?;
    m.add_function(wrap_pyfunction!(build_graph, m)?)?;
    m.add_function(wrap_pyfunction!(detect_language, m)?)?;
    m.add("__version__", "2.0.0")?;
    Ok(())
}
