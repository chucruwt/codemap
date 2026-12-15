from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from codemap.analyzer import FileAnalysis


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
    def from_analyses(cls, analyses: Sequence[FileAnalysis]) -> DependencyGraph:
        graph = cls()
        # Primeiro cria todos os nós
        for analysis in analyses:
            graph.nodes[analysis.path] = FileNode(path=analysis.path)

        path_set = set(graph.nodes.keys())

        for analysis in analyses:
            importer = analysis.path
            for imp in analysis.imports:
                targets = cls._resolve_import_targets(importer, imp, path_set)
                for target in targets:
                    if target != importer and target in graph.nodes:
                        graph.nodes[importer].imports_from.add(target)
                        graph.nodes[target].imported_by.add(importer)

        graph._calculate_criticality()
        return graph

    @staticmethod
    def _resolve_import_targets(importer: Path, imp, existing_paths: set[Path]) -> set[Path]:
        targets: set[Path] = set()

        if imp.level > 0:
            # Import relativo
            # level=1 significa o diretório atual, level=2 o pai, etc.
            # Parts do importer: se importer for a/b/c.py, parent(1) é a/b, parent(2) é a
            base_dir = importer
            for _ in range(imp.level):
                base_dir = base_dir.parent

            if imp.module:
                mod_parts = imp.module.split(".")
                target_dir = base_dir.joinpath(*mod_parts)
                # Candidatos: target_dir.py, target_dir/__init__.py
                for cand in (target_dir.with_suffix(".py"), target_dir / "__init__.py"):
                    if cand in existing_paths:
                        targets.add(cand)

                # Se houver nomes importados (ex: from .sub import func)
                for name in imp.names:
                    if name == "*":
                        continue
                    name_path = target_dir / f"{name}.py"
                    if name_path in existing_paths:
                        targets.add(name_path)
            else:
                # from . import name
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
            # Import absoluto (ex: import utils, from utils import helper, from pkg.sub import mod)
            if not imp.module:
                return targets

            mod_parts = imp.module.split(".")
            
            # Tentar correspondências na raiz do projeto
            # 1. mod_parts como arquivo ou pacote na raiz
            curr = Path(".")
            for part in mod_parts:
                curr = curr / part

            for cand in (curr.with_suffix(".py"), curr / "__init__.py"):
                if cand in existing_paths:
                    targets.add(cand)

            # 2. Verificar se o último nome pode ser um subarquivo dentro do módulo
            if len(mod_parts) > 1:
                parent_mod = Path(*mod_parts[:-1])
                sub_name = mod_parts[-1]
                sub_cand = parent_mod / f"{sub_name}.py"
                if sub_cand in existing_paths:
                    targets.add(sub_cand)

            # 3. Se houver names (from module import name)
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

    def _calculate_criticality(self) -> None:
        # Calcular transitividade para cada nó
        for path, node in self.nodes.items():
            # Fechada transitiva de dependent_by (reversa)
            visited: set[Path] = set()
            queue = list(node.imported_by)
            for q in queue:
                visited.add(q)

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

    def sorted_nodes(self) -> list[FileNode]:
        # Ordenar por criticidade descrescente, depois diretos, depois caminho alfabético
        return sorted(
            self.nodes.values(),
            key=lambda n: (-n.criticality_score, -len(n.imported_by), str(n.path))
        )

    @property
    def edge_count(self) -> int:
        return sum(len(node.imports_from) for node in self.nodes.values())
