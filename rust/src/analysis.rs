//! Estruturas de dados espelhando os contratos Python do CodeMap.
//!
//! `serde` serializa estas structs diretamente para JSON, que o analisador
//! Python (`codemap/analyzer.py`) reconstrói nos dataclasses `FileAnalysis`,
//! `ClassInfo`, `FunctionInfo` e `ImportInfo` — mantendo o contrato intacto.

use std::path::PathBuf;

use serde::{Deserialize, Serialize};

/// Assinatura de função/método (equivale a `FunctionInfo`).
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FunctionInfo {
    pub name: String,
    pub parameters: Vec<String>,
    pub line_start: usize,
    pub line_end: usize,
}

/// Classe/struct/interface/trait (equivale a `ClassInfo`).
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ClassInfo {
    pub name: String,
    pub methods: Vec<FunctionInfo>,
    pub line_start: usize,
    pub line_end: usize,
}

/// Import (equivale a `ImportInfo`).
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ImportInfo {
    pub module: String,
    pub names: Vec<String>,
    pub level: usize,
    pub line: usize,
}

/// Resultado da análise de um arquivo (equivale a `FileAnalysis`).
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FileAnalysis {
    /// Caminho relativo à raiz do projeto (serializado como string POSIX).
    pub path: PathBuf,
    pub language: String,
    pub imports: Vec<ImportInfo>,
    pub classes: Vec<ClassInfo>,
    pub functions: Vec<FunctionInfo>,
    pub calls: Vec<String>,
    pub error: Option<String>,
}

impl FileAnalysis {
    /// Cria uma análise só com erro (arquivo ilegível/inanalisável).
    pub fn error_only(path: PathBuf, error: String) -> Self {
        FileAnalysis {
            path,
            language: String::new(),
            imports: Vec::new(),
            classes: Vec::new(),
            functions: Vec::new(),
            calls: Vec::new(),
            error: Some(error),
        }
    }
}

/// Aresta resolvida do grafo de dependências.
#[derive(Debug, Clone, Serialize)]
pub struct Edge {
    pub from: String, // caminho relativo do importador
    pub to: String,   // caminho relativo do importado
}

/// Nó do grafo com métricas de criticidade.
#[derive(Debug, Clone, Serialize)]
pub struct GraphNode {
    pub path: String,
    pub imports_from: Vec<String>,
    pub imported_by: Vec<String>,
    pub transitive_dependents: usize,
    pub criticality_score: f64,
}

/// Grafo serializável para o Python (`DependencyGraph`).
#[derive(Debug, Clone, Serialize)]
pub struct GraphData {
    pub nodes: Vec<GraphNode>,
    pub edges: Vec<Edge>,
}
