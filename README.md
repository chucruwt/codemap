# CodeMap

Ferramenta CLI para mapeamento estático de dependências de projetos Python usando `ast` (Abstract Syntax Tree).

## 🚀 Fase 1 (Core Estático)

Esta versão implementa o motor de análise estática e cálculo de criticidade de dependências sem chamadas de IA.

### Funcionalidades

- **Analyzer (`codemap/analyzer.py`)**: Varre recursivamente o diretório raiz do projeto (ignorando `.git`, `__pycache__`, `.venv`, etc.), processando arquivos `.py` com o módulo nativo `ast`. Extrai com robustez imports absolutos e relativos, classes, métodos, funções de nível superior e chamadas (`ast.Call`), tratando `SyntaxError` graciosamente.
- **Grafo de Dependências (`codemap/graph.py`)**: Constrói o grafo direcionado interno, resolvendo imports entre os arquivos do próprio repositório e calculando métricas de criticidade com base em dependentes diretos e transitivos.
- **CLI (`codemap/cli.py`)**: Interface interativa rica utilizando `Typer` e `Rich`, exibindo:
  1. **Painel de Resumo** com estatísticas globais do projeto.
  2. **Tabela de Criticidade** ordenada por pontuação de impacto.
  3. **Árvore de Dependências** estruturada para visualização rápida.

---

## 🛠️ Instalação e Uso

1. Crie e ative um ambiente virtual:
   ```bash
   python -m venv .venv
   source .venv/bin/activate
   ```

2. Instale o pacote em modo editável com dependências de desenvolvimento:
   ```bash
   pip install -e ".[dev]"
   ```

3. Execute os testes unitários:
   ```bash
   pytest
   ```

4. Execute o scanner em qualquer projeto Python:
   ```bash
   codemap scan .
   ```

---

## 📄 Licença

Licensed under the MIT License (see https://opensource.org/licenses/MIT)
