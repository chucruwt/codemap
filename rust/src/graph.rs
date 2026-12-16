//! Construção do grafo de dependências e cálculo de criticidade.
//!
//! Replica **exatamente** a semântica do `codemap/graph.py` original:
//!
//! - `_resolve_import_targets`: resolve imports internos (relativos e absolutos)
//!   contra o conjunto de caminhos conhecidos do projeto.
//! - `criticality_score = round(diretos + 0.5 * indiretos, 2)`.
//! - `transitive_dependents` = tamanho do fecho transitivo em `imported_by`.
//!
//! A resolução é estendida para as demais linguagens: Python mantém a lógica
//! de módulos/`__init__.py`; as outras usam casamento por caminho relativo
//! normalizado (sem extensão) e por sufixo de módulo.

use std::collections::{HashMap, HashSet, VecDeque};
use std::path::{Path, PathBuf};

use crate::analysis::{ClassInfo, Edge, FileAnalysis, FunctionInfo, GraphData, GraphNode, ImportInfo};

/// Extensões de código-fonte reconhecidas em geral.
const EXT_KNOWN: &[&str] = &[
    "py", "pyi", "js", "jsx", "mjs", "cjs", "ts", "tsx", "rs", "go", "java", "c", "h", "cpp",
    "cc", "hpp", "hh", "hxx",
];

/// Extensões de C/C++ (usadas para tratar `#include "arquivo.h"`).
const C_SOURCE_EXTS: &[&str] = &["c", "h", "cpp", "cc", "hpp", "hh", "hxx"];

/// Constrói o grafo de dependências e as métricas, pronto para serialização.
pub fn build_graph(analyses: &[FileAnalysis]) -> GraphData {
    let paths: HashSet<PathBuf> = analyses.iter().map(|a| a.path.clone()).collect();

    let mut imports_from: HashMap<PathBuf, HashSet<PathBuf>> = HashMap::new();
    let mut imported_by: HashMap<PathBuf, HashSet<PathBuf>> = HashMap::new();
    for a in analyses {
        imports_from.entry(a.path.clone()).or_default();
        imported_by.entry(a.path.clone()).or_default();
    }

    let mut edges: Vec<Edge> = Vec::new();
    let mut seen_edges: HashSet<(PathBuf, PathBuf)> = HashSet::new();

    let lang_of: HashMap<PathBuf, String> = analyses
        .iter()
        .map(|a| (a.path.clone(), a.language.clone()))
        .collect();

    for analysis in analyses {
        let importer = &analysis.path;
        let importer_lang = analysis.language.as_str();
        for imp in &analysis.imports {
            let targets = resolve_import_targets(importer, imp, &paths, importer_lang, &lang_of);
            for target in targets {
                if &target != importer && paths.contains(&target) {
                    if seen_edges.insert((importer.clone(), target.clone())) {
                        edges.push(Edge {
                            from: to_posix(importer),
                            to: to_posix(&target),
                        });
                    }
                    imports_from
                        .entry(importer.clone())
                        .or_default()
                        .insert(target.clone());
                    imported_by.entry(target).or_default().insert(importer.clone());
                }
            }
        }
    }

    // Cálculo de dependentes transitivos e criticidade (idêntico ao Python).
    let mut nodes: Vec<GraphNode> = Vec::with_capacity(analyses.len());
    for analysis in analyses {
        let path = &analysis.path;
        let deps = imported_by.get(path).cloned().unwrap_or_default();

        let mut visited: HashSet<PathBuf> = deps.iter().cloned().collect();
        let mut queue: VecDeque<PathBuf> = deps.iter().cloned().collect();
        while let Some(current) = queue.pop_front() {
            if let Some(next) = imported_by.get(&current) {
                for dep in next {
                    if visited.insert(dep.clone()) {
                        queue.push_back(dep.clone());
                    }
                }
            }
        }

        let diretos = deps.len();
        let indiretos = visited.len().saturating_sub(diretos);
        let score = round2(diretos as f64 + 0.5 * indiretos as f64);

        let mut from: Vec<String> = imports_from
            .get(path)
            .map(|s| s.iter().map(|p| to_posix(p)).collect())
            .unwrap_or_default();
        from.sort();
        let mut by: Vec<String> = deps.iter().map(|p| to_posix(p)).collect();
        by.sort();

        nodes.push(GraphNode {
            path: to_posix(path),
            imports_from: from,
            imported_by: by,
            transitive_dependents: visited.len(),
            criticality_score: score,
        });
    }

    nodes.sort_by(|a, b| a.path.cmp(&b.path));
    edges.sort_by(|a, b| (a.from.clone(), a.to.clone()).cmp(&(b.from.clone(), b.to.clone())));

    GraphData { nodes, edges }
}

