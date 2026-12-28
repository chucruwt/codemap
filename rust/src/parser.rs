//! Varredura paralela do projeto e extração estática multi-linguagem.
//!
//! Usa `ignore::WalkBuilder` (respeita `.gitignore` e ignora diretórios de
//! build/dependências) para enumerar arquivos e `tree-sitter` para extrair
//! classes/structs/interfaces, funções/métodos e imports internos de Python,
//! JavaScript/TypeScript, Rust, Go, Java e C/C++.

use std::path::{Path, PathBuf};

use rayon::prelude::*;
use tree_sitter::{Language, Node, Parser};

use crate::analysis::{ClassInfo, FileAnalysis, FunctionInfo, ImportInfo};

/// Diretórios sempre ignorados, mesmo fora de um repositório git.
const IGNORED_DIRS: &[&str] = &[
    ".git",
    ".venv",
    "venv",
    ".env",
    "env",
    "node_modules",
    "target",
    "__pycache__",
    "dist",
    "build",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    ".idea",
    ".vscode",
];

/// Linguagem suportada e sua gramática Tree-sitter.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Lang {
    Python,
    JavaScript,
    TypeScript,
    Tsx,
    Rust,
    Go,
    Java,
    C,
    Cpp,
}

impl Lang {
    /// Associa uma extensão ao dialeto suportado.
    pub fn from_path(path: &Path) -> Option<Lang> {
        let ext = path.extension()?.to_str()?.to_ascii_lowercase();
        Some(match ext.as_str() {
            "py" | "pyi" => Lang::Python,
            "js" | "jsx" | "mjs" | "cjs" => Lang::JavaScript,
            "ts" | "mts" | "cts" => Lang::TypeScript,
            "tsx" => Lang::Tsx,
            "rs" => Lang::Rust,
            "go" => Lang::Go,
            "java" => Lang::Java,
            "c" | "h" => Lang::C,
            "cpp" | "cc" | "cxx" | "hpp" | "hh" | "hxx" | "c++" => Lang::Cpp,
            _ => return None,
        })
    }

    /// Nome canônico exposto ao Python (campo `language` do `FileAnalysis`).
    pub fn name(self) -> &'static str {
        match self {
            Lang::Python => "python",
            Lang::JavaScript => "javascript",
            Lang::TypeScript | Lang::Tsx => "typescript",
            Lang::Rust => "rust",
            Lang::Go => "go",
            Lang::Java => "java",
            Lang::C => "c",
            Lang::Cpp => "cpp",
        }
    }

    /// Gramática Tree-sitter correspondente.
    pub fn grammar(self) -> Language {
        match self {
            Lang::Python => tree_sitter_python::LANGUAGE.into(),
            Lang::JavaScript => tree_sitter_javascript::LANGUAGE.into(),
            Lang::TypeScript => tree_sitter_typescript::LANGUAGE_TYPESCRIPT.into(),
            Lang::Tsx => tree_sitter_typescript::LANGUAGE_TSX.into(),
            Lang::Rust => tree_sitter_rust::LANGUAGE.into(),
            Lang::Go => tree_sitter_go::LANGUAGE.into(),
            Lang::Java => tree_sitter_java::LANGUAGE.into(),
            Lang::C => tree_sitter_c::LANGUAGE.into(),
            Lang::Cpp => tree_sitter_cpp::LANGUAGE.into(),
        }
    }
}

/// Resultado bruto da varredura: análises por arquivo, ordenadas por caminho.
pub struct ScanResult {
    pub analyses: Vec<FileAnalysis>,
}

/// Varre `root` em paralelo e devolve uma análise por arquivo suportado.
///
/// O caminho relativo é calculado a partir de `root` para manter o mesmo
/// contrato do analisador Python (`FileAnalysis.path` relativo à raiz).
pub fn scan_directory(root: &Path) -> ScanResult {
    let files: Vec<PathBuf> = collect_files(root);

    let analyses: Vec<FileAnalysis> = files
        .par_iter()
        .map(|path| analyze_file(root, path))
        .collect();

    let mut analyses = analyses;
    analyses.sort_by(|a, b| a.path.cmp(&b.path));
    ScanResult { analyses }
}

/// Enumerador de arquivos com suporte a `.gitignore` e exclusão de diretórios.
fn collect_files(root: &Path) -> Vec<PathBuf> {
    let mut builder = ignore::WalkBuilder::new(root);
    builder
        .hidden(false) // precisamos entrar em dirs ocultos para depois filtrar
        .git_ignore(true)
        .git_global(false)
        .git_exclude(true)
        .parents(false)
        .follow_links(false)
        .filter_entry(|entry| {
            // Preserva a raiz mesmo que seu nome coincida com um dir ignorado.
            if entry.depth() == 0 {
                return true;
            }
            // Poda diretórios ignorados durante a travessia.
            let name = entry.file_name().to_string_lossy();
            if entry.file_type().map(|t| t.is_dir()).unwrap_or(false) {
                return !IGNORED_DIRS.contains(&name.as_ref());
            }
            true
        });

    let walker = builder.build();
    let mut files = Vec::new();
    for entry in walker.flatten() {
        let path = entry.path();
        if entry.file_type().map(|t| t.is_file()).unwrap_or(false)
            && Lang::from_path(path).is_some()
        {
            files.push(path.to_path_buf());
        }
    }
    files.sort();
    files
}

