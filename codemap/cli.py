from __future__ import annotations

import webbrowser
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table
from rich.tree import Tree

from codemap.agents import LLMClient, LLMError
from codemap.agents.architect import ArchitectAgent
from codemap.agents.auditor import AuditorAgent
from codemap.agents.impact import ImpactAgent
from codemap.analyzer import FileAnalysis, analyze_directory
from codemap.graph import DependencyGraph
from codemap.visualizer import generate_html_report

app = typer.Typer(
    no_args_is_help=True,
    add_completion=False,
    help="CodeMap: mapeamento estático de dependências e análise multi-agente de IA.",
)
console = Console()


# --------------------------------------------------------------------------- #
# Helpers compartilhados
# --------------------------------------------------------------------------- #

ProviderOption = Optional[str]


def _provider_option() -> ProviderOption:
    return typer.Option(
        None,
        "--provider",
        "-p",
        help="Provedor de LLM: 'gemini' (nuvem) ou 'ollama' (local). "
        "Se omitido, usa CODEMAP_PROVIDER do .env (padrão: gemini).",
    )


def _load_project(path: Path) -> tuple[list[FileAnalysis], DependencyGraph]:
    """Executa a análise estática (Fase 1) e constrói o grafo de dependências."""
    console.print(f"[bold cyan]🔍 Analisando diretório:[/bold cyan] {path}\n")
    try:
        analyses = analyze_directory(path)
    except Exception as e:  # noqa: BLE001 - reportado ao usuário
        console.print(f"[bold red]Erro ao analisar diretório:[/bold red] {e}")
        raise typer.Exit(code=1)

    if not analyses:
        console.print("[yellow]Nenhum arquivo Python encontrado no diretório.[/yellow]")
        raise typer.Exit(code=0)

    graph = DependencyGraph.from_analyses(analyses)
    return analyses, graph


def _make_client(provider: ProviderOption) -> LLMClient:
    try:
        return LLMClient(provider=provider)
    except LLMError as e:
        console.print(f"[bold red]Erro de configuração da IA:[/bold red]\n{e}")
        raise typer.Exit(code=1)


def _run_agent(label: str, runner) -> str:
    """Executa a chamada de LLM dentro de um spinner, tratando erros amigáveis."""
    try:
        with console.status(f"[bold magenta]{label}[/bold magenta]", spinner="dots"):
            return runner()
    except LLMError as e:
        console.print(f"\n[bold red]Erro na camada de IA:[/bold red]\n{e}")
        raise typer.Exit(code=1)
    except ValueError as e:
        console.print(f"\n[bold red]Erro:[/bold red] {e}")
        raise typer.Exit(code=1)


def _render_markdown(text: str) -> None:
    console.print()
    console.print(Markdown(text))


# --------------------------------------------------------------------------- #
# Comandos
# --------------------------------------------------------------------------- #


@app.command()
def scan(
    path: Path = typer.Argument(
        Path("."),
        exists=True,
        file_okay=False,
        readable=True,
        resolve_path=True,
        help="Diretório raiz do projeto Python a ser mapeado.",
    )
) -> None:
    """Mapeia estaticamente dependências de um projeto Python (sem IA)."""
    analyses, graph = _load_project(path)

    # Estatísticas gerais
    total_files = len(analyses)
    valid_files = sum(1 for a in analyses if not a.error)
    error_files = total_files - valid_files
    total_classes = sum(len(a.classes) for a in analyses)
    total_functions = sum(
        len(a.functions) + sum(len(c.methods) for c in a.classes) for a in analyses
    )
    total_edges = graph.edge_count

    summary_text = (
        f"• [bold]Raiz analisada:[/bold] {path}\n"
        f"• [bold]Arquivos analisados:[/bold] {valid_files} válidos"
        + (f" ([red]{error_files} com erro[/red])" if error_files > 0 else "")
        + "\n"
        f"• [bold]Classes:[/bold] {total_classes}\n"
        f"• [bold]Funções (incl. métodos):[/bold] {total_functions}\n"
        f"• [bold]Conexões internas (arestas):[/bold] {total_edges}"
    )
    console.print(
        Panel(
            summary_text,
            title="[bold green]📊 Resumo da Análise CodeMap[/bold green]",
            expand=False,
        )
    )
    console.print()

    table = Table(title="[bold]Ranking de Criticidade dos Arquivos[/bold]", show_lines=True)
    table.add_column("Arquivo", style="cyan", no_wrap=False)
    table.add_column("Criticidade", justify="right", style="bold magenta")
    table.add_column("Importa (direto)", justify="right", style="blue")
    table.add_column("Dependentes (diretos)", justify="right", style="green")
    table.add_column("Dependentes (totais)", justify="right", style="yellow")

    sorted_nodes = graph.sorted_nodes()
    for node in sorted_nodes:
        table.add_row(
            str(node.path),
            f"{node.criticality_score:.1f}",
            str(len(node.imports_from)),
            str(len(node.imported_by)),
            str(node.transitive_dependents),
        )

    console.print(table)
    console.print()

    root_tree = Tree(f"[bold blue]🌳 Árvore de Dependências ({path.name})[/bold blue]")
    for node in sorted_nodes:
        file_label = f"[cyan]{node.path}[/cyan] (score: {node.criticality_score:.1f})"
        file_branch = root_tree.add(file_label)

        if node.imports_from:
            for dep in sorted(node.imports_from):
                file_branch.add(f"[dim]→[/dim] {dep}")
        else:
            file_branch.add("[italic dim](sem dependências internas)[/italic dim]")

    console.print(root_tree)
    console.print()


