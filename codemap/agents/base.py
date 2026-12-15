"""Cliente LLM unificado e base para os sub-agentes especializados.

Dois provedores são suportados, selecionáveis via ``--provider`` na CLI ou
pela variável de ambiente ``CODEMAP_PROVIDER``:

- ``gemini``: usa o SDK oficial ``google-genai`` (modelo padrão
  ``gemini-2.5-flash``). Requer ``GEMINI_API_KEY``.
- ``ollama``: faz POST HTTP para ``http://localhost:11434/api/generate``
  usando ``httpx`` com ``stream=False``.

A troca entre provedores é sempre explícita: se o Gemini falhar por falta de
chave, um erro orientativo é levantado (sem fallback silencioso para a nuvem
ou para o modelo local).
"""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Final, Iterable, Sequence

import httpx
from dotenv import find_dotenv, load_dotenv

# --------------------------------------------------------------------------- #
# Constantes de configuração e orçamento de contexto
# --------------------------------------------------------------------------- #

DEFAULT_PROVIDER: Final[str] = "gemini"
DEFAULT_GEMINI_MODEL: Final[str] = "gemini-2.5-flash"
DEFAULT_OLLAMA_MODEL: Final[str] = "qwen2.5-coder:7b"
DEFAULT_OLLAMA_HOST: Final[str] = "http://localhost:11434"
SUPPORTED_PROVIDERS: Final[frozenset[str]] = frozenset({"gemini", "ollama"})

#: Tamanho máximo, em caracteres, lido de um único arquivo-fonte.
MAX_FILE_CHARS: Final[int] = 12_000
#: Orçamento total de código-fonte injetado em um único prompt.
MAX_CONTEXT_CHARS: Final[int] = 40_000

_TRUNCATION_MARKER = "\n# ... [trecho omitido para caber no contexto] ...\n"


# --------------------------------------------------------------------------- #
# Exceções
# --------------------------------------------------------------------------- #


class LLMError(Exception):
    """Erro genérico da camada de IA."""


class MissingAPIKeyError(LLMError):
    """Chave da API ausente ou inválida para o provedor selecionado."""


class ProviderUnavailableError(LLMError):
    """O provedor selecionado não está acessível (ex.: Ollama fora do ar)."""


# --------------------------------------------------------------------------- #
# Carregamento de configuração
# --------------------------------------------------------------------------- #


def load_environment() -> None:
    """Carrega variáveis de um ``.env`` no diretório de trabalho atual.

    Usa ``find_dotenv(usecwd=True)`` para localizar o ``.env`` do projeto em
    que o usuário roda o comando, e não o do pacote instalado. Variáveis já
    presentes no ambiente têm precedência sobre o arquivo.
    """
    load_dotenv(find_dotenv(usecwd=True) or None, override=False)


def resolve_provider(provider: str | None = None) -> str:
    """Resolve o provedor efetivo a partir do argumento ou do ambiente."""
    chosen = (provider or os.getenv("CODEMAP_PROVIDER") or DEFAULT_PROVIDER).strip().lower()
    if chosen not in SUPPORTED_PROVIDERS:
        supported = ", ".join(sorted(SUPPORTED_PROVIDERS))
        raise LLMError(
            f"Provedor desconhecido: {chosen!r}. Valores suportados: {supported}."
        )
    return chosen


# --------------------------------------------------------------------------- #
# Leitura segura de trechos de código
# --------------------------------------------------------------------------- #


