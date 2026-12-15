from pathlib import Path
import textwrap

from codemap.analyzer import analyze_directory, analyze_file
from codemap.graph import DependencyGraph


def test_analyzer_basic(tmp_path: Path) -> None:
    # Criar arquivos de teste
    utils_code = textwrap.dedent("""
        def helper(value: int) -> int:
            return value * 2

        class Formatter:
            def render(self, text: str) -> str:
                return text.strip()
    """)
    main_code = textwrap.dedent("""
        from utils import helper, Formatter

        def run() -> None:
            res = helper(21)
            f = Formatter()
            print(f.render(str(res)))
    """)

    utils_file = tmp_path / "utils.py"
    main_file = tmp_path / "main.py"
    utils_file.write_text(utils_code, encoding="utf-8")
    main_file.write_text(main_code, encoding="utf-8")

    analyses = analyze_directory(tmp_path)
    assert len(analyses) == 2

    # Verificar caminhos relativos
    paths = {a.path for a in analyses}
    assert Path("utils.py") in paths
    assert Path("main.py") in paths

    # Verificar análise do utils.py
    utils_analysis = next(a for a in analyses if a.path == Path("utils.py"))
    assert len(utils_analysis.functions) == 1
    assert utils_analysis.functions[0].name == "helper"
    assert len(utils_analysis.classes) == 1
    assert utils_analysis.classes[0].name == "Formatter"
    assert len(utils_analysis.classes[0].methods) == 1
    assert utils_analysis.classes[0].methods[0].name == "render"

    # Verificar análise do main.py
    main_analysis = next(a for a in analyses if a.path == Path("main.py"))
    assert len(main_analysis.imports) == 1
    assert main_analysis.imports[0].module == "utils"
    assert main_analysis.imports[0].names == ("helper", "Formatter")
    assert "helper(21)" in main_analysis.calls or any("helper" in c for c in main_analysis.calls)


def test_dependency_graph(tmp_path: Path) -> None:
    utils_file = tmp_path / "utils.py"
    main_file = tmp_path / "main.py"
    app_file = tmp_path / "app.py"

    utils_file.write_text("def base_func(): pass\n", encoding="utf-8")
    main_file.write_text("from utils import base_func\ndef main_func(): base_func()\n", encoding="utf-8")
    app_file.write_text("from main import main_func\n", encoding="utf-8")

    analyses = analyze_directory(tmp_path)
    graph = DependencyGraph.from_analyses(analyses)

    utils_node = graph.nodes[Path("utils.py")]
    main_node = graph.nodes[Path("main.py")]
    app_node = graph.nodes[Path("app.py")]

    # Arestas corretas
    assert Path("utils.py") in main_node.imports_from
    assert Path("main.py") in utils_node.imported_by
    assert Path("main.py") in app_node.imports_from
    assert Path("app.py") in main_node.imported_by

    # Criticidade (utils.py é o mais crítico por ter dependentes transitivos)
    assert utils_node.criticality_score > main_node.criticality_score
    assert utils_node.transitive_dependents == 2  # main.py e app.py dependem dele transitivamente


def test_syntax_error_and_ignored_dirs(tmp_path: Path) -> None:
    # Arquivo com erro de sintaxe
    bad_file = tmp_path / "broken.py"
    bad_file.write_text("def invalid_syntax( :\n", encoding="utf-8")

    # Diretório ignorado
    venv_dir = tmp_path / ".venv"
    venv_dir.mkdir()
    ignored_file = venv_dir / "lib.py"
    ignored_file.write_text("x = 1\n", encoding="utf-8")

    analyses = analyze_directory(tmp_path)
    # Apenas broken.py deve ser analisado (.venv é ignorado)
    assert len(analyses) == 1
    assert analyses[0].path == Path("broken.py")
    assert analyses[0].error is not None
    assert "SyntaxError" in analyses[0].error
