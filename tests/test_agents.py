"""Testes dos sub-agentes de IA (Fase 2).

Nenhum teste depende de internet ou de chave real: o cliente LLM é sempre
substituído por um ``MagicMock`` e o provedor HTTP é mockado via
``monkeypatch``/``unittest.mock``.
"""

from __future__ import annotations

import textwrap
from pathlib import Path
from unittest import mock

import httpx
import pytest
from typer.testing import CliRunner

from codemap.agents import (
    LLMClient,
    LLMError,
    MissingAPIKeyError,
    ProviderUnavailableError,
)
from codemap.agents.architect import ArchitectAgent
from codemap.agents.auditor import AuditorAgent
from codemap.agents.impact import ImpactAgent
from codemap.analyzer import analyze_directory
from codemap.cli import app
from codemap.graph import DependencyGraph

# --------------------------------------------------------------------------- #
# Fixtures de projeto
# --------------------------------------------------------------------------- #

CORE_CODE = '''\
"""Núcleo de utilidades."""


def compute(value: int) -> int:
    """Dobra o valor recebido."""
    return value * 2


class Repository:
    """Repositório em memória."""

    def save(self, item: str) -> str:
        return item.upper()
'''

SERVICE_CODE = '''\
from core import compute, Repository


def build_report(items: list[str]) -> str:
    repo = Repository()
    return ",".join(repo.save(compute(i)) for i in items)
'''

API_CODE = '''\
from core import Repository
from service import build_report


def handler(items: list[str]) -> str:
    return build_report(items)
'''

MAIN_CODE = '''\
from service import build_report


def main() -> None:
    print(build_report(["a", "b"]))
'''

STANDALONE_CODE = '''\
def isolated() -> None:
    return None
'''


def _write(tmp_path: Path, name: str, code: str) -> None:
    (tmp_path / name).write_text(code, encoding="utf-8")


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    """Mini-projeto: core <- service <- api <- main, mais um arquivo isolado."""
    _write(tmp_path, "core.py", CORE_CODE)
    _write(tmp_path, "service.py", SERVICE_CODE)
    _write(tmp_path, "api.py", API_CODE)
    _write(tmp_path, "main.py", MAIN_CODE)
    _write(tmp_path, "standalone.py", STANDALONE_CODE)
    return tmp_path


@pytest.fixture()
def project_state(project: Path):
    analyses = analyze_directory(project)
    graph = DependencyGraph.from_analyses(analyses)
    return project, analyses, graph


@pytest.fixture()
def mock_client():
    """Cliente LLM falso que devolve um Markdown fixo e registra o prompt."""
    client = mock.MagicMock(spec=LLMClient)
    client.generate.return_value = "# Relatório mockado"
    return client


def _prompt_of(client: mock.MagicMock) -> str:
    """Extrai o prompt enviado, seja via posicional ou via kwarg."""
    args, kwargs = client.generate.call_args
    if args:
        return args[0]
    return kwargs["prompt"]


# --------------------------------------------------------------------------- #
# ArchitectAgent
# --------------------------------------------------------------------------- #


def test_architect_prompt_contains_structure_without_full_code(project_state, mock_client):
    root, analyses, graph = project_state
    agent = ArchitectAgent(mock_client, root)

    result = agent.run(graph, analyses)

    prompt = _prompt_of(mock_client)
    assert result == "# Relatório mockado"
    # Estrutura presente
    assert "core.py" in prompt
    assert "compute" in prompt
    assert "Repository" in prompt
    assert "build_report" in prompt
    # Conexões de import presentes
    assert "importa internamente" in prompt
    assert "é importado por" in prompt
    # Não deve conter corpos de implementação
    assert "return value * 2" not in prompt
    assert "return item.upper()" not in prompt
    assert "print(build_report" not in prompt


def test_architect_detects_cycles(tmp_path: Path, mock_client):
    _write(tmp_path, "a.py", "import b\n\ndef fa():\n    pass\n")
    _write(tmp_path, "b.py", "import a\n\ndef fb():\n    pass\n")
    analyses = analyze_directory(tmp_path)
    graph = DependencyGraph.from_analyses(analyses)
    agent = ArchitectAgent(mock_client, tmp_path)

    agent.run(graph, analyses)

    prompt = _prompt_of(mock_client)
    assert "Ciclo 1" in prompt
    assert "a.py" in prompt and "b.py" in prompt


