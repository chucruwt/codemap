"""Sub-agente Auditor: revisão de riscos nos arquivos mais críticos.

Seleciona os arquivos de maior ``criticality_score`` no
:class:`~codemap.graph.DependencyGraph`, lê seus códigos-fonte reais e audita
pontos cegos técnicos: falta de tratamento de exceções, acoplamento rígido e
riscos de bug.
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

from codemap.agents.base import (
    BaseAgent,
    MAX_CONTEXT_CHARS,
    MAX_FILE_CHARS,
    format_code_blocks,
    truncate_to_budget,
)
from codemap.analyzer import FileAnalysis
from codemap.graph import DependencyGraph


class AuditorAgent(BaseAgent):
    """Audita os arquivos mais críticos do projeto em busca de riscos técnicos."""

    system_prompt = (
        "Você é um revisor de código sênior especializado em Python, com foco "
        "em confiabilidade. Audite o código fornecido e responda em português "
        "do Brasil, em Markdown, com as seções:\n"
        "## Resumo executivo\n"
        "## Riscos por arquivo\n"
        "## Prioridades de correção\n"
        "Para cada achado, informe: arquivo, severidade (alta/média/baixa), "
        "linha aproximada, o problema e a correção sugerida. Considere "
        "especialmente ausência de tratamento de exceções, acoplamento rígido, "
        "estado mutável compartilhado, I/O sem timeout e capturas genéricas "
        "(except: / except Exception sem re-raise). Baseie-se apenas no código "
        "fornecido; não invente trechos."
    )

    def run(
        self,
        graph: DependencyGraph,
        analyses: Sequence[FileAnalysis],
        top_n: int = 3,
    ) -> str:
        targets = self._select_targets(graph, top_n)

        if not targets:
            return (
                "# Auditoria de riscos\n\n"
                "Não há arquivos analisáveis no projeto para auditar "
                "(nenhum candidato com criticidade ou código-fonte disponível)."
            )

        context = self.build_context(targets, graph, analyses)
        prompt = (
            "A seguir estão os arquivos de maior criticidade do projeto "
            "(maior número de dependentes, diretos e transitivos), com seus "
            "códigos-fonte e métricas de acoplamento.\n\n"
            f"{context}\n\n"
            "Realize a auditoria de riscos conforme as seções solicitadas."
        )
        return self._call_llm(prompt)

    # -- Seleção de alvos --------------------------------------------------- #

    @staticmethod
    def _select_targets(graph: DependencyGraph, top_n: int) -> list[Path]:
        nodes = graph.sorted_nodes()
        scored = [n for n in nodes if n.criticality_score > 0]
        # Se todos tiverem score zero, ainda assim audita os maiores por fan-out.
        chosen = scored if scored else nodes
        return [n.path for n in chosen[:top_n]]

    # -- Contexto ----------------------------------------------------------- #

    def build_context(
        self,
        targets: Sequence[Path],
        graph: DependencyGraph,
        analyses: Sequence[FileAnalysis],
    ) -> str:
        by_path = {a.path: a for a in analyses}

        labels: list[str] = []
        bodies: list[str] = []
        for target in targets:
            node = graph.nodes[target]
            analysis = by_path.get(target)
            labels.append(
                f"ARQUIVO CRÍTICO: {target} "
                f"(criticidade {node.criticality_score:.1f}, "
                f"{len(node.imported_by)} dependentes diretos, "
                f"{node.transitive_dependents} transitivos)"
            )
            bodies.append(self.read_snippet(target, max_chars=MAX_FILE_CHARS))

        bodies = truncate_to_budget(bodies, MAX_CONTEXT_CHARS)
        code_section = format_code_blocks(list(zip(labels, bodies)))
        index_section = self._index_section(targets, by_path)
        return f"{index_section}\n\n{code_section}"

    @staticmethod
    def _index_section(
        targets: Sequence[Path], by_path: dict[Path, FileAnalysis]
    ) -> str:
        lines = ["## Índice estático dos alvos (classes e funções)", ""]
        for target in targets:
            analysis = by_path.get(target)
            if analysis is None or analysis.error:
                reason = analysis.error if analysis else "sem análise"
                lines.append(f"- {target}: ({reason})")
                continue
            classes = ", ".join(c.name for c in analysis.classes) or "-"
            functions = ", ".join(f.name for f in analysis.functions) or "-"
            lines.append(f"- {target}: classes [{classes}], funções [{functions}]")
        return "\n".join(lines)
