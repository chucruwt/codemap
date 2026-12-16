"""Análise estática multi-linguagem (Fase 4, v2.0).

O trabalho pesado é delegado à extensão nativa ``codemap._codemap_core``
(Rust + Tree-sitter), que varre o projeto em paralelo e devolve JSON. Aqui os
dataclasses públicos (:class:`FileAnalysis`, :class:`ClassInfo`,
:class:`FunctionInfo`, :class:`ImportInfo`) são reconstruídos a partir desse
JSON, mantendo **contrato idêntico** ao analisador Python anterior.

Se a extensão nativa não estiver disponível (ex.: ambiente sem build), há um
fallback puro-Python para arquivos ``.py`` que preserva o comportamento da
Fase 1.
"""

from __future__ import annotations

import ast
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# --------------------------------------------------------------------------- #
# Contratos públicos (inalterados)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class FunctionInfo:
    name: str
    parameters: tuple[str, ...]
    line_start: int
    line_end: int


@dataclass(frozen=True)
class ClassInfo:
    name: str
    methods: tuple[FunctionInfo, ...]
    line_start: int
    line_end: int


@dataclass(frozen=True)
class ImportInfo:
    module: str
    names: tuple[str, ...]
    level: int
    line: int


@dataclass(frozen=True)
class FileAnalysis:
    path: Path
    imports: tuple[ImportInfo, ...] = field(default_factory=tuple)
    classes: tuple[ClassInfo, ...] = field(default_factory=tuple)
    functions: tuple[FunctionInfo, ...] = field(default_factory=tuple)
    calls: tuple[str, ...] = field(default_factory=tuple)
    error: str | None = None
    #: Linguagem detectada (``python``, ``javascript``, ``rust``, ...).
    language: str = "python"


IGNORED_DIRS = {
    ".git",
    "__pycache__",
    "venv",
    ".venv",
    "env",
    "node_modules",
    "target",
    "build",
    "dist",
}

#: Extensões reconhecidas pelo motor nativo.
SUPPORTED_EXTENSIONS = {
    ".py", ".pyi",
    ".js", ".jsx", ".mjs", ".cjs",
    ".ts", ".tsx", ".mts", ".cts",
    ".rs",
    ".go",
    ".java",
    ".c", ".h", ".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx",
}


# --------------------------------------------------------------------------- #
# Ponte para a extensão nativa
# --------------------------------------------------------------------------- #

try:  # pragma: no cover - depende da extensão compilada
    from codemap import _codemap_core as _core

    _NATIVE_AVAILABLE = True
except ImportError:  # pragma: no cover - fallback puro-Python
    _core = None
    _NATIVE_AVAILABLE = False


def _reconstruct(payload: dict[str, Any]) -> FileAnalysis:
    """Reconstrói um :class:`FileAnalysis` a partir do JSON do motor nativo."""
    classes = tuple(
        ClassInfo(
            name=c["name"],
            methods=tuple(
                FunctionInfo(
                    name=m["name"],
                    parameters=tuple(m["parameters"]),
                    line_start=m["line_start"],
                    line_end=m["line_end"],
                )
                for m in c["methods"]
            ),
            line_start=c["line_start"],
            line_end=c["line_end"],
        )
        for c in payload.get("classes", ())
    )
    functions = tuple(
        FunctionInfo(
            name=f["name"],
            parameters=tuple(f["parameters"]),
            line_start=f["line_start"],
            line_end=f["line_end"],
        )
        for f in payload.get("functions", ())
    )
    imports = tuple(
        ImportInfo(
            module=i["module"],
            names=tuple(i["names"]),
            level=i["level"],
            line=i["line"],
        )
        for i in payload.get("imports", ())
    )
    return FileAnalysis(
        path=Path(payload["path"]),
        imports=imports,
        classes=classes,
        functions=functions,
        calls=tuple(payload.get("calls", ())),
        error=payload.get("error"),
        language=payload.get("language") or "python",
    )