/// Resolve um import interno para o conjunto de caminhos-alvo existentes.
///
/// Reproduz a lógica de `codemap/graph.py::_resolve_import_targets` para Python
/// e adiciona as estratégias equivalentes para as demais linguagens.
pub fn resolve_import_targets(
    importer: &Path,
    imp: &ImportInfo,
    existing: &HashSet<PathBuf>,
    importer_lang: &str,
    lang_of: &HashMap<PathBuf, String>,
) -> HashSet<PathBuf> {
    let mut targets: HashSet<PathBuf> = HashSet::new();

    if imp.level > 0 {
        // Import relativo (Python): sobe `level` diretórios.
        let mut base_dir = importer.to_path_buf();
        for _ in 0..imp.level {
            base_dir.pop();
        }

        if !imp.module.is_empty() {
            let mut target_dir = base_dir.clone();
            for part in imp.module.split('.') {
                if !part.is_empty() {
                    target_dir.push(part);
                }
            }
            add_py_candidates(&target_dir, &mut targets, existing);
            for name in &imp.names {
                if name == "*" {
                    continue;
                }
                let name_path = target_dir.join(format!("{name}.py"));
                if existing.contains(&name_path) {
                    targets.insert(name_path);
                }
            }
        } else {
            for name in &imp.names {
                if name == "*" {
                    continue;
                }
                let name_path = base_dir.join(format!("{name}.py"));
                if existing.contains(&name_path) {
                    targets.insert(name_path);
                }
                let init_path = base_dir.join(name).join("__init__.py");
                if existing.contains(&init_path) {
                    targets.insert(init_path);
                }
            }
        }
        return targets;
    }

    // Import absoluto / multi-linguagem.
    resolve_absolute(importer, imp, existing, &mut targets, importer_lang, lang_of);
    targets
}

/// Resolução de imports absolutos (raiz do projeto) e imports de outras línguas.
fn resolve_absolute(
    importer: &Path,
    imp: &ImportInfo,
    existing: &HashSet<PathBuf>,
    targets: &mut HashSet<PathBuf>,
    importer_lang: &str,
    lang_of: &HashMap<PathBuf, String>,
) {
    let module = imp.module.trim();
    if module.is_empty() {
        return;
    }

    // Python: curinga `a.b.c` como arquivo/pacote a partir da raiz do projeto.
    let py_parts: Vec<&str> = module.split('.').filter(|p| !p.is_empty()).collect();
    if !py_parts.is_empty() {
        let mut curr = PathBuf::new();
        for part in &py_parts {
            curr.push(part);
        }
        add_py_candidates(&curr, targets, existing);

        if py_parts.len() > 1 {
            let parent: PathBuf = py_parts[..py_parts.len() - 1].iter().collect();
            let sub = py_parts[py_parts.len() - 1];
            let sub_cand = parent.join(format!("{sub}.py"));
            if existing.contains(&sub_cand) {
                targets.insert(sub_cand);
            }
        }

        for name in &imp.names {
            if name == "*" {
                continue;
            }
            let name_cand = curr.join(format!("{name}.py"));
            if existing.contains(&name_cand) {
                targets.insert(name_cand);
            }
            let name_pkg = curr.join(name).join("__init__.py");
            if existing.contains(&name_pkg) {
                targets.insert(name_pkg);
            }
        }
    }

    // Estratégia multi-linguagem: normaliza o "caminho" do módulo e casa por
    // sufixo/igualdade contra o caminho relativo do importador.
    //
    // Aplicada apenas fora do Python (que possui resolução própria e precisa
    // acima) para evitar falsos positivos entre linguagens diferentes.
    if importer_lang != "python" {
        resolve_multilang(importer, module, existing, targets, importer_lang, lang_of);
    }
}

