"""Camada multi-agente de IA do CodeMap (Fase 2).

Este pacote expõe os sub-agentes especializados que consomem o grafo de
dependências estático produzido pela Fase 1:

- :class:`~codemap.agents.architect.ArchitectAgent` - resumo arquitetural.
- :class:`~codemap.agents.impact.ImpactAgent` - previsão de quebra.
- :class:`~codemap.agents.auditor.AuditorAgent` - auditoria de riscos.

O cliente LLM unificado (Gemini via ``google-genai`` ou Ollama local via
``httpx``) vive em :mod:`codemap.agents.base`.
"""

from __future__ import annotations

from codemap.agents.base import (
    BaseAgent,
    LLMClient,
    LLMError,
    MissingAPIKeyError,
    ProviderUnavailableError,
)

__all__ = [
    "BaseAgent",
    "LLMClient",
    "LLMError",
    "MissingAPIKeyError",
    "ProviderUnavailableError",
]
