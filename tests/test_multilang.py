"""Testes do motor nativo multi-linguagem (Fase 4, v2.0).

Cobrem a extensão Rust (`codemap._codemap_core`), a extração de classes,
funções e imports internos em projetos JS/TS, Go, Rust, Java e C/C++, o
comportamento de repositórios mistos e a integração com o contrato público
(`analyze_directory`, `DependencyGraph`).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from codemap.analyzer import FileAnalysis, analyze_directory
from codemap.graph import DependencyGraph

# --------------------------------------------------------------------------- #
# Disponibilidade da extensão nativa
# --------------------------------------------------------------------------- #


def _native_available() -> bool:
    try:
        from codemap import _codemap_core  # noqa: F401

        return True
    except ImportError:
        return False


pytestmark = pytest.mark.skipif(
    not _native_available(), reason="extensão nativa _codemap_core não compilada"
)


def _write(tmp_path: Path, name: str, code: str) -> None:
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(code, encoding="utf-8")


def _by_path(analyses: list[FileAnalysis]) -> dict[str, FileAnalysis]:
    return {a.path.as_posix(): a for a in analyses}


# --------------------------------------------------------------------------- #
# Extensão nativa: API direta
# --------------------------------------------------------------------------- #


def test_native_module_exposes_api():
    from codemap import _codemap_core as core

    assert hasattr(core, "scan")
    assert hasattr(core, "build_graph")
    assert hasattr(core, "detect_language")


def test_detect_language_maps_extensions():
    from codemap import _codemap_core as core

    assert core.detect_language("a.py") == "python"
    assert core.detect_language("a.js") == "javascript"
    assert core.detect_language("a.tsx") == "typescript"
    assert core.detect_language("a.rs") == "rust"
    assert core.detect_language("a.go") == "go"
    assert core.detect_language("a.java") == "java"
    assert core.detect_language("a.c") == "c"
    assert core.detect_language("a.hpp") == "cpp"
    assert core.detect_language("a.txt") is None


def test_scan_rejects_non_directory(tmp_path: Path):
    from codemap import _codemap_core as core

    with pytest.raises(ValueError):
        core.scan(str(tmp_path / "nao_existe"))


# --------------------------------------------------------------------------- #
# JavaScript / TypeScript
# --------------------------------------------------------------------------- #


def test_javascript_project(tmp_path: Path):
    _write(
        tmp_path,
        "b.js",
        "export function foo(n) { return n; }\n",
    )
    _write(
        tmp_path,
        "a.js",
        "import { foo } from './b';\n"
        "export function bar(x) { return foo(x); }\n"
        "class Widget { render(y) { return y; } }\n"
        "const helper = (m) => m + 1;\n",
    )

    analyses = analyze_directory(tmp_path)
    by_path = _by_path(analyses)

    a = by_path["a.js"]
    assert a.language == "javascript"
    assert any(i.module == "./b" for i in a.imports)
    assert any(f.name == "bar" for f in a.functions)
    assert any(f.name == "helper" for f in a.functions)
    assert any(c.name == "Widget" for c in a.classes)
    widget = next(c for c in a.classes if c.name == "Widget")
    assert any(m.name == "render" for m in widget.methods)
    assert "foo" in a.calls

    b = by_path["b.js"]
    assert any(f.name == "foo" for f in b.functions)

    # Grafo resolve o import relativo ./b -> b.js
    graph = DependencyGraph.from_analyses(analyses)
    assert Path("b.js") in graph.nodes[Path("a.js")].imports_from


def test_javascript_commonjs_require(tmp_path: Path):
    _write(
        tmp_path,
        "lib/util.js",
        "function helper(x) { return x + 1; }\nmodule.exports = { helper };\n",
    )
    _write(
        tmp_path,
        "app.js",
        "const fs = require('node:fs');\n"
        "const { helper } = require('./lib/util');\n"
        "function main() {\n"
        "    const lazy = require('./lib/util');\n"
        "    return helper(lazy.value);\n"
        "}\n"
        "module.exports = { main };\n",
    )

    analyses = analyze_directory(tmp_path)
    by_path = _by_path(analyses)
    app = by_path["app.js"]
    modules = [i.module for i in app.imports]
    assert "./lib/util" in modules
    # Builtins do Node não viram imports internos.
    assert "node:fs" not in modules

    graph = DependencyGraph.from_analyses(analyses)
    assert Path("lib/util.js") in graph.nodes[Path("app.js")].imports_from


def test_javascript_dynamic_import(tmp_path: Path):
    _write(tmp_path, "lazy.js", "export const value = 1;\n")
    _write(
        tmp_path,
        "main.js",
        "export async function load() { return import('./lazy'); }\n",
    )

    analyses = analyze_directory(tmp_path)
    by_path = _by_path(analyses)
    assert any(i.module == "./lazy" for i in by_path["main.js"].imports)

    graph = DependencyGraph.from_analyses(analyses)
    assert Path("lazy.js") in graph.nodes[Path("main.js")].imports_from


def test_typescript_interfaces_and_types(tmp_path: Path):
    _write(tmp_path, "types.ts", "export type Type = number;\n")
    _write(
        tmp_path,
        "shape.ts",
        "import { Type } from './types';\n"
        "interface Shape { area(): number; move(x: number, y: number): void; }\n"
        "class Circle implements Shape { area(): number { return 0; } }\n"
        "function make(x: number, y: number): Shape { return null as any; }\n",
    )

    analyses = analyze_directory(tmp_path)
    by_path = _by_path(analyses)

    shape = by_path["shape.ts"]
    assert shape.language == "typescript"
    names = {c.name for c in shape.classes}
    assert "Shape" in names
    assert "Circle" in names

    interface = next(c for c in shape.classes if c.name == "Shape")
    method_names = {m.name for m in interface.methods}
    assert "area" in method_names
    assert "move" in method_names

    make = next(f for f in shape.functions if f.name == "make")
    assert make.parameters == ("x", "y")

    graph = DependencyGraph.from_analyses(analyses)
    assert Path("types.ts") in graph.nodes[Path("shape.ts")].imports_from


def test_tsx_project(tmp_path: Path):
    _write(
        tmp_path,
        "Comp.tsx",
        "import React from 'react';\n"
        "export function Comp(props: {name: string}) { return null; }\n"
        "interface Props { name: string; }\n",
    )

    analyses = analyze_directory(tmp_path)
    comp = _by_path(analyses)["Comp.tsx"]
    assert comp.language == "typescript"
    assert any(f.name == "Comp" for f in comp.functions)
    assert any(c.name == "Props" for c in comp.classes)


# --------------------------------------------------------------------------- #
# Rust
# --------------------------------------------------------------------------- #


def test_rust_project(tmp_path: Path):
    _write(
        tmp_path,
        "util.rs",
        "pub fn helper(x: i32) -> i32 { x * 2 }\n"
        "pub struct Point { pub x: i32 }\n"
        "impl Point { pub fn new(x: i32) -> Self { Point { x } } }\n",
    )
    _write(
        tmp_path,
        "app.rs",
        "mod util;\n"
        "use util::helper;\n"
        "fn main() { let p = helper(2); }\n",
    )

    analyses = analyze_directory(tmp_path)
    by_path = _by_path(analyses)

    util = by_path["util.rs"]
    assert util.language == "rust"
    struct_names = {c.name for c in util.classes}
    assert "Point" in struct_names
    point = next(c for c in util.classes if c.name == "Point")
    assert any(m.name == "new" for m in point.methods)
    assert any(f.name == "helper" for f in util.functions)

    app = by_path["app.rs"]
    # `mod util;` e `use util::helper;` apontam para util.rs.
    graph = DependencyGraph.from_analyses(analyses)
    assert Path("util.rs") in graph.nodes[Path("app.rs")].imports_from


# --------------------------------------------------------------------------- #
# Go
# --------------------------------------------------------------------------- #


def test_go_project(tmp_path: Path):
    _write(
        tmp_path,
        "server.go",
        "package main\n"
        "type Server struct { Port int }\n"
        "func (s *Server) Start() { }\n",
    )
    _write(
        tmp_path,
        "main.go",
        "package main\n"
        "func main() { s := Server{}; s.Start() }\n",
    )

    analyses = analyze_directory(tmp_path)
    by_path = _by_path(analyses)

    server = by_path["server.go"]
    assert server.language == "go"
    names = {c.name for c in server.classes}
    assert "Server" in names
    server_cls = next(c for c in server.classes if c.name == "Server")
    assert any(m.name == "Start" for m in server_cls.methods)

    main = by_path["main.go"]
    assert any(f.name == "main" for f in main.functions)


# --------------------------------------------------------------------------- #
# Java
# --------------------------------------------------------------------------- #


def test_java_project(tmp_path: Path):
    _write(
        tmp_path,
        "Service.java",
        "package app;\n"
        "public class Service {\n"
        "    public int add(int a, int b) { return a + b; }\n"
        "}\n"
        "interface Runnable2 { void run(); }\n",
    )

    analyses = analyze_directory(tmp_path)
    service = _by_path(analyses)["Service.java"]
    assert service.language == "java"

    names = {c.name for c in service.classes}
    assert "Service" in names
    assert "Runnable2" in names

    svc = next(c for c in service.classes if c.name == "Service")
    add = next(m for m in svc.methods if m.name == "add")
    assert add.parameters == ("a", "b")


def test_java_import_resolution(tmp_path: Path):
    _write(
        tmp_path,
        "Helper.java",
        "public class Helper { public static void go() {} }\n",
    )
    _write(
        tmp_path,
        "Main.java",
        "import app.Helper;\npublic class Main { public static void main(String[] a) { Helper.go(); } }\n",
    )

    analyses = analyze_directory(tmp_path)
    main = _by_path(analyses)["Main.java"]
    assert any(i.module == "app.Helper" for i in main.imports)
    # O sufixo `Helper` casa com Helper.java (resolução multi-linguagem).
    graph = DependencyGraph.from_analyses(analyses)
    assert Path("Helper.java") in graph.nodes[Path("Main.java")].imports_from


# --------------------------------------------------------------------------- #
# C / C++
# --------------------------------------------------------------------------- #


def test_c_and_cpp_project(tmp_path: Path):
    _write(
        tmp_path,
        "calc.c",
        "#include \"calc.h\"\n"
        "struct Vec { int x; };\n"
        "int add(int a, int b) { return a + b; }\n",
    )
    _write(tmp_path, "calc.h", "int add(int a, int b);\n")
    _write(
        tmp_path,
        "main.cpp",
        "#include \"calc.h\"\n"
        "namespace app { class Engine { public: void run(); }; }\n"
        "void start();\n",
    )

    analyses = analyze_directory(tmp_path)
    by_path = _by_path(analyses)

    calc = by_path["calc.c"]
    assert calc.language == "c"
    assert any(c.name == "Vec" for c in calc.classes)
    add = next(f for f in calc.functions if f.name == "add")
    assert add.parameters == ("a", "b")
    assert any(i.module.startswith("include:") for i in calc.imports)

    main = by_path["main.cpp"]
    assert main.language == "cpp"
    assert any(i.module == "include:calc.h" for i in main.imports)
    # `#include "calc.h"` deve resolver para calc.h.
    graph = DependencyGraph.from_analyses(analyses)
    assert Path("calc.h") in graph.nodes[Path("main.cpp")].imports_from


# --------------------------------------------------------------------------- #
# Repositório misto
# --------------------------------------------------------------------------- #


def test_mixed_repository(tmp_path: Path):
    _write(tmp_path, "app.py", "from lib import x\n\ndef main():\n    return x\n")
    _write(tmp_path, "lib.py", "x = 1\n")
    _write(tmp_path, "web.js", "export function boot() {}\n")
    _write(tmp_path, "core.rs", "pub fn run() {}\n")
    _write(tmp_path, "svc.go", "package main\nfunc Serve() {}\n")
    _write(tmp_path, "Api.java", "public class Api {}\n")
    _write(tmp_path, "nat.c", "int native_fn(void) { return 0; }\n")

    analyses = analyze_directory(tmp_path)
    languages = {a.language for a in analyses}
    assert {"python", "javascript", "rust", "go", "java", "c"} <= languages

    # Todos os arquivos aparecem no grafo.
    graph = DependencyGraph.from_analyses(analyses)
    assert Path("app.py") in graph.nodes
    assert Path("core.rs") in graph.nodes
    assert Path("svc.go") in graph.nodes
    assert Path("Api.java") in graph.nodes
    assert Path("nat.c") in graph.nodes

    # O import Python continua resolvendo no projeto misto.
    assert Path("lib.py") in graph.nodes[Path("app.py")].imports_from


def test_ignored_directories_multilang(tmp_path: Path):
    _write(tmp_path, "keep.js", "export function ok() {}\n")
    # Todos estes diretórios devem ser ignorados.
    for ignored in ("node_modules", "target", "__pycache__", "dist", "build", ".venv"):
        _write(tmp_path / ignored, "ignored.js", "export function nope() {}\n")
        _write(tmp_path / ignored, "ignored.rs", "pub fn nope() {}\n")

    analyses = analyze_directory(tmp_path)
    paths = {a.path.as_posix() for a in analyses}
    assert paths == {"keep.js"}


def test_native_and_python_contract_parity(tmp_path: Path):
    """A análise nativa preserva o contrato do dataclass FileAnalysis."""
    _write(tmp_path, "mod.py", "def f(a, b=1):\n    return a\n\nclass C:\n    def m(self):\n        pass\n")

    analyses = analyze_directory(tmp_path)
    analysis = _by_path(analyses)["mod.py"]
    assert isinstance(analysis, FileAnalysis)
    assert analysis.path == Path("mod.py")
    assert analysis.language == "python"
    assert analysis.functions[0].name == "f"
    assert analysis.functions[0].parameters == ("a", "b")
    assert analysis.classes[0].name == "C"
    assert analysis.classes[0].methods[0].name == "m"


def test_syntax_error_reports_language(tmp_path: Path):
    _write(tmp_path, "broken.js", "function ( { return }\n")
    analyses = analyze_directory(tmp_path)
    broken = _by_path(analyses)["broken.js"]
    assert broken.language == "javascript"
    assert broken.error is not None
