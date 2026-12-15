"""Sub-agente Arquiteto: resumo de módulos e análise estrutural.

Monta um contexto enxuto a partir do :class:`~codemap.graph.DependencyGraph` e
da lista de :class:`~codemap.analyzer.FileAnalysis` — sem enviar o código-fonte
inteiro de arquivos gigantes — e produz um relatório arquitetural em Markdown.
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

from codemap.agents.base import BaseAgent
from codemap.analyzer import FileAnalysis
from codemap.graph import DependencyGraph

#: Número máximo de arquivos detalhados no contexto (os mais críticos).
MAX_DETAILED_FILES = 30
#: Número de arquivos listados por score na seção de acoplamento.
TOP_COUPLING = 8
#: Número máximo de ciclos listados no contexto.
MAX_CYCLES = 15


def _find_cycles(graph: DependencyGraph) -> list[list[Path]]:
    """Detecta ciclos de importação via SCCs (algoritmo de Tarjan iterativo).

    Retorna a lista de componentes fortemente conexas com mais de um nó, cada
    uma representando um ciclo de dependências.
    """
    index: dict[Path, int] = {}
    lowlink: dict[Path, int] = {}
    on_stack: set[Path] = set()
    stack: list[Path] = []
    counter = 0
    components: list[list[Path]] = []

    for start in graph.nodes:
        if start in index:
            continue
        work: list[tuple[Path, int]] = [(start, 0)]
        while work:
            node, child_idx = work[-1]
            if child_idx == 0:
                index[node] = lowlink[node] = counter
                counter += 1
                stack.append(node)
                on_stack.add(node)

            children = sorted(graph.nodes[node].imports_from)
            if child_idx < len(children):
                work[-1] = (node, child_idx + 1)
                child = children[child_idx]
                if child not in index:
                    work.append((child, 0))
                elif child in on_stack:
                    lowlink[node] = min(lowlink[node], index[child])
            else:
                work.pop()
                if work:
                    parent = work[-1][0]
                    lowlink[parent] = min(lowlink[parent], lowlink[node])
                if lowlink[node] == index[node]:
                    component: list[Path] = []
                    while True:
                        member = stack.pop()
                        on_stack.discard(member)
                        component.append(member)
                        if member == node:
                            break
                    if len(component) > 1:
                        components.append(sorted(component))

    components.sort(key=lambda c: (-len(c), str(c[0])))
    return components


class ArchitectAgent(BaseAgent):
    """Gera um relatório arquitetural a partir do grafo de dependências."""

    system_prompt = (
        "Você é um arquiteto de software sênior especializado em Python. "
        "Analise a estrutura de módulos fornecida e produza um relatório em "
        "português do Brasil, em Markdown, com exatamente estas seções:\n"
        "## Papel de cada módulo\n"
        "## Fluxo principal da aplicação\n"
        "## Alertas de acoplamento e ciclos\n"
        "Baseie-se apenas no contexto fornecido; não invente arquivos, classes "
        "ou dependências. Seja objetivo e cite os caminhos reais dos arquivos."
    )

    def run(self, graph: DependencyGraph, analyses: Sequence[FileAnalysis]) -> str:
        context = self.build_context(graph, analyses)
        prompt = (
            "A seguir está a estrutura estática de um projeto Python, extraída "
            "por análise de AST: arquivos, classes, funções, conexões de import "
            "e ciclos detectados.\n\n"
            f"{context}\n\n"
            "Explique o papel de cada módulo, descreva o fluxo principal de "
            "execução (a partir dos pontos de entrada, isto é, arquivos que "
            "nada importa internamente) e destaque alertas de acoplamento "
            "excessivo ou dependências circulares."
        )
        return self._call_llm(prompt)

    # -- Montagem do contexto ---------------------------------------------- #

    def build_context(
        self, graph: DependencyGraph, analyses: Sequence[FileAnalysis]
    ) -> str:
        by_path = {a.path: a for a in analyses}
        nodes = graph.sorted_nodes()

        detailed = [n for n in nodes if n.criticality_score > 0][:MAX_DETAILED_FILES]
        detailed_paths = {n.path for n in detailed}
        remaining = [n for n in nodes if n.path not in detailed_paths]

        sections: list[str] = []
        sections.append(self._module_section(detailed, by_path))
        if remaining:
            sections.append(self._summary_only_section(remaining))
        sections.append(self._cycles_section(graph))
        sections.append(self._coupling_section(graph))
        return "\n\n".join(sections)

    @staticmethod
    def _describe_analysis(analysis: FileAnalysis | None) -> str:
        if analysis is None:
            return "    (sem análise estática disponível)"
        if analysis.error:
            return f"    ATENÇÃO: arquivo não analisável ({analysis.error})"

        lines: list[str] = []
        for cls in analysis.classes:
            methods = ", ".join(m.name for m in cls.methods) or "sem métodos"
            lines.append(f"    class {cls.name} (métodos: {methods})")
        for fn in analysis.functions:
            params = ", ".join(fn.parameters)
            lines.append(f"    def {fn.name}({params})")
        if not lines:
            lines.append("    (sem classes ou funções de nível superior)")
        return "\n".join(lines)

    def _module_section(self, nodes, by_path) -> str:
        lines = ["## Estrutura detalhada dos módulos mais relevantes", ""]
        for node in nodes:
            analysis = by_path.get(node.path)
            lines.append(f"### {node.path} (criticidade {node.criticality_score:.1f})")
            imports_from = ", ".join(sorted(str(p) for p in node.imports_from)) or "nenhum"
            imported_by = ", ".join(sorted(str(p) for p in node.imported_by)) or "nenhum"
            lines.append(f"  importa internamente: {imports_from}")
            lines.append(f"  é importado por: {imported_by}")
            lines.append(f"  dependentes transitivos: {node.transitive_dependents}")
            lines.append(self._describe_analysis(analysis))
            lines.append("")
        return "\n".join(lines)

    @staticmethod
    def _summary_only_section(nodes) -> str:
        lines = ["## Demais módulos (apenas listagem)", ""]
        for node in nodes:
            lines.append(
                f"- {node.path} (criticidade {node.criticality_score:.1f}, "
                f"{len(node.imported_by)} dependentes diretos)"
            )
        return "\n".join(lines)

    @staticmethod
    def _cycles_section(graph: DependencyGraph) -> str:
        cycles = _find_cycles(graph)
        lines = ["## Ciclos de importação detectados", ""]
        if not cycles:
            lines.append("Nenhum ciclo de importação foi detectado no grafo.")
            return "\n".join(lines)
        for i, cycle in enumerate(cycles[:MAX_CYCLES], start=1):
            joined = " -> ".join(str(p) for p in cycle)
            lines.append(f"Ciclo {i} ({len(cycle)} arquivos): {joined}")
        if len(cycles) > MAX_CYCLES:
            lines.append(f"... e mais {len(cycles) - MAX_CYCLES} ciclos omitidos.")
        return "\n".join(lines)

    @staticmethod
    def _coupling_section(graph: DependencyGraph) -> str:
        nodes = list(graph.nodes.values())
        most_imported = sorted(
            nodes, key=lambda n: (-len(n.imported_by), str(n.path))
        )[:TOP_COUPLING]
        most_importing = sorted(
            nodes, key=lambda n: (-len(n.imports_from), str(n.path))
        )[:TOP_COUPLING]

        lines = ["## Indicadores de acoplamento", "", "Mais importados (hubs):"]
        for node in most_imported:
            lines.append(f"- {node.path}: {len(node.imported_by)} dependentes diretos")
        lines.append("")
        lines.append("Mais importadores (fan-out):")
        for node in most_importing:
            lines.append(f"- {node.path}: importa {len(node.imports_from)} arquivos")
        return "\n".join(lines)