def _is_within_root(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def read_file_snippet(
    root: Path,
    rel_path: Path | str,
    max_chars: int = MAX_FILE_CHARS,
) -> str:
    """Lê um arquivo de forma segura, respeitando ``root`` e um limite de tamanho.

    Nunca levanta exceção: problemas de leitura retornam uma string curta e
    legível que pode ser injetada diretamente no prompt. Arquivos maiores que
    ``max_chars`` têm o miolo omitido, preservando início e fim.
    """
    candidate = Path(rel_path)
    if candidate.is_absolute():
        resolved = candidate.resolve()
    else:
        resolved = (root / candidate).resolve()

    root_resolved = root.resolve()
    if not _is_within_root(resolved, root_resolved):
        return f"# [acesso negado: {rel_path} está fora do projeto {root_resolved}]"

    if not resolved.exists():
        return f"# [arquivo não encontrado: {rel_path}]"
    if not resolved.is_file():
        return f"# [não é um arquivo regular: {rel_path}]"

    try:
        content = resolved.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:  # pragma: no cover - depende do sistema de arquivos
        return f"# [erro de leitura em {rel_path}: {exc}]"

    if "\x00" in content:
        return f"# [arquivo binário ignorado: {rel_path}]"

    if len(content) <= max_chars:
        return content

    head_budget = max_chars // 2
    tail_budget = max_chars - head_budget
    head = content[:head_budget]
    tail = content[len(content) - tail_budget :]
    omitted_lines = content[head_budget : len(content) - tail_budget].count("\n")
    marker = f"\n# ... [{omitted_lines} linhas omitidas para caber no contexto] ...\n"
    return head + marker + tail


def truncate_to_budget(parts: Sequence[str], max_total_chars: int) -> list[str]:
    """Divide um orçamento de caracteres igualmente entre várias partes.

    Cada parte é truncada ao seu quinhão, garantindo que a soma final não
    ultrapasse ``max_total_chars``. Partes vazias recebem no mínimo 1 caractere
    de cota para evitar divisão por zero.
    """
    if not parts:
        return []
    per_part = max(1, max_total_chars // len(parts))
    truncated: list[str] = []
    for part in parts:
        if len(part) <= per_part:
            truncated.append(part)
            continue
        head = part[: per_part // 2]
        tail = part[len(part) - (per_part - per_part // 2) :]
        truncated.append(head + _TRUNCATION_MARKER + tail)
    return truncated


def format_code_blocks(sections: Iterable[tuple[str, str]]) -> str:
    """Formata pares ``(legenda, código)`` como blocos Markdown para o prompt."""
    blocks: list[str] = []
    for label, code in sections:
        blocks.append(f"### {label}\n```python\n{code.rstrip()}\n```")
    return "\n\n".join(blocks)


# --------------------------------------------------------------------------- #
# Cliente LLM
# --------------------------------------------------------------------------- #


class LLMClient:
    """Cliente unificado para Gemini (``google-genai``) e Ollama (``httpx``)."""

    def __init__(self, provider: str | None = None, model: str | None = None) -> None:
        load_environment()
        self.provider = resolve_provider(provider)
        self.model = model or self._default_model()
        self._gemini_client = None  # criado de forma preguiçosa

    # -- Configuração ------------------------------------------------------- #

    def _default_model(self) -> str:
        if self.provider == "gemini":
            return os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
        return os.getenv("OLLAMA_MODEL") or DEFAULT_OLLAMA_MODEL

    def _ollama_host(self) -> str:
        return os.getenv("OLLAMA_HOST") or DEFAULT_OLLAMA_HOST

    # -- API pública -------------------------------------------------------- #

    def generate(self, prompt: str, system: str | None = None) -> str:
        """Envia ``prompt`` ao provedor configurado e retorna o texto gerado."""
        if self.provider == "gemini":
            return self._generate_gemini(prompt, system)
        return self._generate_ollama(prompt, system)

    # -- Gemini ------------------------------------------------------------- #

    def _generate_gemini(self, prompt: str, system: str | None) -> str:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise MissingAPIKeyError(
                "GEMINI_API_KEY não configurada.\n"
                "Como resolver:\n"
                "  1. Copie o exemplo: cp .env.example .env\n"
                "  2. Obtenha uma chave gratuita em https://aistudio.google.com/apikey\n"
                "  3. Preencha 'GEMINI_API_KEY=...' no arquivo .env\n"
                "Alternativa: use um modelo local com 'codemap ... --provider ollama'."
            )

        try:
            from google import genai
            from google.genai import errors as genai_errors
            from google.genai import types as genai_types
        except ImportError as exc:  # pragma: no cover - dependência declarada
            raise LLMError(
                "O SDK 'google-genai' não está instalado. "
                "Instale com: pip install 'google-genai>=1.0.0'."
            ) from exc

        if self._gemini_client is None:
            self._gemini_client = genai.Client(api_key=api_key)

        config = genai_types.GenerateContentConfig(
            system_instruction=system,
            temperature=0.2,
        )

        try:
            response = self._gemini_client.models.generate_content(
                model=self.model,
                contents=prompt,
                config=config,
            )
        except genai_errors.APIError as exc:
            raise LLMError(self._describe_gemini_error(exc)) from exc
        except Exception as exc:  # pragma: no cover - rede/SDK
            raise LLMError(f"Falha ao consultar o Gemini: {exc}") from exc

        text = getattr(response, "text", None)
        if not text:
            raise LLMError("O Gemini retornou uma resposta vazia.")
        return text

    @staticmethod
    def _describe_gemini_error(exc: Exception) -> str:
        code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
        if code in (401, 403):
            return (
                "A GEMINI_API_KEY foi rejeitada (não autorizada). "
                "Confira a chave em https://aistudio.google.com/apikey."
            )
        if code == 429:
            return "Cota do Gemini esgotada (HTTP 429). Tente novamente mais tarde."
        if code == 404:
            return f"Modelo '{exc}' não encontrado. Ajuste GEMINI_MODEL no .env."
        return f"Erro da API Gemini: {exc}"

    # -- Ollama ------------------------------------------------------------- #

    def _generate_ollama(self, prompt: str, system: str | None) -> str:
        url = f"{self._ollama_host().rstrip('/')}/api/generate"
        payload = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
        }
        if system:
            payload["system"] = system

        try:
            response = httpx.post(url, json=payload, timeout=httpx.Timeout(300.0, connect=5.0))
        except httpx.ConnectError as exc:
            raise ProviderUnavailableError(
                f"Não foi possível conectar ao Ollama em {self._ollama_host()}.\n"
                "Verifique se o servidor está rodando ('ollama serve') e se o "
                f"modelo foi baixado ('ollama pull {self.model}')."
            ) from exc
        except httpx.HTTPError as exc:  # pragma: no cover - rede
            raise ProviderUnavailableError(f"Falha de rede ao consultar o Ollama: {exc}") from exc

        if response.status_code == 404:
            raise ProviderUnavailableError(
                f"Modelo '{self.model}' não encontrado no Ollama. "
                f"Baixe com: ollama pull {self.model}"
            )
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:  # pragma: no cover - erro de servidor
            raise LLMError(f"Ollama retornou erro HTTP {response.status_code}.") from exc

        try:
            data = response.json()
        except ValueError as exc:
            raise LLMError("O Ollama retornou uma resposta que não é JSON válido.") from exc

        text = data.get("response")
        if not text:
            raise LLMError("O Ollama retornou uma resposta vazia.")
        return text


# --------------------------------------------------------------------------- #
# Base para os sub-agentes
# --------------------------------------------------------------------------- #


class BaseAgent(ABC):
    """Base para os sub-agentes especializados do CodeMap.

    Cada sub-agente recebe um :class:`LLMClient` já configurado (injeção de
    dependência, o que facilita mockar a LLM nos testes) e a raiz do projeto
    analisado, usada para ler o código-fonte real com segurança.
    """

    #: Instrução de sistema enviada ao provedor em todas as chamadas.
    system_prompt: str = (
        "Você é um engenheiro de software sênior especializado em arquitetura "
        "Python. Responda sempre em português do Brasil, em Markdown. "
        "Baseie-se exclusivamente no contexto fornecido e nunca invente "
        "arquivos, funções ou dependências que não estejam nele. "
        "Seja específico e cite os caminhos de arquivo reais."
    )

    def __init__(self, client: LLMClient, root: Path) -> None:
        self.client = client
        self.root = Path(root)

    # -- Helpers de leitura (delegam para funções de módulo) ---------------- #

    def read_snippet(self, rel_path: Path | str, max_chars: int = MAX_FILE_CHARS) -> str:
        return read_file_snippet(self.root, rel_path, max_chars=max_chars)

    def _call_llm(self, prompt: str) -> str:
        return self.client.generate(prompt, system=self.system_prompt)

    @abstractmethod
    def run(self, *args, **kwargs) -> str:
        """Executa o sub-agente e retorna um relatório em Markdown."""
        raise NotImplementedError
