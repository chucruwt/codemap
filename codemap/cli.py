from __future__ import annotations

from pathlib import Path
import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.tree import Tree

from codemap.analyzer import analyze_directory
from codemap.graph import DependencyGraph

app = typer.Typer(no_args_is_help=False, add_completion=False)
console = Console()


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    path: Path = typer.Argument(
        Path("."),
        exists=True,
        file_okay=False,
        readable=True,
        resolve_path=True,
        help="Diretório raiz do projeto Python a ser mapeado.",
    )
) -> None:
    """Mapeia estaticamente dependências de um projeto Python e exibe métricas de criticidade."""
    if ctx.invoked_subcommand is not None:
        return
    console.print(f"[bold cyan]🔍 Analisando diretório:[/bold cyan] {path}\n")

    try:
        analyses = analyze_directory(path)
    except Exception as e:
        console.print(f"[bold red]Erro ao analisar diretório:[/bold red] {e}")
        raise typer.Exit(code=1)

    if not analyses:
        console.print("[yellow]Nenhum arquivo Python encontrado no diretório.[/yellow]")
        raise typer.Exit(code=0)

    graph = DependencyGraph.from_analyses(analyses)

    # Estatísticas gerais
    total_files = len(analyses)
    valid_files = sum(1 for a in analyses if not a.error)
    error_files = total_files - valid_files
    total_classes = sum(len(a.classes) for a in analyses)
    total_functions = sum(len(a.functions) + sum(len(c.methods) for c in a.classes) for a in analyses)
    total_edges = graph.edge_count

    # Painel de Resumo
    summary_text = (
        f"• [bold]Raiz analisada:[/bold] {path}\n"
        f"• [bold]Arquivos Python:[/bold] {valid_files} válidos"
        + (f" ([red]{error_files} com erro[/red])" if error_files > 0 else "") + "\n"
        f"• [bold]Classes:[/bold] {total_classes}\n"
        f"• [bold]Funções (incl. métodos):[/bold] {total_functions}\n"
        f"• [bold]Conexões internas (arestas):[/bold] {total_edges}"
    )
    console.print(Panel(summary_text, title="[bold green]📊 Resumo da Análise CodeMap[/bold green]", expand=False))
    console.print()

    # Tabela de Criticidade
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

    # Árvore de Dependências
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


if __name__ == "__main__":
    app()