def test_architect_no_cycles_message(project_state, mock_client):
    root, analyses, graph = project_state
    agent = ArchitectAgent(mock_client, root)
    agent.run(graph, analyses)
    prompt = _prompt_of(mock_client)
    assert "Nenhum ciclo de importação foi detectado" in prompt


# --------------------------------------------------------------------------- #
# ImpactAgent
# --------------------------------------------------------------------------- #


def test_impact_includes_target_and_only_direct_dependents(project_state, mock_client):
    root, analyses, graph = project_state
    agent = ImpactAgent(mock_client, root)

    agent.run(Path("core.py"), graph, analyses)

    prompt = _prompt_of(mock_client)
    # Alvo e dependentes diretos de core.py
    assert "ARQUIVO-ALVO: core.py" in prompt
    assert "DEPENDENTE DIRETO: service.py" in prompt
    assert "DEPENDENTE DIRETO: api.py" in prompt
    # Dependente indireto (main.py depende de service.py, não de core.py)
    assert "DEPENDENTE DIRETO: main.py" not in prompt
    assert "standalone.py" not in prompt
    # Símbolos importados do alvo são citados
    assert "compute" in prompt
    assert "Repository" in prompt


def test_impact_no_dependents_skips_llm(project_state, mock_client):
    root, analyses, graph = project_state
    agent = ImpactAgent(mock_client, root)

    result = agent.run(Path("standalone.py"), graph, analyses)

    mock_client.generate.assert_not_called()
    assert "standalone.py" in result
    assert "Nenhum arquivo interno" in result


def test_impact_unknown_target_raises(project_state, mock_client):
    root, analyses, graph = project_state
    agent = ImpactAgent(mock_client, root)

    with pytest.raises(ValueError):
        agent.run(Path("nao_existe.py"), graph, analyses)


def test_impact_accepts_absolute_and_relative_paths(project_state, mock_client):
    root, analyses, graph = project_state
    agent = ImpactAgent(mock_client, root)

    agent.run((root / "core.py").resolve(), graph, analyses)
    absolute_prompt = _prompt_of(mock_client)
    assert "ARQUIVO-ALVO: core.py" in absolute_prompt

    mock_client.generate.reset_mock()
    agent.run(Path("core.py"), graph, analyses)
    relative_prompt = _prompt_of(mock_client)
    assert "ARQUIVO-ALVO: core.py" in relative_prompt


# --------------------------------------------------------------------------- #
# AuditorAgent
# --------------------------------------------------------------------------- #


def test_auditor_selects_top_critical_files(project_state, mock_client):
    root, analyses, graph = project_state
    agent = AuditorAgent(mock_client, root)

    agent.run(graph, analyses, top_n=2)

    prompt = _prompt_of(mock_client)
    expected = [str(n.path) for n in graph.sorted_nodes()[:2]]
    for path in expected:
        assert f"ARQUIVO CRÍTICO: {path}" in prompt
    excluded = [str(n.path) for n in graph.sorted_nodes()[2:]]
    for path in excluded:
        assert f"ARQUIVO CRÍTICO: {path}" not in prompt


def test_auditor_calls_llm_for_every_critical_file(project_state, mock_client):
    root, analyses, graph = project_state
    agent = AuditorAgent(mock_client, root)

    agent.run(graph, analyses, top_n=3)

    prompt = _prompt_of(mock_client)
    assert "def compute" in prompt  # código-fonte real de core.py foi lido
    assert "criticidade" in prompt


def test_auditor_empty_graph_skips_llm(tmp_path: Path, mock_client):
    graph = DependencyGraph()
    agent = AuditorAgent(mock_client, tmp_path)

    result = agent.run(graph, [], top_n=3)

    mock_client.generate.assert_not_called()
    assert "Auditoria" in result or "auditar" in result


# --------------------------------------------------------------------------- #
# LLMClient / leitura segura
# --------------------------------------------------------------------------- #


def test_read_snippet_truncates(tmp_path: Path):
    big = tmp_path / "big.py"
    big.write_text("x = 1\n" * 5000, encoding="utf-8")
    agent_client = LLMClient.__new__(LLMClient)

    from codemap.agents.base import read_file_snippet

    snippet = read_file_snippet(tmp_path, "big.py", max_chars=1000)
    assert len(snippet) <= 1200
    assert "linhas omitidas" in snippet


def test_read_snippet_blocks_path_traversal(tmp_path: Path):
    from codemap.agents.base import read_file_snippet

    result = read_file_snippet(tmp_path, "../../etc/passwd")
    assert "acesso negado" in result


