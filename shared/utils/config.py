"""
Configuração centralizada — leitura de variáveis de ambiente.

Todas as variáveis usadas pela aplicação RAG são lidas aqui com validação.
Configure-as no local.settings.json (dev) ou App Settings (produção).
"""

import os
from dataclasses import dataclass


def _require(var_name: str) -> str:
    """Lê variável de ambiente obrigatória. Lança erro se ausente."""
    value = os.environ.get(var_name)
    if not value:
        raise EnvironmentError(
            f"Variável de ambiente '{var_name}' não configurada. "
            f"Verifique seu local.settings.json ou App Settings."
        )
    return value


def _optional(var_name: str, default: str = "") -> str:
    """Lê variável de ambiente opcional com valor padrão."""
    return os.environ.get(var_name, default)


@dataclass(frozen=True)
class AzureOpenAIConfig:
    endpoint: str
    api_key: str
    api_version: str
    chat_deployment: str
    embedding_deployment: str

    @classmethod
    def from_env(cls) -> "AzureOpenAIConfig":
        return cls(
            endpoint=_require("AZURE_OPENAI_ENDPOINT"),
            api_key=_require("AZURE_OPENAI_KEY"),
            api_version=_optional("AZURE_OPENAI_API_VERSION", "2024-10-21"),
            chat_deployment=_optional("AZURE_OPENAI_CHAT_DEPLOYMENT", "gpt-4o"),
            embedding_deployment=_optional(
                "AZURE_OPENAI_EMBEDDING_DEPLOYMENT", "text-embedding-3-small"
            ),
        )


@dataclass(frozen=True)
class AzureSearchConfig:
    endpoint: str
    api_key: str
    index_name: str

    @classmethod
    def from_env(cls) -> "AzureSearchConfig":
        return cls(
            endpoint=_require("AZURE_SEARCH_ENDPOINT"),
            api_key=_require("AZURE_SEARCH_KEY"),
            index_name=_optional("AZURE_SEARCH_INDEX_NAME", "lgpd-index"),
        )


@dataclass(frozen=True)
class StorageConfig:
    connection_string: str

    @classmethod
    def from_env(cls) -> "StorageConfig":
        return cls(
            connection_string=_require("AzureWebJobsStorage"),
        )
