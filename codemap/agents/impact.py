"""Sub-agente de Impacto: previsão de quebra nos dependentes reais.

Dado um arquivo-alvo, o agente lê o código do alvo e apenas o código dos
arquivos listados em ``imported_by`` (dependentes diretos) no
:class:`~codemap.graph.DependencyGraph`, e prevê o que pode quebrar em cada
dependente caso as assinaturas ou retornos do alvo sejam alterados.
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

from codemap.agents.base import (
    BaseAgent,
    MAX_CONTEXT_CHARS,
    MAX_FILE_CHARS,
    format_code_blocks,
    read_file_snippet,
)
from codemap.analyzer import FileAnalysis
from codemap.graph import DependencyGraph


class ImpactAgent(BaseAgent):
    """Analisa o impacto da alteração de um arquivo sobre seus dependentes."""

    system_prompt = (
        "Você é um engenheiro de software sênior especializado em Python. "
        "Sua tarefa é prever o impacto de alterar a API pública de um arquivo "
        "sobre os arquivos que o importam diretamente. Responda em português "
        "do Brasil, em Markdown, com as seções:\n"
        "## Superfície pública do arquivo-alvo\n"
        "## Riscos de quebra nos dependentes diretos\n"
        "## Check-list para refatoração segura\n"
        "Baseie-se apenas no código fornecido; não invente dependentes que não "
        "apareçam no contexto. Cite arquivos e símbolos reais."
    )

    def run(
        self,
        target_file: Path,
        graph: DependencyGraph,
        analyses: Sequence[FileAnalysis],
    ) -> str:
        target = self._normalize_target(target_file, graph)

        node = graph.nodes[target]
        dependents = sorted(node.imported_by)

        if not dependents:
            return self._no_dependents_report(target)

        context = self.build_context(target, dependents, graph, analyses)
        prompt = (
            f"Arquivo-alvo analisado: `{target}`.\n"
            f"Ele é importado diretamente por {len(dependents)} arquivo(s): "
            f"{', '.join(str(d) for d in dependents)}.\n\n"
            f"{context}\n\n"
            "Suponha que as assinaturas de funções/métodos ou os formatos de "
            "retorno do arquivo-alvo sejam alterados. Explique, por dependente, "
            "quais chamadas específicas quebrariam, com que severidade, e o que "
            "o desenvolvedor deve verificar antes de refatorar."
        )
        return self._call_llm(prompt)

    # -- Normalização do alvo ---------------------------------------------- #

    def _normalize_target(self, target_file: Path, graph: DependencyGraph) -> Path:
        candidate = Path(target_file)
        if candidate.is_absolute():
            try:
                rel = candidate.resolve().relative_to(self.root.resolve())
            except ValueError as exc:
                raise ValueError(
                    f"O arquivo {candidate} está fora do projeto {self.root}."
                ) from exc
        else:
            rel = candidate

        # Aceitar tanto 'codemap/graph.py' quanto 'codemap\graph.py' e normalizar.
        rel = Path(*[p for p in rel.parts if p not in (".", "")])

        if rel in graph.nodes:
            return rel

        # Tentar casar por sufixo para tolerar caminhos parciais (ex.: graph.py).
        suffix_matches = [p for p in graph.nodes if str(p).endswith(str(rel))]
        if len(suffix_matches) == 1:
            return suffix_matches[0]

        available = ", ".join(sorted(str(p) for p in graph.nodes)[:20])
        hint = f" Candidatos conhecidos: {available}." if available else ""
        raise ValueError(
            f"O arquivo '{target_file}' não faz parte do grafo analisado em "
            f"{self.root}.{hint}"
        )

    # -- Contexto ---------------------------------------------------------- #

    def build_context(
        self,
        target: Path,
        dependents: Sequence[Path],
        graph: DependencyGraph,
        analyses: Sequence[FileAnalysis],
    ) -> str:
        by_path = {a.path: a for a in analyses}

        labels: list[str] = [f"ARQUIVO-ALVO: {target}"]
        bodies: list[str] = [read_file_snippet(self.root, target, max_chars=MAX_FILE_CHARS)]

        used_symbols = self._imported_symbols(target, dependents, by_path)
        for dependent in dependents:
            symbols = used_symbols.get(dependent)
            if symbols:
                labels.append(
                    f"DEPENDENTE DIRETO: {dependent} "
                    f"(importa do alvo: {', '.join(symbols)})"
                )
            else:
                labels.append(f"DEPENDENTE DIRETO: {dependent}")
            bodies.append(
                read_file_snippet(self.root, dependent, max_chars=MAX_FILE_CHARS)
            )

        bodies = _truncate(bodies)
        sections = list(zip(labels, bodies))

        parts: list[str] = []
        target_analysis = by_path.get(target)
        parts.append(self._signature_section(target_analysis))
        parts.append(format_code_blocks(sections))
        return "\n\n".join(p for p in parts if p)

    @staticmethod
    def _imported_symbols(
        target: Path,
        dependents: Sequence[Path],
        by_path: dict[Path, FileAnalysis],
    ) -> dict[Path, list[str]]:
        """Descobre quais nomes cada dependente importa do arquivo-alvo."""
        result: dict[Path, list[str]] = {}
        target_module = target.with_suffix("").name
        target_parts = target.with_suffix("").parts

        for dependent in dependents:
            analysis = by_path.get(dependent)
            if analysis is None:
                continue
            names: list[str] = []
            for imp in analysis.imports:
                module_parts = tuple(imp.module.split(".")) if imp.module else ()
                points_to_target = (
                    bool(module_parts)
                    and (module_parts == target_parts or target_parts[-len(module_parts):] == module_parts)
                ) or imp.module == target_module
                if points_to_target:
                    names.extend(n for n in imp.names if n != "*")
            if names:
                result[dependent] = sorted(set(names))
        return result

    def _signature_section(self, analysis: FileAnalysis | None) -> str:
        if analysis is None:
            return ""
        lines = ["## Superfície pública estática do alvo (extraída por AST)", ""]
        if analysis.error:
            lines.append(f"ATENÇÃO: o alvo apresenta erro de análise ({analysis.error}).")
        for cls in analysis.classes:
            lines.append(f"- class {cls.name}")
            for method in cls.methods:
                lines.append(f"    - def {method.name}({', '.join(method.parameters)})")
        for fn in analysis.functions:
            lines.append(f"- def {fn.name}({', '.join(fn.parameters)})")
        if not analysis.classes and not analysis.functions:
            lines.append("(nenhuma classe ou função de nível superior detectada)")
        return "\n".join(lines)

    def _no_dependents_report(self, target: Path) -> str:
        return (
            f"# Análise de impacto: {target}\n\n"
            "Nenhum arquivo interno do projeto importa este módulo diretamente. "
            "Alterar suas assinaturas ou valores de retorno **não quebra "
            "dependentes internos**, pois não há arestas de entrada no grafo "
            "de dependências.\n\n"
            "> Observação: consumidores externos ao projeto (fora do grafo "
            "analisado) não são considerados por esta análise estática."
        )


def _truncate(bodies: Sequence[str]) -> list[str]:
    from codemap.agents.base import truncate_to_budget

    return truncate_to_budget(list(bodies), MAX_CONTEXT_CHARS)