/// Casa imports de JS/TS/Rust/Go/Java/C contra o caminho relativo do importador.
fn resolve_multilang(
    importer: &Path,
    module: &str,
    existing: &HashSet<PathBuf>,
    targets: &mut HashSet<PathBuf>,
    importer_lang: &str,
    lang_of: &HashMap<PathBuf, String>,
) {
    // Remove prefixos comuns de "crate"/"package" e separadores variados.
    let cleaned = module
        .trim_start_matches("include:")
        .trim_start_matches("crate::")
        .trim_start_matches("crate")
        .trim();

    // 0) Módulo que já parece um nome de arquivo (ex.: `calc.h`, `foo.hpp`):
    //    casa diretamente contra a raiz e contra o diretório do importador.
    if cleaned.contains('.') && !cleaned.starts_with('.') {
        let file_like = cleaned.rsplit('/').next().unwrap_or(cleaned);
        if let Some(ext) = Path::new(file_like).extension().and_then(|e| e.to_str()) {
            if C_SOURCE_EXTS.contains(&ext) || EXT_KNOWN.contains(&ext) {
                // Caminho relativo ao importador (imports locais em C/C++).
                if let Some(parent) = importer.parent() {
                    let cand = parent.join(cleaned.replace('\\', "/"));
                    if existing.contains(&cand) {
                        targets.insert(cand);
                    }
                }
                // Caminho a partir da raiz do projeto.
                let root_cand = PathBuf::from(cleaned);
                if existing.contains(&root_cand) {
                    targets.insert(root_cand);
                }
                // Casamento pelo sufixo do nome de arquivo.
                let needle = cleaned.replace('\\', "/");
                for path in existing {
                    if to_posix(path).ends_with(&needle)
                        && lang_compatible(importer_lang, path, lang_of)
                    {
                        targets.insert(path.clone());
                    }
                }
                return;
            }
        }
    }

    // 1) Import relativo no estilo JS/TS: ./x, ../y, ./a/b
    if cleaned.starts_with('.') {
        let mut base = importer.parent().unwrap_or(Path::new("")).to_path_buf();
        for segment in cleaned.split('/') {
            match segment {
                "" | "." => {}
                ".." => {
                    base.pop();
                }
                other => base.push(other),
            }
        }
        add_any_extension(&base, existing, targets, importer_lang, lang_of);
        return;
    }

    // 2) Caminho normalizado a partir da raiz (ex.: "a/b/c", "a.b.c" -> "a/b/c").
    let pathlike: String = cleaned.replace("::", "/").replace('.', "/");
    let trimmed = pathlike.trim_matches('/').to_string();

    // Casa diretamente com o caminho relativo (com ou sem extensão).
    for ext in ["py", "pyi", "js", "jsx", "ts", "tsx", "rs", "go", "java", "c", "h", "cpp", "hpp"] {
        let cand = PathBuf::from(format!("{trimmed}.{ext}"));
        if existing.contains(&cand) && lang_compatible(importer_lang, &cand, lang_of) {
            targets.insert(cand);
        }
        let index_cand = PathBuf::from(&trimmed).join(format!("index.{ext}"));
        if existing.contains(&index_cand) && lang_compatible(importer_lang, &index_cand, lang_of) {
            targets.insert(index_cand);
        }
        let mod_cand = PathBuf::from(&trimmed).join(format!("mod.{ext}"));
        if existing.contains(&mod_cand) && lang_compatible(importer_lang, &mod_cand, lang_of) {
            targets.insert(mod_cand);
        }
    }

    // 3) Casamento por sufixo: último segmento do módulo == stem do arquivo.
    //    Divide por separadores de todas as linguagens (`/`, `:`, `.`).
    let last = cleaned
        .rsplit(['/', ':', '.'])
        .next()
        .unwrap_or(cleaned);
    if !last.is_empty() {
        for path in existing {
            if let Some(stem) = path.file_stem().and_then(|s| s.to_str()) {
                if stem == last && lang_compatible(importer_lang, path, lang_of) {
                    targets.insert(path.clone());
                }
            }
        }
    }
}

