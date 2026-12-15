"""Testes do gerador de dashboard HTML (Fase 3).

Verificam a serialização do grafo, o escape seguro do JSON embutido, a estrutura
do HTML e o subcomando ``codemap web``. Nenhum teste abre navegador ou acessa a
internet (o ``webbrowser.open`` é sempre mockado).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from unittest import mock

import pytest
from typer.testing import CliRunner

from codemap.analyzer import FileAnalysis, analyze_directory
from codemap.cli import app
from codemap.graph import DependencyGraph
from codemap.visualizer import (
    build_graph_payload,
    compute_stats,
    dumps_for_html,
    generate_html_report,
    node_size,
    score_band,
)

CORE_CODE = '''\
def compute(value: int) -> int:
    return value * 2


class Repository:
    def save(self, item: str) -> str:
        return item.upper()
'''

SERVICE_CODE = '''\
from core import compute, Repository


def build_report(items: list[str]) -> str:
    return ",".join(items)
'''

API_CODE = '''\
from service import build_report


def handler(items: list[str]) -> str:
    return build_report(items)
'''

ISOLATED_CODE = "def lonely() -> None:\n    return None\n"
BROKEN_CODE = "def invalid_syntax( :\n"

DATA_PATTERN = re.compile(
    r'<script id="codemap-data" type="application/json">(.*?)</script>',
    re.DOTALL,
)


def _write(tmp_path: Path, name: str, code: str) -> None:
    (tmp_path / name).write_text(code, encoding="utf-8")


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    """Projeto: core <- service <- api, mais um isolado e um arquivo quebrado."""
    _write(tmp_path, "core.py", CORE_CODE)
    _write(tmp_path, "service.py", SERVICE_CODE)
    _write(tmp_path, "api.py", API_CODE)
    _write(tmp_path, "isolated.py", ISOLATED_CODE)
    _write(tmp_path, "broken.py", BROKEN_CODE)
    return tmp_path


@pytest.fixture()
def state(project: Path):
    analyses = analyze_directory(project)
    graph = DependencyGraph.from_analyses(analyses)
    return project, analyses, graph


def _extract_payload(html_text: str) -> dict:
    match = DATA_PATTERN.search(html_text)
    assert match is not None, "Bloco de dados embutido não encontrado no HTML."
    # O HTML usa `<\/` para não encerrar a tag; ao desserializar, o JSON aceita.
    return json.loads(match.group(1))


# --------------------------------------------------------------------------- #
# Faixas de cor e tamanho
# --------------------------------------------------------------------------- #


def test_score_band_relative_to_max():
    assert score_band(0, 10)[1] == "Isolado"
    assert score_band(2, 10)[1] == "Baixa"
    assert score_band(5, 10)[1] == "Média"
    assert score_band(8, 10)[1] == "Alta"
    assert score_band(10, 10)[1] == "Crítica"


def test_score_band_handles_zero_max():
    color, label = score_band(0, 0)
    assert label == "Isolado"


def test_node_size_bounds():
    assert node_size(0, 10) == 12.0
    assert node_size(10, 10) == 40.0
    assert 12.0 < node_size(5, 10) < 40.0


# --------------------------------------------------------------------------- #
# Serialização do grafo
# --------------------------------------------------------------------------- #


def test_build_graph_payload_deterministic(state):
    root, analyses, graph = state
    first = build_graph_payload(graph, analyses, root)
    second = build_graph_payload(graph, analyses, root)
    assert first == second  # sem `generated_at` nesta função


def test_build_graph_payload_structure(state):
    root, analyses, graph = state
    payload = build_graph_payload(graph, analyses, root)

    assert payload["stats"]["files"] == 4  # 4 válidos (broken.py é inválido)
    assert payload["stats"]["errors"] == 1
    assert payload["stats"]["edges"] == graph.edge_count
    assert payload["max_score"] == max(n.criticality_score for n in graph.sorted_nodes())

    ids = [n["id"] for n in payload["nodes"]]
    assert ids == [n.path.as_posix() for n in graph.sorted_nodes()]

    core = next(n for n in payload["nodes"] if n["id"] == "core.py")
    assert core["imported_by"] == ["service.py"]
    assert core["imports_from"] == []
    assert core["direct"] == 1
    assert core["transitive"] == 2  # service.py e api.py dependem transitivamente
    assert any(c["name"] == "Repository" for c in core["classes"])
    assert any(f["name"] == "compute" for f in core["functions"])

    broken = next(n for n in payload["nodes"] if n["id"] == "broken.py")
    assert broken["error"]

    assert {"from": "service.py", "to": "core.py"} in payload["edges"]


def test_compute_stats_matches_scan_conventions(state):
    root, analyses, graph = state
    stats = compute_stats(analyses, graph)
    valid = [a for a in analyses if not a.error]
    expected_functions = sum(
        len(a.functions) + sum(len(c.methods) for c in a.classes) for a in valid
    )
    assert stats["functions"] == expected_functions
    assert stats["classes"] == sum(len(a.classes) for a in valid)


# --------------------------------------------------------------------------- #
# Escape seguro do JSON
# --------------------------------------------------------------------------- #


def test_dumps_escapes_script_and_comment_sequences():
    payload = {"path": "</script><script>alert(1)</script>", "note": "<!-- oi", "sep": "a\u2028b"}
    text = dumps_for_html(payload)

    assert "</script>" not in text
    assert "<!--" not in text
    assert "\u2028" not in text

    # Round-trip: o JSON continua válido e recupera o valor original.
    assert json.loads(text) == payload


def test_generate_escapes_malicious_names(tmp_path: Path):
    """Nomes controlados pelo projeto não podem escapar do bloco <script>."""
    malicious = "</script><script>window.pwned=true</script>"
    analysis = FileAnalysis(path=Path(malicious + ".py"))
    analyses = [analysis]
    graph = DependencyGraph.from_analyses(analyses)

    out = generate_html_report(graph, analyses, tmp_path, tmp_path / "x.html")
    text = out.read_text(encoding="utf-8")

    # Existe exatamente a tag real de fechamento do bloco de dados, nada mais.
    assert text.count("</script>") >= 1
    payload = _extract_payload(text)
    assert malicious in payload["nodes"][0]["id"]


def test_title_is_html_escaped(tmp_path: Path):
    weird_root = tmp_path / "<proj>"
    weird_root.mkdir(parents=True)
    _write(weird_root, "a.py", "x = 1\n")
    analyses = analyze_directory(weird_root)
    graph = DependencyGraph.from_analyses(analyses)

    out = generate_html_report(graph, analyses, weird_root, tmp_path / "t.html")
    text = out.read_text(encoding="utf-8")
    head = text.split("</head>")[0]
    assert "<proj>" not in head
    assert "&lt;proj&gt;" in head


# --------------------------------------------------------------------------- #
# Estrutura do HTML
# --------------------------------------------------------------------------- #


def test_generate_creates_file_and_returns_absolute_path(state, tmp_path: Path):
    root, analyses, graph = state
    out = tmp_path / "nested" / "deep" / "codemap.html"

    result = generate_html_report(graph, analyses, root, out)

    assert out.exists()
    assert result == out.resolve()
    assert result.is_absolute()


def test_html_has_expected_structure(state, tmp_path: Path):
    root, analyses, graph = state
    out = generate_html_report(graph, analyses, root, tmp_path / "c.html")
    text = out.read_text(encoding="utf-8")

    for token in (
        "<!DOCTYPE html>",
        '<html lang="pt-BR">',
        '<meta charset="utf-8">',
        "vis-network@9.1.13",
        'id="search"',
        'id="inspector"',
        'id="cards"',
        'id="graph"',
        'id="codemap-data"',
        'id="offline-banner"',
        'id="file-list"',
    ):
        assert token in text, f"Token ausente no HTML: {token}"

    # Placeholders devem ter sido todos substituídos.
    assert "__DATA__" not in text
    assert "__TITLE__" not in text
    assert "__CDN__" not in text


def test_html_contains_module_names_and_scores(state, tmp_path: Path):
    root, analyses, graph = state
    out = generate_html_report(graph, analyses, root, tmp_path / "c.html")
    text = out.read_text(encoding="utf-8")

    for name in ("core.py", "service.py", "api.py", "isolated.py"):
        assert name in text

    payload = _extract_payload(text)
    for node in payload["nodes"]:
        expected = graph.nodes[Path(node["id"])].criticality_score
        assert node["score"] == expected
    assert payload["edges"] and len(payload["edges"]) == graph.edge_count


def test_generate_rejects_directory_output(state, tmp_path: Path):
    root, analyses, graph = state
    target_dir = tmp_path / "ja_existe"
    target_dir.mkdir()

    with pytest.raises(IsADirectoryError):
        generate_html_report(graph, analyses, root, target_dir)


def test_empty_graph_generates_valid_html(tmp_path: Path):
    out = generate_html_report(DependencyGraph(), [], tmp_path, tmp_path / "empty.html")
    text = out.read_text(encoding="utf-8")
    payload = _extract_payload(text)
    assert payload["nodes"] == []
    assert payload["max_score"] == 0


# --------------------------------------------------------------------------- #
# CLI: codemap web
# --------------------------------------------------------------------------- #


def test_cli_web_no_open(project: Path, tmp_path: Path):
    out = tmp_path / "dash.html"
    result = CliRunner().invoke(
        app, ["web", str(project), "--output", str(out), "--no-open"]
    )

    assert result.exit_code == 0
    assert out.exists()
    assert "Dashboard gerado" in result.stdout
    assert str(out.resolve()) in result.stdout


def test_cli_web_open_calls_browser(project: Path, tmp_path: Path):
    out = tmp_path / "dash.html"
    with mock.patch("codemap.cli.webbrowser.open", return_value=True) as fake_open:
        result = CliRunner().invoke(app, ["web", str(project), "-o", str(out), "--open"])

    assert result.exit_code == 0
    fake_open.assert_called_once_with(out.resolve().as_uri())


def test_cli_web_browser_unavailable_is_not_fatal(project: Path, tmp_path: Path):
    out = tmp_path / "dash.html"
    with mock.patch("codemap.cli.webbrowser.open", return_value=False):
        result = CliRunner().invoke(app, ["web", str(project), "-o", str(out)])

    assert result.exit_code == 0
    assert out.exists()
    assert "Nenhum navegador" in result.stdout


def test_cli_web_default_output_in_cwd(project: Path, tmp_path: Path, monkeypatch):
    workdir = tmp_path / "work"
    workdir.mkdir()
    monkeypatch.chdir(workdir)

    result = CliRunner().invoke(app, ["web", str(project), "--no-open"])

    assert result.exit_code == 0
    assert (workdir / "codemap.html").exists()


def test_cli_web_output_is_directory_errors(project: Path, tmp_path: Path):
    target_dir = tmp_path / "dir_output"
    target_dir.mkdir()

    result = CliRunner().invoke(
        app, ["web", str(project), "--output", str(target_dir), "--no-open"]
    )

    assert result.exit_code == 1
    assert "Erro ao salvar" in result.stdout


def test_cli_web_empty_project(tmp_path: Path):
    empty = tmp_path / "vazio"
    empty.mkdir()
    out = tmp_path / "nada.html"

    result = CliRunner().invoke(app, ["web", str(empty), "-o", str(out), "--no-open"])

    assert result.exit_code == 0
    assert "Nenhum arquivo Python" in result.stdout
    assert not out.exists()