/// Analisa um único arquivo, capturando erros de leitura/parse sem abortar.
pub fn analyze_file(root: &Path, path: &Path) -> FileAnalysis {
    let rel = path.strip_prefix(root).unwrap_or(path).to_path_buf();
    let lang = match Lang::from_path(path) {
        Some(l) => l,
        None => return FileAnalysis::error_only(rel, "Extensão não suportada".to_string()),
    };

    let bytes = match std::fs::read(path) {
        Ok(b) => b,
        Err(e) => {
            return FileAnalysis::error_only(rel, format!("Erro de leitura: {e}"));
        }
    };

    let mut parser = Parser::new();
    if parser.set_language(&lang.grammar()).is_err() {
        return FileAnalysis::error_only(rel, "Falha ao carregar gramática".to_string());
    }

    let tree = match parser.parse(&bytes, None) {
        Some(t) => t,
        None => {
            return FileAnalysis::error_only(
                rel,
                "SyntaxError: não foi possível analisar o arquivo".to_string(),
            );
        }
    };

    let source = match std::str::from_utf8(&bytes) {
        Ok(s) => s,
        Err(_) => {
            return FileAnalysis::error_only(rel, "Erro de leitura: byte inválido UTF-8".to_string());
        }
    };

    let mut extractor = Extractor {
        source,
        lang,
        imports: Vec::new(),
        classes: Vec::new(),
        functions: Vec::new(),
        calls: Vec::new(),
    };
    extractor.walk(tree.root_node(), None, None, 0);
    // Segunda passada completa apenas para chamadas (equivale a `ast.walk`).
    extractor.collect_calls(tree.root_node());
    // CommonJS / import dinâmico em JS/TS: coleta em toda a árvore (inclusive
    // dentro de corpos de função, onde `require()` costuma ficar).
    if matches!(lang, Lang::JavaScript | Lang::TypeScript | Lang::Tsx) {
        extractor.collect_ecmascript_requires(tree.root_node());
    }

    // Erro de sintaxe relatado de forma compatível com o analisador Python.
    let error = first_error(&tree.root_node()).map(|line| {
        format!("SyntaxError na linha {line}: erro de análise")
    });

    // Chamadas únicas e ordenadas, como no analisador Python (`sorted(set(...))`).
    extractor.calls.sort();
    extractor.calls.dedup();

    FileAnalysis {
        path: rel,
        language: lang.name().to_string(),
        imports: extractor.imports,
        classes: extractor.classes,
        functions: extractor.functions,
        calls: extractor.calls,
        error,
    }
}

/// Localiza a primeira linha com nó de erro (`ERROR`/`MISSING`) na árvore.
fn first_error(root: &Node) -> Option<usize> {
    let mut stack = vec![*root];
    let mut best: Option<usize> = None;
    while let Some(node) = stack.pop() {
        if node.is_error() || node.is_missing() {
            let line = node.start_position().row + 1;
            best = Some(best.map_or(line, |b| b.min(line)));
        }
        let mut cursor = node.walk();
        for child in node.children(&mut cursor) {
            stack.push(child);
        }
    }
    best
}

/// Estado de extração durante a travessia da árvore sintática.
struct Extractor<'a> {
    source: &'a str,
    lang: Lang,
    imports: Vec<ImportInfo>,
    classes: Vec<ClassInfo>,
    functions: Vec<FunctionInfo>,
    calls: Vec<String>,
}

