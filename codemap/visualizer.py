"""Gerador do dashboard visual interativo (Fase 3).

Produz um arquivo HTML **autossuficiente** (CSS e JS embutidos) que renderiza o
grafo de dependências com busca em tempo real, painel de inspeção e cards de
resumo. A biblioteca de grafo (Vis-Network) é carregada via CDN, com fallback
para uma lista navegável quando não há internet.

A lógica de negócio — estatísticas, faixas de cor, tamanho de nó e a
serialização do grafo — vive em Python puro e é testável sem executar JS.
"""

from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from codemap.analyzer import FileAnalysis
from codemap.graph import DependencyGraph

# Versão fixada para evitar quebras silenciosas quando a CDN publicar uma nova.
VIS_NETWORK_VERSION = "9.1.13"
VIS_NETWORK_CDN = (
    f"https://cdn.jsdelivr.net/npm/vis-network@{VIS_NETWORK_VERSION}"
    "/standalone/umd/vis-network.min.js"
)

#: Limite a partir do qual reduzimos o custo do layout (projetos grandes).
LARGE_GRAPH_THRESHOLD = 300

# Faixas de criticidade: (limite superior da razão score/max_score, cor, rótulo).
# A cor representa quão crítico é o arquivo em relação ao máximo do projeto.
_BANDS: tuple[tuple[float, str, str], ...] = (
    (0.33, "#3fb950", "Baixa"),
    (0.66, "#d29922", "Média"),
    (0.99, "#f0883e", "Alta"),
    (1.01, "#f85149", "Crítica"),
)
_COLOR_ISOLATED = "#388bfd"  # score == 0: sem dependentes (folha ou isolado)
_COLOR_ERROR = "#6e7681"  # arquivo com erro de análise


def score_band(score: float, max_score: float) -> tuple[str, str]:
    """Retorna ``(cor_hex, rótulo)`` para um score relativo ao máximo do projeto.

    A razão ``score / max_score`` evita que projetos com scores baixos fiquem
    todos verdes. Um ``max_score`` igual a zero (projeto sem arestas) retorna
    sempre a cor de isolado, sem divisão por zero.
    """
    if score <= 0 or max_score <= 0:
        return _COLOR_ISOLATED, "Isolado"
    ratio = score / max_score
    for upper, color, label in _BANDS:
        if ratio <= upper:
            return color, label
    return _BANDS[-1][1], _BANDS[-1][2]


def node_size(score: float, max_score: float) -> float:
    """Tamanho do nó, interpolado linearmente entre 12 e 40 pela razão do score."""
    if max_score <= 0 or score <= 0:
        return 12.0
    ratio = min(score / max_score, 1.0)
    return round(12.0 + 28.0 * ratio, 2)


def compute_stats(
    analyses: Sequence[FileAnalysis], graph: DependencyGraph
) -> dict[str, Any]:
    """Estatísticas exibidas nos cards de resumo do dashboard.

    ``files`` conta apenas arquivos válidos, e ``classes``/``functions`` seguem
    a mesma convenção do comando ``scan`` (funções incluem métodos).
    """
    valid = [a for a in analyses if not a.error]
    classes = sum(len(a.classes) for a in valid)
    functions = sum(
        len(a.functions) + sum(len(c.methods) for c in a.classes) for a in valid
    )

    top = graph.sorted_nodes()
    top_file: dict[str, Any] | None = None
    if top and top[0].criticality_score > 0:
        top_file = {
            "path": top[0].path.as_posix(),
            "score": top[0].criticality_score,
        }

    return {
        "files": len(valid),
        "errors": len(analyses) - len(valid),
        "classes": classes,
        "functions": functions,
        "edges": graph.edge_count,
        "top_file": top_file,
    }


