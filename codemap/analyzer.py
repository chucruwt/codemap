from __future__ import annotations

import ast
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence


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


IGNORED_DIRS = {
    ".git",
    "__pycache__",
    "venv",
    ".venv",
    "env",
    "node_modules",
    "build",
    "dist",
}


def _extract_parameters(node: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[str, ...]:
    params: list[str] = []
    args = node.args

    # Positional or keyword arguments
    defaults_offset = len(args.args) - len(args.defaults)
    for i, arg in enumerate(args.args):
        p_name = arg.arg
        # check default
        default_idx = i - defaults_offset
        if default_idx >= 0:
            p_name += "=..."
        params.append(p_name)

    # Positional only
    posonly_defaults_offset = len(args.posonlyargs) - len(args.defaults) # Python handling of defaults might vary, keep simple:
    # Actually posonlyargs can have defaults in Python 3.8+
    # Let's inspect posonlyargs properly
    pos_defaults_offset = len(args.posonlyargs) - len(args.defaults) # simplified
    # To be extremely robust:
    all_defaults = args.defaults
    num_defaults = len(all_defaults)
    total_args = len(args.posonlyargs) + len(args.args)
    # Let's build a simpler representation of parameters
    params = []
    for arg in args.posonlyargs:
        params.append(arg.arg)
    if args.posonlyargs:
        params.append("/")

    for i, arg in enumerate(args.args):
        params.append(arg.arg)

    if args.vararg:
        params.append(f"*{args.vararg.arg}")

    for arg in args.kwonlyargs:
        params.append(arg.arg)

    if args.kwarg:
        params.append(f"**{args.kwarg.arg}")

    return tuple(params)


def _extract_function_info(node: ast.FunctionDef | ast.AsyncFunctionDef) -> FunctionInfo:
    return FunctionInfo(
        name=node.name,
        parameters=_extract_parameters(node),
        line_start=node.lineno if hasattr(node, "lineno") else 1,
        line_end=node.end_lineno if hasattr(node, "end_lineno") else (node.lineno if hasattr(node, "lineno") else 1),
    )


def analyze_file(path: Path, root: Path) -> FileAnalysis:
    try:
        content = path.read_bytes()
    except (OSError, UnicodeDecodeError) as e:
        rel_path = path.relative_to(root)
        return FileAnalysis(path=rel_path, error=f"Erro de leitura: {e}")

    try:
        tree = ast.parse(content, filename=str(path))
    except SyntaxError as e:
        rel_path = path.relative_to(root)
        return FileAnalysis(
            path=rel_path,
            error=f"SyntaxError na linha {e.lineno or 1}: {e.text or str(e)}"
        )

    imports: list[ImportInfo] = []
    classes: list[ClassInfo] = []
    functions: list[FunctionInfo] = []
    calls_set: set[str] = set()

    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(
                    ImportInfo(
                        module=alias.name,
                        names=(),
                        level=0,
                        line=node.lineno if hasattr(node, "lineno") else 1,
                    )
                )
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            lvl = node.level or 0
            names = tuple(alias.name for alias in node.names)
            imports.append(
                ImportInfo(
                    module=mod,
                    names=names,
                    level=lvl,
                    line=node.lineno if hasattr(node, "lineno") else 1,
                )
            )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.append(_extract_function_info(node))
        elif isinstance(node, ast.ClassDef):
            methods: list[FunctionInfo] = []
            for subnode in node.body:
                if isinstance(subnode, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    methods.append(_extract_function_info(subnode))
            classes.append(
                ClassInfo(
                    name=node.name,
                    methods=tuple(methods),
                    line_start=node.lineno if hasattr(node, "lineno") else 1,
                    line_end=node.end_lineno if hasattr(node, "end_lineno") else (node.lineno if hasattr(node, "lineno") else 1),
                )
            )

    # Extrair chamadas de função via ast.walk
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            try:
                call_str = ast.unparse(node.func)
                if call_str:
                    calls_set.add(call_str)
            except Exception:
                pass

    rel_path = path.relative_to(root)
    return FileAnalysis(
        path=rel_path,
        imports=tuple(imports),
        classes=tuple(classes),
        functions=tuple(functions),
        calls=tuple(sorted(calls_set)),
    )


def analyze_directory(root_path: Path) -> list[FileAnalysis]:
    root = root_path.resolve()
    if not root.is_dir():
        raise NotADirectoryError(f"O caminho {root} não é um diretório válido.")

    analyses: list[FileAnalysis] = []
    for root_dir, dirs, files in os.walk(root):
        # Modificar dirs in-place para podar diretórios ignorados
        dirs[:] = [d for d in dirs if d not in IGNORED_DIRS]

        current_dir = Path(root_dir)
        for file in sorted(files):
            if file.endswith(".py"):
                file_path = current_dir / file
                analysis = analyze_file(file_path, root)
                analyses.append(analysis)

    # Ordenar por caminho relativo
    analyses.sort(key=lambda a: str(a.path))
    return analyses