def test_read_snippet_missing_file(tmp_path: Path):
    from codemap.agents.base import read_file_snippet

    result = read_file_snippet(tmp_path, "ghost.py")
    assert "não encontrado" in result


def test_gemini_requires_api_key(monkeypatch):
    monkeypatch.setattr("codemap.agents.base.load_environment", lambda: None)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("CODEMAP_PROVIDER", "gemini")

    client = LLMClient()
    with pytest.raises(MissingAPIKeyError) as excinfo:
        client.generate("olá")

    message = str(excinfo.value)
    assert "GEMINI_API_KEY" in message
    assert "ollama" in message


def test_invalid_provider_raises():
    with pytest.raises(LLMError):
        LLMClient(provider="openai")


def test_ollama_request_payload(monkeypatch):
    monkeypatch.setattr("codemap.agents.base.load_environment", lambda: None)
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)

    captured: dict = {}

    def fake_post(url, json=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        response = mock.MagicMock()
        response.status_code = 200
        response.json.return_value = {"response": "saída do ollama"}
        response.raise_for_status.return_value = None
        return response

    monkeypatch.setattr("codemap.agents.base.httpx.post", fake_post)

    client = LLMClient(provider="ollama")
    result = client.generate("pergunta", system="sistema")

    assert result == "saída do ollama"
    assert captured["url"].endswith("/api/generate")
    assert captured["json"]["stream"] is False
    assert captured["json"]["model"] == "qwen2.5-coder:7b"
    assert captured["json"]["system"] == "sistema"


def test_ollama_connection_error(monkeypatch):
    monkeypatch.setattr("codemap.agents.base.load_environment", lambda: None)

    def fake_post(url, json=None, timeout=None):
        raise httpx.ConnectError("recusado")

    monkeypatch.setattr("codemap.agents.base.httpx.post", fake_post)

    client = LLMClient(provider="ollama")
    with pytest.raises(ProviderUnavailableError):
        client.generate("pergunta")


def test_gemini_passes_model_and_system(monkeypatch):
    monkeypatch.setattr("codemap.agents.base.load_environment", lambda: None)
    monkeypatch.setenv("GEMINI_API_KEY", "chave-falsa")
    # Remove qualquer GEMINI_MODEL herdado do .env/ambiente para garantir que o
    # teste use o modelo padrão (isolação hermética).
    monkeypatch.delenv("GEMINI_MODEL", raising=False)

    fake_response = mock.MagicMock()
    fake_response.text = "resposta gemini"
    fake_models = mock.MagicMock()
    fake_models.generate_content.return_value = fake_response
    fake_client_instance = mock.MagicMock()
    fake_client_instance.models = fake_models
    fake_genai_client = mock.MagicMock(return_value=fake_client_instance)

    monkeypatch.setattr("google.genai.Client", fake_genai_client)

    client = LLMClient(provider="gemini")
    result = client.generate("pergunta", system="sistema")

    assert result == "resposta gemini"
    _, kwargs = fake_models.generate_content.call_args
    assert kwargs["model"] == "gemini-2.5-flash"
    assert kwargs["config"].system_instruction == "sistema"


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def test_cli_scan_without_ai(tmp_path: Path):
    _write(tmp_path, "core.py", CORE_CODE)
    _write(tmp_path, "service.py", SERVICE_CODE)

    result = CliRunner().invoke(app, ["scan", str(tmp_path)])
    assert result.exit_code == 0
    assert "Resumo da Análise CodeMap" in result.stdout


def test_cli_explain_uses_architect(monkeypatch, tmp_path: Path):
    _write(tmp_path, "core.py", CORE_CODE)

    with mock.patch("codemap.cli.ArchitectAgent") as agent_cls, mock.patch(
        "codemap.cli._make_client"
    ):
        agent_cls.return_value.run.return_value = "# Relatório CLI"
        result = CliRunner().invoke(app, ["explain", str(tmp_path), "--provider", "gemini"])

    assert result.exit_code == 0
    assert "Relatório CLI" in result.stdout


def test_cli_explain_reports_missing_key(monkeypatch, tmp_path: Path):
    _write(tmp_path, "core.py", CORE_CODE)
    monkeypatch.setattr("codemap.agents.base.load_environment", lambda: None)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("CODEMAP_PROVIDER", "gemini")

    result = CliRunner().invoke(app, ["explain", str(tmp_path)])

    assert result.exit_code == 1
    assert "GEMINI_API_KEY" in result.stdout
