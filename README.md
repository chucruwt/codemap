# 🗺️ CodeMap v2.0

Analisador estático de arquitetura, preditor de impacto e visualizador interativo para repositórios multi-linguagem — impulsionado por um **motor nativo em Rust + Tree-sitter** e **sub-agentes de IA cirúrgicos** (Google Gemini ou Ollama local).

> **Participando da competição da comunidade [CodeNexus](https://discord.gg/XfA5krbeEh)** — deixe uma ⭐ se o projeto te ajudar!

---

## ✨ O que o CodeMap faz

* **Motor Nativo Multi-Linguagem (Rust + Tree-sitter):** Varre repositórios em paralelo (`rayon` + `ignore`) sem executar o código, mapeando classes, structs, interfaces, funções, métodos e imports internos em:
  * **Python** (`.py`)
  * **JavaScript / TypeScript** (`.js`, `.jsx`, `.ts`, `.tsx`)
  * **Rust** (`.rs`)
  * **Go** (`.go`)
  * **Java** (`.java`)
  * **C / C++** (`.c`, `.h`, `.cpp`, `.hpp`)
* **Ranking de Criticidade (`codemap scan`):** Calcula automaticamente a pontuação de risco de cada arquivo com base em seus dependentes diretos e transitivos.
* **Sub-Agentes de IA Cirúrgicos (`explain`, `impact`, `audit`):** Em vez de enviar o projeto inteiro para o LLM, filtra apenas o subgrafo relevante para explicar a arquitetura, prever o que pode quebrar antes de uma refatoração e auditar os arquivos mais críticos.
* **Painel Web Interativo (`codemap web`):** Gera um dashboard HTML em modo escuro com grafo de forças interativo, busca de arquivos e inspetor de símbolos e dependências.

---

## 🚀 Instalação

### Pré-requisitos
* Python **3.10+**
* Compilador **Rust** (`cargo` / `rustc`) — [instale via rustup](https://rustup.rs/)

### Passo a passo

```bash
# 1. Clone o repositório
git clone https://github.com/chucruwt/codemap.git
cd codemap

# 2. Crie e ative o ambiente virtual
python -m venv .venv
source .venv/bin/activate  # No Windows: .venv\Scripts\activate

# 3. Instale o maturin e compile a extensão nativa Rust + pacote Python
pip install maturin
pip install -e .
```

*(Opcional)* Para usar os comandos com IA na nuvem, copie `.env.example` para `.env` e adicione sua chave:
```bash
cp .env.example .env
# Edite o .env e defina GEMINI_API_KEY=sua_chave_aqui (modelo padrão: gemini-3.5-flash-lite)
```
Ou use **Ollama** localmente sem precisar de chave de API (`--provider ollama`).

---

## 🛠️ Como Usar

```bash
# Análise estática, ranking de criticidade e árvore de dependências
codemap scan .

# Dashboard visual interativo no navegador
codemap web .

# Explicação arquitetural com IA
codemap explain . --provider gemini

# Previsão de impacto antes de alterar um arquivo específico
codemap impact codemap/graph.py --path . --provider gemini

# Auditoria técnica nos arquivos mais críticos do projeto
codemap audit . --top 3 --provider ollama
```

---

## 🏗️ Arquitetura Híbrida (Rust + Python)

```text
codemap/
├── rust/                  # Núcleo nativo (PyO3 + Tree-sitter + Rayon)
│   └── src/
│       ├── parser.rs      # Varredura paralela e extração AST multi-linguagem
│       ├── graph.rs       # Resolução de imports, fecho transitivo e criticidade
│       └── lib.rs         # Bindings Python via abi3 wheel
├── codemap/
│   ├── analyzer.py        # Interface Python para o motor Rust
│   ├── graph.py           # Estrutura do grafo de dependências
│   ├── agents/            # Sub-agentes de IA (Architect, Impact, Auditor)
│   ├── visualizer.py      # Gerador do dashboard web interativo
│   └── cli.py             # Interface de linha de comando (Typer + Rich)
└── tests/                 # Suíte de 59 testes automatizados (Python + Multi-linguagem)
```

---

## 🧪 Rodando os Testes

```bash
pip install pytest
pytest
```

---

## 📄 Licença

Distribuído sob a licença **MIT**. Veja `LICENSE` para mais informações.