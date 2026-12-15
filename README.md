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

## 🧠 Fase 2 (Camada Multi-Agente de IA)

Sobre o grafo estático da Fase 1, o CodeMap adiciona sub-agentes especializados que leem o código-fonte real e produzem relatórios em Markdown. Os provedores de LLM são configuráveis: **Gemini** (nuvem, via `google-genai`) ou **Ollama** (local, via `httpx`).

### Sub-agentes

- **Arquiteto (`codemap/agents/architect.py`)**: monta um contexto enxuto a partir do grafo (módulos, classes, funções, conexões e ciclos detectados via SCC) **sem** enviar o código-fonte inteiro, e produz um relatório arquitetural: papel de cada módulo, fluxo principal e alertas de acoplamento/ciclos.
- **Impacto (`codemap/agents/impact.py`)**: dado um arquivo-alvo, lê o código do alvo e **apenas** o dos arquivos em `imported_by` (dependentes diretos), prevendo o que quebra se assinaturas ou retornos mudarem.
- **Auditor (`codemap/agents/auditor.py`)**: seleciona os 3 arquivos de maior `criticality_score`, lê seus códigos e aponta riscos técnicos: tratamento de exceções ausente, acoplamento rígido e riscos de bug.

### Comandos

```bash
codemap scan .                                   # análise estática, sem IA (Fase 1)
codemap explain . --provider gemini              # resumo arquitetural
codemap impact codemap/graph.py --path .         # impacto de alterar um arquivo
codemap audit . --provider ollama                # auditoria dos mais críticos
```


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

### Configuração da IA

Copie o exemplo de ambiente e preencha a chave (necessária apenas para o provedor `gemini`):

```bash
cp .env.example .env
```

- `CODEMAP_PROVIDER`: `gemini` (padrão) ou `ollama`.
- `GEMINI_API_KEY`: obtenha gratuitamente em <https://aistudio.google.com/apikey>.
- `OLLAMA_MODEL`: modelo local (padrão `qwen2.5-coder:7b`). Requer `ollama serve` e `ollama pull qwen2.5-coder:7b`.

O provedor também pode ser escolhido por comando com `--provider`. Sem uma
chave válida, o CodeMap exibe um erro orientativo em vez de falhar de forma
enigmática.

---

## 📄 Licença

Licensed under the MIT License (see https://opensource.org/licenses/MIT)