@app.command()
def explain(
    path: Path = typer.Argument(
        Path("."),
        exists=True,
        file_okay=False,
        readable=True,
        resolve_path=True,
        help="Diretório raiz do projeto Python a ser explicado.",
    ),
    provider: ProviderOption = _provider_option(),
) -> None:
    """Gera um resumo arquitetural do projeto com o sub-agente Arquiteto."""
    analyses, graph = _load_project(path)
    client = _make_client(provider)
    agent = ArchitectAgent(client, path)

    result = _run_agent(
        "🧠 Arquiteto analisando a estrutura do projeto...",
        lambda: agent.run(graph, analyses),
    )
    _render_markdown(result)


@app.command()
def impact(
    target_file: Path = typer.Argument(
        ...,
        help="Arquivo-alvo (relativo a --path). Ex.: codemap/graph.py",
    ),
    path: Path = typer.Option(
        Path("."),
        "--path",
        exists=True,
        file_okay=False,
        readable=True,
        resolve_path=True,
        help="Diretório raiz do projeto Python analisado.",
    ),
    provider: ProviderOption = _provider_option(),
) -> None:
    """Prevê quebras nos dependentes diretos de um arquivo-alvo."""
    analyses, graph = _load_project(path)
    client = _make_client(provider)
    agent = ImpactAgent(client, path)

    result = _run_agent(
        f"⚡ Analisando o impacto de alterações em {target_file}...",
        lambda: agent.run(target_file, graph, analyses),
    )
    _render_markdown(result)


@app.command()
def audit(
    path: Path = typer.Argument(
        Path("."),
        exists=True,
        file_okay=False,
        readable=True,
        resolve_path=True,
        help="Diretório raiz do projeto Python a ser auditado.",
    ),
    provider: ProviderOption = _provider_option(),
) -> None:
    """Audita riscos técnicos nos arquivos mais críticos do projeto."""
    analyses, graph = _load_project(path)
    client = _make_client(provider)
    agent = AuditorAgent(client, path)

    result = _run_agent(
        "🔎 Auditor revisando os arquivos mais críticos...",
        lambda: agent.run(graph, analyses),
    )
    _render_markdown(result)


@app.command()
def web(
    path: Path = typer.Argument(
        Path("."),
        exists=True,
        file_okay=False,
        readable=True,
        resolve_path=True,
        help="Diretório raiz do projeto Python a ser visualizado.",
    ),
    output: Path = typer.Option(
        Path("codemap.html"),
        "--output",
        "-o",
        help="Caminho do arquivo HTML gerado (relativo ao diretório atual).",
    ),
    open_browser: bool = typer.Option(
        True,
        "--open/--no-open",
        help="Abrir automaticamente o dashboard no navegador padrão.",
    ),
) -> None:
    """Gera um dashboard HTML interativo autossuficiente do grafo de dependências."""
    analyses, graph = _load_project(path)

    try:
        saved = generate_html_report(graph, analyses, path, output)
    except IsADirectoryError as e:
        console.print(f"[bold red]Erro ao salvar o dashboard:[/bold red] {e}")
        raise typer.Exit(code=1)
    except OSError as e:
        console.print(f"[bold red]Erro ao salvar o dashboard:[/bold red] {e}")
        raise typer.Exit(code=1)

    console.print(
        Panel(
            f"✅ [bold green]Dashboard gerado com sucesso![/bold green]\n"
            f"• [bold]Arquivo:[/bold] {saved}\n"
            f"• [bold]URI:[/bold] [cyan]{saved.as_uri()}[/cyan]",
            title="[bold blue]🌐 CodeMap Web[/bold blue]",
            expand=False,
        )
    )

    if not open_browser:
        console.print("[dim]Dica: abra o arquivo acima no navegador para explorar o grafo.[/dim]")
        return

    try:
        opened = webbrowser.open(saved.as_uri())
    except Exception as e:  # noqa: BLE001 - navegador é ambiente externo
        console.print(f"[yellow]Não foi possível abrir o navegador ({e}).[/yellow]")
        console.print(f"[dim]Abra manualmente: {saved.as_uri()}[/dim]")
        return

    if not opened:
        console.print("[yellow]Nenhum navegador disponível neste ambiente.[/yellow]")
        console.print(f"[dim]Abra manualmente: {saved.as_uri()}[/dim]")


if __name__ == "__main__":
    app()