impl<'a> Extractor<'a> {
    fn text(&self, node: Node) -> &'a str {
        &self.source[node.byte_range()]
    }

    fn line_start(&self, node: Node) -> usize {
        node.start_position().row + 1
    }

    fn line_end(&self, node: Node) -> usize {
        node.end_position().row + 1
    }

    fn child_by_field<'b>(&self, node: Node<'b>, field: &str) -> Option<Node<'b>> {
        node.child_by_field_name(field)
    }

    /// Caminha a árvore mantendo o contexto de classe/função corrente.
    ///
    /// - `current_class`: nome da classe/struct/interface que contém o nó.
    /// - `current_methods`: acumulador de métodos da classe em construção.
    fn walk(
        &mut self,
        node: Node,
        current_class: Option<usize>,
        _unused: Option<usize>,
        depth: usize,
    ) {
        // Limite de profundidade de segurança contra árvores muito profundas.
        if depth > 512 {
            return;
        }

        match self.lang {
            Lang::Python => self.walk_python(node, current_class, depth),
            Lang::JavaScript | Lang::TypeScript | Lang::Tsx => {
                self.walk_ecmascript(node, current_class, depth)
            }
            Lang::Rust => self.walk_rust(node, current_class, depth),
            Lang::Go => self.walk_go(node, current_class, depth),
            Lang::Java => self.walk_java(node, current_class, depth),
            Lang::C | Lang::Cpp => self.walk_c_family(node, current_class, depth),
        }
    }

    // ------------------------------------------------------------------ //
    // Python
    // ------------------------------------------------------------------ //

    fn walk_python(&mut self, node: Node, current_class: Option<usize>, depth: usize) {
        match node.kind() {
            "import_statement" => {
                // import a.b.c  /  import x as y
                let mut cursor = node.walk();
                for child in node.children(&mut cursor) {
                    if child.kind() == "dotted_name" || child.kind() == "aliased_import" {
                        let target = if child.kind() == "aliased_import" {
                            child.child_by_field_name("name").unwrap_or(child)
                        } else {
                            child
                        };
                        self.imports.push(ImportInfo {
                            module: self.text(target).replace(' ', ""),
                            names: Vec::new(),
                            level: 0,
                            line: self.line_start(node),
                        });
                    }
                }
                return;
            }
            "import_from_statement" => {
                self.handle_python_import_from(node);
                return;
            }
            "class_definition" => {
                let name = self
                    .child_by_field(node, "name")
                    .map(|n| self.text(n).to_string())
                    .unwrap_or_default();
                let idx = self.classes.len();
                self.classes.push(ClassInfo {
                    name,
                    methods: Vec::new(),
                    line_start: self.line_start(node),
                    line_end: self.line_end(node),
                });
                if let Some(body) = self.child_by_field(node, "body") {
                    let mut cursor = body.walk();
                    for child in body.children(&mut cursor) {
                        self.walk(child, Some(idx), None, depth + 1);
                    }
                }
                return;
            }
            "function_definition" => {
                let info = self.extract_function_info(node, "parameters");
                match current_class {
                    Some(idx) => self.classes[idx].methods.push(info),
                    None => self.functions.push(info),
                }
                // Não descemos em corpos de função para não capturar definições aninhadas
                // como de nível superior.
                return;
            }
            _ => {}
        }

        self.recurse(node, current_class, depth);
    }

    /// Trata `from .mod import a, b` preservando nível e nomes.
    fn handle_python_import_from(&mut self, node: Node) {
        let line = self.line_start(node);
        let mut level = 0usize;
        let mut module = String::new();
        let mut names: Vec<String> = Vec::new();

        let mut cursor = node.walk();
        let children: Vec<Node> = node.children(&mut cursor).collect();
        for child in &children {
            match child.kind() {
                "import" | "from" => {}
                "relative_import" => {
                    // Ex.: ".." ou ".mod" ou "..mod.sub"
                    let text = self.text(*child);
                    let dots = text.chars().take_while(|c| *c == '.').count();
                    level = dots;
                    let rest = text[dots..].trim().to_string();
                    if !rest.is_empty() {
                        module = rest;
                    }
                }
                "dotted_name" => {
                    if module.is_empty() && names.is_empty() {
                        module = self.text(*child).replace(' ', "");
                    } else {
                        names.push(self.text(*child).replace(' ', ""));
                    }
                }
                "aliased_import" => {
                    let name = child
                        .child_by_field_name("name")
                        .map(|n| self.text(n).to_string())
                        .unwrap_or_else(|| self.text(*child).to_string());
                    names.push(name);
                }
                "wildcard_import" => names.push("*".to_string()),
                _ => {}
            }
        }

        // `from . import x` pode vir sem `relative_import` explícito mas com
        // nó de import em sequência; garantimos o nível mínimo quando há ".".
        let raw = self.text(node);
        if level == 0 {
            let after_from = raw.trim_start_matches("from").trim_start();
            let dots = after_from.chars().take_while(|c| *c == '.').count();
            level = dots;
            if level > 0 && module.is_empty() {
                let rest = after_from[level..]
                    .split_whitespace()
                    .next()
                    .unwrap_or("")
                    .to_string();
                if rest != "import" && !rest.is_empty() {
                    module = rest;
                }
            }
        }

        self.imports.push(ImportInfo {
            module,
            names,
            level,
            line,
        });
    }

    // ------------------------------------------------------------------ //
    // JavaScript / TypeScript
    // ------------------------------------------------------------------ //

    fn walk_ecmascript(&mut self, node: Node, current_class: Option<usize>, depth: usize) {
        match node.kind() {
            "import_statement" => {
                self.handle_es_import(node);
                return;
            }
            "class_declaration" | "abstract_class_declaration" => {
                self.handle_es_class(node, current_class, depth);
                return;
            }
            "interface_declaration" => {
                let name = self
                    .child_by_field(node, "name")
                    .map(|n| self.text(n).to_string())
                    .unwrap_or_default();
                let idx = self.classes.len();
                self.classes.push(ClassInfo {
                    name,
                    methods: Vec::new(),
                    line_start: self.line_start(node),
                    line_end: self.line_end(node),
                });
                if let Some(body) = self.child_by_field(node, "body") {
                    let mut cursor = body.walk();
                    for child in body.children(&mut cursor) {
                        if child.kind() == "method_signature" {
                            if let Some(info) =
                                self.es_signature_info(child, "parameters")
                            {
                                self.classes[idx].methods.push(info);
                            }
                        }
                    }
                }
                return;
            }
            "function_declaration" | "generator_function_declaration" => {
                let info = self
                    .es_signature_info(node, "parameters")
                    .unwrap_or_else(|| self.extract_function_info(node, "parameters"));
                match current_class {
                    Some(idx) => self.classes[idx].methods.push(info),
                    None => self.functions.push(info),
                }
                return;
            }
            "method_definition" => {
                if let Some(idx) = current_class {
                    if let Some(info) = self.es_signature_info(node, "parameters") {
                        // Propriedades de campo (ex.: field_definition) também caem aqui
                        // em algumas gramáticas; só aceitamos nós com parâmetros.
                        self.classes[idx].methods.push(info);
                    }
                }
                return;
            }
            "lexical_declaration" | "variable_declaration" => {
                // const f = (a) => {} / const f = function() {}
                self.handle_es_variable_function(node, current_class);
            }
            _ => {}
        }

        self.recurse(node, current_class, depth);
    }

    /// Trata `import ... from '...'` e `import '...'` (side effect).
    fn handle_es_import(&mut self, node: Node) {
        let line = self.line_start(node);
        let mut module = String::new();
        let mut names: Vec<String> = Vec::new();

        if let Some(src) = self.child_by_field(node, "source") {
            module = unquote(self.text(src));
        }
        if let Some(clause) = self.child_by_field(node, "import_clause") {
            let mut cursor = clause.walk();
            for child in clause.children(&mut cursor) {
                match child.kind() {
                    "identifier" => names.push(self.text(child).to_string()),
                    "namespace_import" => names.push("*".to_string()),
                    "named_imports" => {
                        let mut c2 = child.walk();
                        for spec in child.children(&mut c2) {
                            if spec.kind() == "import_specifier" {
                                let name = spec
                                    .child_by_field_name("name")
                                    .map(|n| self.text(n).to_string())
                                    .unwrap_or_else(|| self.text(spec).to_string());
                                names.push(name);
                            }
                        }
                    }
                    _ => {}
                }
            }
        }

        self.imports.push(ImportInfo {
            module,
            names,
            level: 0,
            line,
        });
    }

    /// Percorre a árvore inteira coletando `require('...')` e `import('...')`
    /// com literal relativo (ex.: `./common`, `../agents/common`).
    fn collect_ecmascript_requires(&mut self, node: Node) {
        let mut stack = vec![node];
        while let Some(current) = stack.pop() {
            if current.kind() == "call_expression" {
                self.handle_ecmascript_require(current);
            }
            let mut cursor = current.walk();
            for child in current.children(&mut cursor) {
                stack.push(child);
            }
        }
    }

    /// Trata uma chamada `require('...')` / `import('...')` com literal
    /// relativo. Apenas especificadores relativos/absolutos viram import
    /// interno; builtins (`node:fs`, `path`) e pacotes npm são ignorados.
    fn handle_ecmascript_require(&mut self, node: Node) {
        let Some(func) = self.child_by_field(node, "function") else {
            return;
        };
        let func_text = self.text(func).trim();
        let is_require = func.kind() == "identifier" && func_text == "require";
        let is_dynamic_import = func_text == "import";
        if !is_require && !is_dynamic_import {
            return;
        }
        let Some(args) = self.child_by_field(node, "arguments") else {
            return;
        };
        let mut cursor = args.walk();
        for child in args.children(&mut cursor) {
            let module = match child.kind() {
                "string" => unquote(self.text(child)),
                "template_string" => {
                    let raw = self.text(child);
                    if raw.contains("${") {
                        return;
                    }
                    unquote(raw)
                }
                "(" | ")" | "," | "comment" => continue,
                _ => return,
            };
            if module.starts_with('.') || module.starts_with('/') {
                self.imports.push(ImportInfo {
                    module,
                    names: Vec::new(),
                    level: 0,
                    line: self.line_start(node),
                });
            }
            return;
        }
    }

    fn handle_es_class(&mut self, node: Node, current_class: Option<usize>, depth: usize) {
        let name = self
            .child_by_field(node, "name")
            .map(|n| self.text(n).to_string())
            .unwrap_or_default();
        let idx = self.classes.len();
        self.classes.push(ClassInfo {
            name,
            methods: Vec::new(),
            line_start: self.line_start(node),
            line_end: self.line_end(node),
        });
        if let Some(body) = self.child_by_field(node, "body") {
            let mut cursor = body.walk();
            for child in body.children(&mut cursor) {
                match child.kind() {
                    "method_definition" => {
                        if let Some(info) = self.es_signature_info(child, "parameters") {
                            self.classes[idx].methods.push(info);
                        }
                    }
                    _ => {}
                }
            }
        }
        let _ = (current_class, depth);
    }

    /// Extrai assinatura de métodos ES (nome + parâmetros), sem descer no corpo.
    fn es_signature_info(&self, node: Node, params_field: &str) -> Option<FunctionInfo> {
        let name_node = self
            .child_by_field(node, "name")
            .or_else(|| self.child_by_field(node, "property"))?;
        let name = self.text(name_node).to_string();
        let params = self
            .child_by_field(node, params_field)
            .map(|p| self.es_params(p))
            .unwrap_or_default();
        Some(FunctionInfo {
            name,
            parameters: params,
            line_start: self.line_start(node),
            line_end: self.line_end(node),
        })
    }

    fn es_params(&self, params: Node) -> Vec<String> {
        let mut out = Vec::new();
        let mut cursor = params.walk();
        for child in params.children(&mut cursor) {
            match child.kind() {
                "required_parameter" | "optional_parameter" | "formal_parameter" => {
                    // `a: number` / `b=2` / `a` -> apenas o nome do padrão.
                    let name = child
                        .child_by_field_name("pattern")
                        .or_else(|| child.child_by_field_name("name"))
                        .map(|n| self.first_identifier(n))
                        .unwrap_or_else(|| self.first_identifier(child));
                    out.push(name);
                }
                "rest_pattern" => {
                    out.push(format!("...{}", self.first_identifier(child)));
                }
                "object_pattern" | "array_pattern" => {
                    out.push(self.text(child).replace(' ', ""));
                }
                "identifier" => out.push(self.text(child).to_string()),
                _ => {}
            }
        }
        out
    }

    /// Detecta `const f = (...) => {}` e `const f = function(){}` como função.
    fn handle_es_variable_function(&mut self, node: Node, current_class: Option<usize>) {
        let mut cursor = node.walk();
        for decl in node.children(&mut cursor) {
            if decl.kind() != "variable_declarator" {
                continue;
            }
            let Some(value) = decl.child_by_field_name("value") else {
                continue;
            };
            let value_kind = value.kind();
            let is_fn = matches!(
                value_kind,
                "arrow_function" | "function" | "function_expression" | "generator_function"
            );
            if !is_fn {
                continue;
            }
            let Some(name_node) = decl.child_by_field_name("name") else {
                continue;
            };
            if name_node.kind() != "identifier" {
                continue;
            }
            let params = self
                .child_by_field(value, "parameters")
                .or_else(|| self.child_by_field(value, "parameter"))
                .map(|p| self.es_params(p))
                .unwrap_or_default();
            let info = FunctionInfo {
                name: self.text(name_node).to_string(),
                parameters: params,
                line_start: self.line_start(decl),
                line_end: self.line_end(decl),
            };
            match current_class {
                Some(idx) => self.classes[idx].methods.push(info),
                None => self.functions.push(info),
            }
        }
    }

    // ------------------------------------------------------------------ //
    // Rust
    // ------------------------------------------------------------------ //

    fn walk_rust(&mut self, node: Node, current_class: Option<usize>, depth: usize) {
        match node.kind() {
            "use_declaration" => {
                // use crate::foo::{a, b};  /  mod x;
                if let Some(arg) = self.child_by_field(node, "argument") {
                    let module = self.text(arg).replace(' ', "");
                    self.imports.push(ImportInfo {
                        module: normalize_rust_use(&module),
                        names: Vec::new(),
                        level: 0,
                        line: self.line_start(node),
                    });
                }
                return;
            }
            "mod_item" => {
                if let Some(name) = self.child_by_field(node, "name") {
                    let mod_name = self.text(name).to_string();
                    self.imports.push(ImportInfo {
                        module: mod_name,
                        names: Vec::new(),
                        level: 0,
                        line: self.line_start(node),
                    });
                }
                return;
            }
            "struct_item" | "enum_item" | "trait_item" | "union_item" => {
                let name = self
                    .child_by_field(node, "name")
                    .map(|n| self.text(n).to_string())
                    .unwrap_or_default();
                let idx = self.classes.len();
                self.classes.push(ClassInfo {
                    name,
                    methods: Vec::new(),
                    line_start: self.line_start(node),
                    line_end: self.line_end(node),
                });
                // Trait pode declarar métodos.
                if let Some(body) = self.child_by_field(node, "body") {
                    let mut cursor = body.walk();
                    for child in body.children(&mut cursor) {
                        if child.kind() == "function_signature_item"
                            || child.kind() == "function_item"
                        {
                            if let Some(info) = self.rust_fn_info(child) {
                                self.classes[idx].methods.push(info);
                            }
                        }
                    }
                }
                return;
            }
            "impl_item" => {
                // Métodos de `impl` são anexados ao tipo alvo, se já conhecido.
                let target_name = self
                    .child_by_field(node, "type")
                    .map(|t| self.text(t).to_string())
                    .unwrap_or_default();
                let target_idx = self
                    .classes
                    .iter()
                    .position(|c| c.name == target_name);
                if let Some(body) = self.child_by_field(node, "body") {
                    let mut cursor = body.walk();
                    for child in body.children(&mut cursor) {
                        if child.kind() == "function_item" {
                            if let Some(info) = self.rust_fn_info(child) {
                                match target_idx {
                                    Some(idx) => self.classes[idx].methods.push(info),
                                    None => self.functions.push(info),
                                }
                            }
                        }
                    }
                }
                return;
            }
            "function_item" => {
                let info = self.rust_fn_info(node).unwrap_or_else(|| FunctionInfo {
                    name: String::new(),
                    parameters: Vec::new(),
                    line_start: self.line_start(node),
                    line_end: self.line_end(node),
                });
                match current_class {
                    Some(idx) => self.classes[idx].methods.push(info),
                    None => self.functions.push(info),
                }
                return;
            }
            _ => {}
        }

        self.recurse(node, current_class, depth);
    }

    fn rust_fn_info(&self, node: Node) -> Option<FunctionInfo> {
        let name = self
            .child_by_field(node, "name")
            .map(|n| self.text(n).to_string())?;
        let params = self
            .child_by_field(node, "parameters")
            .map(|p| self.rust_params(p))
            .unwrap_or_default();
        Some(FunctionInfo {
            name,
            parameters: params,
            line_start: self.line_start(node),
            line_end: self.line_end(node),
        })
    }

    fn rust_params(&self, params: Node) -> Vec<String> {
        let mut out = Vec::new();
        let mut cursor = params.walk();
        for child in params.children(&mut cursor) {
            match child.kind() {
                "parameter" => {
                    // `x: i32` -> apenas `x`.
                    let name = child
                        .child_by_field_name("pattern")
                        .map(|n| self.first_identifier(n))
                        .unwrap_or_else(|| self.first_identifier(child));
                    out.push(name);
                }
                "self_parameter" => out.push("self".to_string()),
                _ => {}
            }
        }
        out
    }

    // ------------------------------------------------------------------ //
    // Go
    // ------------------------------------------------------------------ //

    fn walk_go(&mut self, node: Node, current_class: Option<usize>, depth: usize) {
        match node.kind() {
            "import_declaration" => {
                self.handle_go_import(node);
                return;
            }
            "type_declaration" => {
                self.handle_go_type(node);
                return;
            }
            "function_declaration" => {
                if let Some(info) = self.go_fn_info(node) {
                    match current_class {
                        Some(idx) => self.classes[idx].methods.push(info),
                        None => self.functions.push(info),
                    }
                }
                return;
            }
            "method_declaration" => {
                // `func (t *T) M(...)` — anexa ao tipo receptor, se conhecido.
                let receiver = node
                    .child_by_field_name("receiver")
                    .map(|r| self.go_receiver_type(r))
                    .unwrap_or_default();
                let info = self.go_method_info(node);
                if let Some(info) = info {
                    match self.classes.iter().position(|c| c.name == receiver) {
                        Some(idx) => self.classes[idx].methods.push(info),
                        None => self.functions.push(info),
                    }
                }
                return;
            }
            _ => {}
        }

        self.recurse(node, current_class, depth);
    }

    fn handle_go_import(&mut self, node: Node) {
        let mut cursor = node.walk();
        for child in node.children(&mut cursor) {
            match child.kind() {
                "import_spec" => {
                    if let Some(path) = child.child_by_field_name("path") {
                        self.imports.push(ImportInfo {
                            module: unquote(self.text(path)),
                            names: Vec::new(),
                            level: 0,
                            line: self.line_start(child),
                        });
                    }
                }
                "import_spec_list" => {
                    let mut c2 = child.walk();
                    for spec in child.children(&mut c2) {
                        if spec.kind() == "import_spec" {
                            if let Some(path) = spec.child_by_field_name("path") {
                                self.imports.push(ImportInfo {
                                    module: unquote(self.text(path)),
                                    names: Vec::new(),
                                    level: 0,
                                    line: self.line_start(spec),
                                });
                            }
                        }
                    }
                }
                _ => {}
            }
        }
    }

    fn handle_go_type(&mut self, node: Node) {
        let mut cursor = node.walk();
        for child in node.children(&mut cursor) {
            match child.kind() {
                "type_spec" => {
                    let name = child
                        .child_by_field_name("name")
                        .map(|n| self.text(n).to_string())
                        .unwrap_or_default();
                    let container = child
                        .child_by_field_name("type")
                        .map(|t| t.kind().to_string())
                        .unwrap_or_default();
                    // Registramos apenas tipos contêiner (struct/interface).
                    if matches!(container.as_str(), "struct_type" | "interface_type") {
                        self.classes.push(ClassInfo {
                            name,
                            methods: Vec::new(),
                            line_start: self.line_start(child),
                            line_end: self.line_end(child),
                        });
                    }
                }
                "type_spec_list" => {
                    let mut c2 = child.walk();
                    for spec in child.children(&mut c2) {
                        if spec.kind() == "type_spec" {
                            let name = spec
                                .child_by_field_name("name")
                                .map(|n| self.text(n).to_string())
                                .unwrap_or_default();
                            let container = spec
                                .child_by_field_name("type")
                                .map(|t| t.kind().to_string())
                                .unwrap_or_default();
                            if matches!(
                                container.as_str(),
                                "struct_type" | "interface_type"
                            ) {
                                self.classes.push(ClassInfo {
                                    name,
                                    methods: Vec::new(),
                                    line_start: self.line_start(spec),
                                    line_end: self.line_end(spec),
                                });
                            }
                        }
                    }
                }
                _ => {}
            }
        }
    }

    fn go_receiver_type(&self, receiver: Node) -> String {
        // receiver: (t *T)  -> "T"
        let mut cursor = receiver.walk();
        for child in receiver.children(&mut cursor) {
            if child.kind() == "parameter_declaration" {
                if let Some(ty) = child.child_by_field_name("type") {
                    return type_base_name(self.text(ty));
                }
            }
        }
        String::new()
    }

    fn go_fn_info(&self, node: Node) -> Option<FunctionInfo> {
        let name = self
            .child_by_field(node, "name")
            .map(|n| self.text(n).to_string())?;
        let params = self
            .child_by_field(node, "parameters")
            .map(|p| self.go_params(p))
            .unwrap_or_default();
        Some(FunctionInfo {
            name,
            parameters: params,
            line_start: self.line_start(node),
            line_end: self.line_end(node),
        })
    }

    fn go_method_info(&self, node: Node) -> Option<FunctionInfo> {
        let name = self
            .child_by_field(node, "name")
            .map(|n| self.text(n).to_string())?;
        let params = self
            .child_by_field(node, "parameters")
            .map(|p| self.go_params(p))
            .unwrap_or_default();
        Some(FunctionInfo {
            name,
            parameters: params,
            line_start: self.line_start(node),
            line_end: self.line_end(node),
        })
    }

    fn go_params(&self, params: Node) -> Vec<String> {
        let mut out = Vec::new();
        let mut cursor = params.walk();
        for child in params.children(&mut cursor) {
            if child.kind() == "parameter_declaration" {
                let mut c2 = child.walk();
                for id in child.children(&mut c2) {
                    if id.kind() == "identifier" {
                        out.push(self.text(id).to_string());
                    }
                }
                if out.is_empty() {
                    out.push(self.text(child).to_string());
                }
            }
        }
        out
    }

    // ------------------------------------------------------------------ //
    // Java
    // ------------------------------------------------------------------ //

    fn walk_java(&mut self, node: Node, current_class: Option<usize>, depth: usize) {
        match node.kind() {
            "import_declaration" => {
                self.handle_java_import(node);
                return;
            }
            "class_declaration"
            | "interface_declaration"
            | "enum_declaration"
            | "record_declaration"
            | "annotation_type_declaration" => {
                let name = self
                    .child_by_field(node, "name")
                    .map(|n| self.text(n).to_string())
                    .unwrap_or_default();
                let idx = self.classes.len();
                self.classes.push(ClassInfo {
                    name,
                    methods: Vec::new(),
                    line_start: self.line_start(node),
                    line_end: self.line_end(node),
                });
                if let Some(body) = self.child_by_field(node, "body") {
                    let mut cursor = body.walk();
                    for child in body.children(&mut cursor) {
                        match child.kind() {
                            "method_declaration" | "constructor_declaration" => {
                                if let Some(info) = self.java_method_info(child) {
                                    self.classes[idx].methods.push(info);
                                }
                            }
                            _ => {}
                        }
                    }
                }
                return;
            }
            "method_declaration" | "constructor_declaration" => {
                if let Some(info) = self.java_method_info(node) {
                    match current_class {
                        Some(idx) => self.classes[idx].methods.push(info),
                        None => self.functions.push(info),
                    }
                }
                return;
            }
            _ => {}
        }

        self.recurse(node, current_class, depth);
    }

    fn handle_java_import(&mut self, node: Node) {
        // import com.pkg.Class;  /  import static a.b.C.m;
        let text = self.text(node).trim().trim_end_matches(';').to_string();
        let mut text = text.strip_prefix("import").unwrap_or(&text).trim().to_string();
        text = text.strip_prefix("static").unwrap_or(&text).trim().to_string();
        let module = text.trim_end_matches(".*").trim_end_matches(';').trim().to_string();
        self.imports.push(ImportInfo {
            module,
            names: Vec::new(),
            level: 0,
            line: self.line_start(node),
        });
    }

    fn java_method_info(&self, node: Node) -> Option<FunctionInfo> {
        let name = self
            .child_by_field(node, "name")
            .map(|n| self.text(n).to_string())?;
        let params = self
            .child_by_field(node, "parameters")
            .map(|p| self.java_params(p))
            .unwrap_or_default();
        Some(FunctionInfo {
            name,
            parameters: params,
            line_start: self.line_start(node),
            line_end: self.line_end(node),
        })
    }

    fn java_params(&self, params: Node) -> Vec<String> {
        let mut out = Vec::new();
        let mut cursor = params.walk();
        for child in params.children(&mut cursor) {
            if child.kind() == "formal_parameter"
                || child.kind() == "spread_parameter"
                || child.kind() == "receiver_parameter"
            {
                let name = child
                    .child_by_field_name("name")
                    .map(|n| self.text(n).to_string())
                    .unwrap_or_else(|| self.text(child).to_string());
                out.push(name);
            }
        }
        out
    }

    // ------------------------------------------------------------------ //
    // C / C++
    // ------------------------------------------------------------------ //

    fn walk_c_family(&mut self, node: Node, current_class: Option<usize>, depth: usize) {
        match node.kind() {
            "preproc_include" => {
                self.handle_c_include(node);
                return;
            }
            "struct_specifier" | "class_specifier" | "union_specifier" => {
                // Só registra tipos *nomeados* (com field `name`).
                if let Some(name_node) = self.child_by_field(node, "name") {
                    let name = self.text(name_node).to_string();
                    let idx = self.classes.len();
                    self.classes.push(ClassInfo {
                        name,
                        methods: Vec::new(),
                        line_start: self.line_start(node),
                        line_end: self.line_end(node),
                    });
                    if let Some(body) = self.child_by_field(node, "body") {
                        let mut cursor = body.walk();
                        for child in body.children(&mut cursor) {
                            if child.kind() == "function_declarator"
                                || child.kind() == "field_declaration"
                            {
                                if child.kind() == "function_declarator" {
                                    if let Some(info) = self.c_fn_from_declarator(child) {
                                        self.classes[idx].methods.push(info);
                                    }
                                }
                            }
                        }
                    }
                }
                return;
            }
            "function_definition" => {
                if let Some(decl) = self.child_by_field(node, "declarator") {
                    if let Some(info) = self.c_fn_from_declarator_deep(decl) {
                        match current_class {
                            Some(idx) => self.classes[idx].methods.push(info),
                            None => self.functions.push(info),
                        }
                    }
                }
                return;
            }
            "declaration" => {
                // Protótipos: void f(); int g(int);
                if let Some(decl) = self.child_by_field(node, "declarator") {
                    if let Some(info) = self.c_fn_from_declarator_deep(decl) {
                        match current_class {
                            Some(idx) => self.classes[idx].methods.push(info),
                            None => self.functions.push(info),
                        }
                    }
                }
            }
            _ => {}
        }

        self.recurse(node, current_class, depth);
    }

    fn handle_c_include(&mut self, node: Node) {
        // #include <stdio.h>  /  #include "local.h"
        if let Some(path) = self.child_by_field(node, "path") {
            let raw = self.text(path);
            let cleaned = raw.trim().trim_matches(|c| c == '<' || c == '>' || c == '"');
            self.imports.push(ImportInfo {
                module: format!("include:{cleaned}"),
                names: Vec::new(),
                level: 0,
                line: self.line_start(node),
            });
        }
    }

    /// Extrai nome/params de um `function_declarator` direto.
    fn c_fn_from_declarator(&self, decl: Node) -> Option<FunctionInfo> {
        let name_node = decl.child_by_field_name("declarator")?;
        let name = self.text(name_node).to_string();
        let params = decl
            .child_by_field_name("parameters")
            .map(|p| self.c_params(p))
            .unwrap_or_default();
        Some(FunctionInfo {
            name,
            parameters: params,
            line_start: self.line_start(decl),
            line_end: self.line_end(decl),
        })
    }

    /// Desce em declaradores aninhados até achar o `function_declarator`.
    fn c_fn_from_declarator_deep(&self, decl: Node) -> Option<FunctionInfo> {
        if decl.kind() == "function_declarator" {
            return self.c_fn_from_declarator(decl);
        }
        let inner = decl.child_by_field_name("declarator")?;
        self.c_fn_from_declarator_deep(inner)
    }

    fn c_params(&self, params: Node) -> Vec<String> {
        let mut out = Vec::new();
        let mut cursor = params.walk();
        for child in params.children(&mut cursor) {
            if child.kind() == "parameter_declaration" {
                let name = child
                    .child_by_field_name("declarator")
                    .map(|n| self.text(n).to_string())
                    .unwrap_or_else(|| self.text(child).to_string());
                out.push(name);
            }
        }
        out
    }

    // ------------------------------------------------------------------ //
    // Utilitários
    // ------------------------------------------------------------------ //

    /// Extrai `FunctionInfo` de um nó `function_definition` (Python).
    fn extract_function_info(&self, node: Node, params_field: &str) -> FunctionInfo {
        let name = self
            .child_by_field(node, "name")
            .map(|n| self.text(n).to_string())
            .unwrap_or_default();
        let parameters = self
            .child_by_field(node, params_field)
            .map(|p| self.python_params(p))
            .unwrap_or_default();
        FunctionInfo {
            name,
            parameters,
            line_start: self.line_start(node),
            line_end: self.line_end(node),
        }
    }

    /// Extrai parâmetros Python como nomes simples (equivale a `arg.arg`).
    ///
    /// Preserva os marcadores `*args`/`**kwargs` no formato `*args`/`**kwargs`,
    /// como faz o analisador Python original.
    fn python_params(&self, params: Node) -> Vec<String> {
        let mut out = Vec::new();
        let mut cursor = params.walk();
        for child in params.children(&mut cursor) {
            match child.kind() {
                "identifier" => out.push(self.text(child).to_string()),
                "typed_parameter" => {
                    // `x: int` -> o primeiro `identifier` filho é o nome.
                    out.push(self.first_identifier(child));
                }
                "default_parameter" | "typed_default_parameter" => {
                    // `x=1` / `x: int = 1` -> campo `name` (ou primeiro ident).
                    let name = child
                        .child_by_field_name("name")
                        .map(|n| self.text(n).to_string())
                        .unwrap_or_else(|| self.first_identifier(child));
                    out.push(name);
                }
                "list_splat_pattern" => {
                    // `*args`
                    let name = self.first_identifier(child);
                    out.push(format!("*{name}"));
                }
                "dictionary_splat_pattern" => {
                    // `**kwargs`
                    let name = self.first_identifier(child);
                    out.push(format!("**{name}"));
                }
                _ => {}
            }
        }
        out
    }

    /// Retorna o texto do primeiro `identifier` descendente direto.
    fn first_identifier(&self, node: Node) -> String {
        let mut cursor = node.walk();
        for child in node.children(&mut cursor) {
            if child.kind() == "identifier" {
                return self.text(child).to_string();
            }
        }
        // Fallback: primeiro token alfabético do texto do nó.
        self.text(node)
            .split(|c: char| !c.is_alphanumeric() && c != '_')
            .find(|s| !s.is_empty())
            .unwrap_or("")
            .to_string()
    }

    /// Recurse padrão sobre os filhos, preservando o contexto de classe.
    fn recurse(&mut self, node: Node, current_class: Option<usize>, depth: usize) {
        let mut cursor = node.walk();
        for child in node.children(&mut cursor) {
            self.walk(child, current_class, None, depth + 1);
        }
    }

    /// Percorre a árvore inteira coletando expressões de chamada, sem se
    /// prender aos níveis de definição (equivale a `ast.walk` no Python).
    fn collect_calls(&mut self, node: Node) {
        let mut stack = vec![node];
        while let Some(current) = stack.pop() {
            let call_target: Option<Node> = match self.lang {
                Lang::Python => {
                    if current.kind() == "call" {
                        current.child_by_field_name("function")
                    } else {
                        None
                    }
                }
                Lang::JavaScript | Lang::TypeScript | Lang::Tsx | Lang::Rust => {
                    if current.kind() == "call_expression" {
                        current.child_by_field_name("function")
                    } else {
                        None
                    }
                }
                Lang::Go => {
                    if current.kind() == "call_expression" {
                        current.child_by_field_name("function")
                    } else {
                        None
                    }
                }
                Lang::Java => {
                    if current.kind() == "method_invocation" {
                        current.child_by_field_name("name")
                    } else {
                        None
                    }
                }
                Lang::C | Lang::Cpp => {
                    if current.kind() == "call_expression" {
                        current.child_by_field_name("function")
                    } else {
                        None
                    }
                }
            };

            if let Some(target) = call_target {
                let text = self.text(target).trim();
                if !text.is_empty() {
                    self.calls.push(text.to_string());
                }
            }

            let mut cursor = current.walk();
            for child in current.children(&mut cursor) {
                stack.push(child);
            }
        }
    }
}

/// Sinfínização leve das chamadas é feita no Python; aqui apenas acumulamos.

/// Remove aspas simples/duplas e crases de literais de módulo.
fn unquote(text: &str) -> String {
    let t = text.trim();
    let t = t.trim_matches('`');
    let t = t.trim_matches('"');
    let t = t.trim_matches('\'');
    t.to_string()
}

/// Normaliza `use a::b::{c, d}` para o prefixo do módulo (`a::b`).
fn normalize_rust_use(text: &str) -> String {
    let base = text.split('{').next().unwrap_or(text);
    base.trim_end_matches("::").trim_end_matches(',').to_string()
}

/// Extrai o nome-base de um tipo, removendo ponteiros/referências/genéricos.
fn type_base_name(text: &str) -> String {
    text.trim()
        .trim_start_matches(['&', '*'])
        .split(['<', '[', ' '])
        .next()
        .unwrap_or("")
        .to_string()
}
