"""Grafo de dependências e criticidade (Fase 4, v2.0).

A resolução de imports internos, o fecho transitivo de dependentes e o cálculo
de ``criticality_score`` são delegados ao motor nativo
(``codemap._codemap_core.build_graph``). As classes públicas
(:class:`FileNode`, :class:`DependencyGraph`) e suas assinaturas permanecem
**idênticas** às da Fase 1, garantindo compatibilidade com os sub-agentes
(``codemap/agents/``), a CLI (``codemap/cli.py``) e o dashboard
(``codemap/visualizer.py``).

Fórmula (inalterada):
    ``criticality_score = round(diretos + 0.5 * indiretos, 2)``
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

from codemap.analyzer import FileAnalysis

try:  # pragma: no cover - depende da extensão compilada
    from codemap import _codemap_core as _core

    _NATIVE_AVAILABLE = True
except ImportError:  # pragma: no cover - fallback puro-Python
    _core = None
    _NATIVE_AVAILABLE = False


@dataclass
class FileNode:
    path: Path
    imports_from: set[Path] = field(default_factory=set)
    imported_by: set[Path] = field(default_factory=set)
    criticality_score: float = 0.0
    transitive_dependents: int = 0


@dataclass
class DependencyGraph:
    nodes: dict[Path, FileNode] = field(default_factory=dict)

    @classmethod
    def from_analyses(cls, analyses: Sequence[FileAnalysis]) -> "DependencyGraph":
        graph = cls()
        # Cria todos os nós primeiro (mesmo os isolados/erro).
        for analysis in analyses:
            graph.nodes[analysis.path] = FileNode(path=analysis.path)

        if _NATIVE_AVAILABLE:
            graph._build_via_native(analyses)
        else:  # pragma: no cover - fallback raro
            graph._build_python(analyses)

        return graph

    # -- Motor nativo ------------------------------------------------------- #

    def _build_via_native(self, analyses: Sequence[FileAnalysis]) -> None:
        payload = json.dumps(
            {
                "analyses": [
                    {
                        "path": a.path.as_posix(),
                        "language": a.language,
                        "imports": [
                            {
                                "module": imp.module,
                                "names": list(imp.names),
                                "level": imp.level,
                                "line": imp.line,
                            }
                            for imp in a.imports
                        ],
                        "classes": [],
                        "functions": [],
                        "calls": [],
                        "error": a.error,
                    }
                    for a in analyses
                ]
            }
        )
        data = json.loads(_core.build_graph(payload))

        for node_data in data["nodes"]:
            path = Path(node_data["path"])
            if path not in self.nodes:
                self.nodes[path] = FileNode(path=path)
            node = self.nodes[path]
            node.imports_from = {Path(p) for p in node_data["imports_from"]}
            node.imported_by = {Path(p) for p in node_data["imported_by"]}
            node.transitive_dependents = node_data["transitive_dependents"]
            node.criticality_score = node_data["criticality_score"]

    # -- Fallback puro-Python (Fase 1) ------------------------------------- #

    def _build_python(self, analyses: Sequence[FileAnalysis]) -> None:  # pragma: no cover
        path_set = set(self.nodes.keys())
        for analysis in analyses:
            importer = analysis.path
            for imp in analysis.imports:
                for target in self._resolve_import_targets(importer, imp, path_set):
                    if target != importer and target in self.nodes:
                        self.nodes[importer].imports_from.add(target)
                        self.nodes[target].imported_by.add(importer)
        self._calculate_criticality()

    @staticmethod
    def _resolve_import_targets(  # pragma: no cover - reflexo do motor nativo
        importer: Path, imp, existing_paths: set[Path]
    ) -> set[Path]:
        targets: set[Path] = set()

        if imp.level > 0:
            base_dir = importer
            for _ in range(imp.level):
                base_dir = base_dir.parent

            if imp.module:
                mod_parts = imp.module.split(".")
                target_dir = base_dir.joinpath(*mod_parts)
                for cand in (target_dir.with_suffix(".py"), target_dir / "__init__.py"):
                    if cand in existing_paths:
                        targets.add(cand)
                for name in imp.names:
                    if name == "*":
                        continue
                    name_path = target_dir / f"{name}.py"
                    if name_path in existing_paths:
                        targets.add(name_path)
            else:
                for name in imp.names:
                    if name == "*":
                        continue
                    name_path = base_dir / f"{name}.py"
                    if name_path in existing_paths:
                        targets.add(name_path)
                    init_path = base_dir / name / "__init__.py"
                    if init_path in existing_paths:
                        targets.add(init_path)
        else:
            if not imp.module:
                return targets
            mod_parts = imp.module.split(".")
            curr = Path(".")
            for part in mod_parts:
                curr = curr / part
            for cand in (curr.with_suffix(".py"), curr / "__init__.py"):
                if cand in existing_paths:
                    targets.add(cand)
            if len(mod_parts) > 1:
                parent_mod = Path(*mod_parts[:-1])
                sub_name = mod_parts[-1]
                sub_cand = parent_mod / f"{sub_name}.py"
                if sub_cand in existing_paths:
                    targets.add(sub_cand)
            for name in imp.names:
                if name == "*":
                    continue
                name_cand = curr / f"{name}.py"
                if name_cand in existing_paths:
                    targets.add(name_cand)
                name_pkg_cand = curr / name / "__init__.py"
                if name_pkg_cand in existing_paths:
                    targets.add(name_pkg_cand)

        return targets

    def _calculate_criticality(self) -> None:  # pragma: no cover
        for path, node in self.nodes.items():
            visited: set[Path] = set(node.imported_by)
            queue = list(node.imported_by)
            idx = 0
            while idx < len(queue):
                current = queue[idx]
                idx += 1
                if current in self.nodes:
                    for dep in self.nodes[current].imported_by:
                        if dep not in visited:
                            visited.add(dep)
                            queue.append(dep)
            diretos = len(node.imported_by)
            indiretos = len(visited) - diretos
            node.transitive_dependents = len(visited)
            node.criticality_score = round(diretos + 0.5 * indiretos, 2)

    # -- API pública (inalterada) ------------------------------------------ #

    def sorted_nodes(self) -> list[FileNode]:
        return sorted(
            self.nodes.values(),
            key=lambda n: (-n.criticality_score, -len(n.imported_by), str(n.path)),
        )

    @property
    def edge_count(self) -> int:
        return sum(len(node.imports_from) for node in self.nodes.values())