def analyze_directory(root_path: Path) -> list[FileAnalysis]:
    """Analisa recursivamente todos os arquivos suportados em ``root_path``.

    Usa o motor nativo (Rust + Tree-sitter) quando disponível; caso contrário,
    cai no analisador puro-Python (apenas ``.py``).
    """
    root = Path(root_path).resolve()
    if not root.is_dir():
        raise NotADirectoryError(f"O caminho {root} não é um diretório válido.")

    if _NATIVE_AVAILABLE:
        raw = _core.scan(str(root))
        data = json.loads(raw)
        analyses = [_reconstruct(item) for item in data["analyses"]]
        analyses.sort(key=lambda a: str(a.path))
        return analyses

    return _analyze_directory_python(root)


def analyze_file(path: Path, root: Path) -> FileAnalysis:
    """Analisa um único arquivo, mantendo o contrato da Fase 1.

    Delega ao motor nativo quando possível; o fallback cobre apenas ``.py``.
    """
    root = Path(root).resolve()
    path = Path(path)

    if _NATIVE_AVAILABLE:
        # O motor nativo varre diretórios; para um arquivo isolado, varremos o
        # diretório-pai e filtramos o caminho relativo correspondente.
        rel = path.resolve().relative_to(root)
        for analysis in analyze_directory(root):
            if analysis.path == rel:
                return analysis
        return FileAnalysis(path=rel, error="Arquivo não analisado", language="")

    return _analyze_file_python(path, root)


# --------------------------------------------------------------------------- #
# Fallback puro-Python (Fase 1) — apenas .py
# --------------------------------------------------------------------------- #


def _extract_parameters(node: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[str, ...]:
    params: list[str] = []
    args = node.args

    for arg in args.posonlyargs:
        params.append(arg.arg)
    if args.posonlyargs:
        params.append("/")

    for arg in args.args:
        params.append(arg.arg)

    if args.vararg:
        params.append(f"*{args.vararg.arg}")

    for arg in args.kwonlyargs:
        params.append(arg.arg)

    if args.kwarg:
        params.append(f"**{args.kwarg.arg}")

    return tuple(params)


def _extract_function_info(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
) -> FunctionInfo:
    return FunctionInfo(
        name=node.name,
        parameters=_extract_parameters(node),
        line_start=getattr(node, "lineno", 1),
        line_end=getattr(node, "end_lineno", getattr(node, "lineno", 1)),
    )


def _analyze_file_python(path: Path, root: Path) -> FileAnalysis:
    try:
        content = path.read_bytes()
    except (OSError, UnicodeDecodeError) as e:
        return FileAnalysis(path=path.relative_to(root), error=f"Erro de leitura: {e}")

    try:
        tree = ast.parse(content, filename=str(path))
    except SyntaxError as e:
        return FileAnalysis(
            path=path.relative_to(root),
            error=f"SyntaxError na linha {e.lineno or 1}: {e.text or str(e)}",
        )

    imports: list[ImportInfo] = []
    classes: list[ClassInfo] = []
    functions: list[FunctionInfo] = []
    calls_set: set[str] = set()

    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(
                    ImportInfo(module=alias.name, names=(), level=0, line=getattr(node, "lineno", 1))
                )
        elif isinstance(node, ast.ImportFrom):
            imports.append(
                ImportInfo(
                    module=node.module or "",
                    names=tuple(a.name for a in node.names),
                    level=node.level or 0,
                    line=getattr(node, "lineno", 1),
                )
            )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.append(_extract_function_info(node))
        elif isinstance(node, ast.ClassDef):
            methods = tuple(
                _extract_function_info(sub)
                for sub in node.body
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef))
            )
            classes.append(
                ClassInfo(
                    name=node.name,
                    methods=methods,
                    line_start=getattr(node, "lineno", 1),
                    line_end=getattr(node, "end_lineno", getattr(node, "lineno", 1)),
                )
            )

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            try:
                call_str = ast.unparse(node.func)
                if call_str:
                    calls_set.add(call_str)
            except Exception:
                pass

    return FileAnalysis(
        path=path.relative_to(root),
        imports=tuple(imports),
        classes=tuple(classes),
        functions=tuple(functions),
        calls=tuple(sorted(calls_set)),
        language="python",
    )


def _analyze_directory_python(root: Path) -> list[FileAnalysis]:
    analyses: list[FileAnalysis] = []
    for root_dir, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in IGNORED_DIRS]
        current_dir = Path(root_dir)
        for file in sorted(files):
            if file.endswith(".py"):
                analyses.append(_analyze_file_python(current_dir / file, root))
    analyses.sort(key=lambda a: str(a.path))
    return analyses