def build_graph_payload(
    graph: DependencyGraph,
    analyses: Sequence[FileAnalysis],
    root: Path,
) -> dict[str, Any]:
    """Serializa grafo e análises em um dicionário pronto para virar JSON.

    A saída é determinística (listas ordenadas), exceto por ``generated_at``.
    Estas chaves ficam de fora da função para permitir comparar dois payloads:
    ``generated_at`` só entra em :func:`generate_html_report`.
    """
    by_path = {a.path: a for a in analyses}
    nodes = graph.sorted_nodes()
    max_score = max((n.criticality_score for n in nodes), default=0.0)

    serialized_nodes: list[dict[str, Any]] = []
    for node in nodes:
        color, band = score_band(node.criticality_score, max_score)
        analysis = by_path.get(node.path)
        serialized_nodes.append(
            {
                "id": node.path.as_posix(),
                "label": node.path.name,
                "dir": node.path.parent.as_posix() if node.path.parent != Path(".") else "",
                "score": node.criticality_score,
                "band": band,
                "color": color,
                "size": node_size(node.criticality_score, max_score),
                "direct": len(node.imported_by),
                "transitive": node.transitive_dependents,
                "error": analysis.error if analysis else None,
                "classes": _serialize_classes(analysis),
                "functions": _serialize_functions(analysis),
                "imports_from": sorted(p.as_posix() for p in node.imports_from),
                "imported_by": sorted(p.as_posix() for p in node.imported_by),
            }
        )

    edges: list[dict[str, str]] = []
    for node in nodes:
        for target in sorted(node.imports_from):
            edges.append({"from": node.path.as_posix(), "to": target.as_posix()})

    return {
        "project": {
            "name": root.name or root.as_posix(),
            "root": root.resolve().as_posix(),
        },
        "stats": compute_stats(analyses, graph),
        "max_score": max_score,
        "large_graph": len(nodes) > LARGE_GRAPH_THRESHOLD,
        "nodes": serialized_nodes,
        "edges": edges,
    }


def _serialize_classes(analysis: FileAnalysis | None) -> list[dict[str, Any]]:
    if analysis is None:
        return []
    return [
        {
            "name": cls.name,
            "line": cls.line_start,
            "methods": [
                {"name": m.name, "params": ", ".join(m.parameters), "line": m.line_start}
                for m in cls.methods
            ],
        }
        for cls in analysis.classes
    ]


def _serialize_functions(analysis: FileAnalysis | None) -> list[dict[str, Any]]:
    if analysis is None:
        return []
    return [
        {"name": fn.name, "params": ", ".join(fn.parameters), "line": fn.line_start}
        for fn in analysis.functions
    ]


def dumps_for_html(payload: dict[str, Any]) -> str:
    """Serializa ``payload`` como JSON seguro para embutir dentro de ``<script>``.

    Escapa ``</``, ``<!--`` e os separadores de linha Unicode, impedindo que
    dados do projeto encerrem a tag ``<script>`` ou injetem HTML.
    """
    text = json.dumps(payload, ensure_ascii=False)
    return (
        text.replace("</", "<\\/")
        .replace("<!--", "\\u003C!--")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def generate_html_report(
    graph: DependencyGraph,
    analyses: list[FileAnalysis],
    root: Path,
    output_path: Path,
) -> Path:
    """Gera um dashboard HTML autossuficiente e retorna o caminho absoluto.

    O arquivo criado contém CSS e JS embutidos. A biblioteca de grafos é
    carregada via CDN; sem internet, o dashboard cai num modo lista navegável.
    """
    from codemap._dashboard_template import DASHBOARD_TEMPLATE

    payload = build_graph_payload(graph, analyses, root)
    payload["project"]["generated_at"] = datetime.now(timezone.utc).isoformat()

    project_name = payload["project"]["name"]
    title = f"CodeMap · {project_name}"

    document = DASHBOARD_TEMPLATE.replace("__TITLE__", html.escape(title))
    document = document.replace("__CDN__", VIS_NETWORK_CDN)
    document = document.replace("__DATA__", dumps_for_html(payload))

    output_path = Path(output_path)
    if output_path.exists() and output_path.is_dir():
        raise IsADirectoryError(
            f"O caminho de saída {output_path} é um diretório, não um arquivo."
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(document, encoding="utf-8")
    return output_path.resolve()