/// Verifica se um alvo pertence à mesma família de linguagem do importador.
///
/// Evita falsos positivos entre linguagens (ex.: `graph.py` casando com
/// `graph.rs`). Python só casa com Python; TypeScript/TSX/JavaScript formam
/// uma família; C e C++ formam outra.
fn lang_compatible(importer_lang: &str, target: &Path, lang_of: &HashMap<PathBuf, String>) -> bool {
    let target_lang = match lang_of.get(target) {
        Some(l) => l.as_str(),
        None => return true, // sem informação: aceita (comportamento conservador raro)
    };
    if importer_lang == target_lang {
        return true;
    }
    family(importer_lang) == family(target_lang)
}

/// Agrupa linguagens por família (ECMAScript, família C, ou a própria).
fn family(lang: &str) -> &str {
    match lang {
        "javascript" | "typescript" => "ecmascript",
        "c" | "cpp" => "c-family",
        other => other,
    }
}

/// Adiciona `X.py` e `X/__init__.py` se existirem (semântica Python).
fn add_py_candidates(
    base: &Path,
    targets: &mut HashSet<PathBuf>,
    existing: &HashSet<PathBuf>,
) {
    let with_suffix = base.with_extension("py");
    if existing.contains(&with_suffix) {
        targets.insert(with_suffix);
    }
    let init = base.join("__init__.py");
    if existing.contains(&init) {
        targets.insert(init);
    }
}

/// Tenta todas as extensões suportadas para um caminho-base sem extensão.
fn add_any_extension(
    base: &Path,
    existing: &HashSet<PathBuf>,
    targets: &mut HashSet<PathBuf>,
    importer_lang: &str,
    lang_of: &HashMap<PathBuf, String>,
) {
    // Ordem: prioriza as extensões da família do importador.
    let preferred: &[&str] = match importer_lang {
        "javascript" | "typescript" => &["ts", "tsx", "js", "jsx", "mjs", "cjs"],
        "rust" => &["rs"],
        "go" => &["go"],
        "java" => &["java"],
        "c" | "cpp" => &["h", "hpp", "hh", "hxx", "c", "cc", "cpp"],
        "python" => &["py", "pyi"],
        _ => &[],
    };
    let all = [
        "py", "pyi", "js", "jsx", "mjs", "cjs", "ts", "tsx", "rs", "go", "java", "c", "h", "cpp",
        "hpp", "cc",
    ];

    let mut candidates: Vec<PathBuf> = Vec::new();
    for ext in preferred.iter().chain(all.iter()) {
        candidates.push(base.with_extension(ext));
        candidates.push(base.join(format!("index.{ext}")));
    }
    for cand in candidates {
        if existing.contains(&cand) && lang_compatible(importer_lang, &cand, lang_of) {
            targets.insert(cand);
        }
    }
}

/// Arredonda para 2 casas decimais (equivalente ao `round(x, 2)` do Python).
fn round2(value: f64) -> f64 {
    (value * 100.0).round() / 100.0
}

/// Converte um `PathBuf` para string com separador POSIX (`/`).
pub fn to_posix(path: &Path) -> String {
    path.components()
        .map(|c| c.as_os_str().to_string_lossy().to_string())
        .collect::<Vec<_>>()
        .join("/")
}

// Reexporta tipos usados por `parser.rs` sem gerar aviso de import não usado.
#[allow(unused_imports)]
use {ClassInfo as _ClassInfo, FunctionInfo as _FunctionInfo};
