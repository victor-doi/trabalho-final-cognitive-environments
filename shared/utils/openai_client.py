"""
Factory para Azure OpenAI client.

Fornece métodos para chat completions e embeddings usando o SDK openai.
"""

import logging
from openai import AzureOpenAI
from .config import AzureOpenAIConfig

logger = logging.getLogger(__name__)

_client: AzureOpenAI | None = None
_config: AzureOpenAIConfig | None = None


def _get_client() -> tuple[AzureOpenAI, AzureOpenAIConfig]:
    """Retorna client singleton (reutiliza conexão entre chamadas)."""
    global _client, _config
    if _client is None:
        _config = AzureOpenAIConfig.from_env()
        _client = AzureOpenAI(
            azure_endpoint=_config.endpoint,
            api_key=_config.api_key,
            api_version=_config.api_version,
        )
        logger.info("Azure OpenAI client inicializado: %s", _config.endpoint)
    return _client, _config


def get_chat_completion(
    messages: list[dict],
    temperature: float = 0.3,
    max_tokens: int = 16384,
    response_format: dict | None = None,
) -> str:
    """
    Envia mensagens para o modelo de chat e retorna a resposta como string.

    Args:
        messages: Lista de mensagens no formato OpenAI
        temperature: Controle de criatividade (0.0 = determinístico, 1.0 = criativo)
        max_tokens: Limite de tokens na resposta
        response_format: Formato de resposta (ex: {"type": "json_object"})

    Returns:
        Conteúdo da resposta do modelo (string)
    """
    client, config = _get_client()

    kwargs = {
        "model": config.chat_deployment,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if response_format:
        kwargs["response_format"] = response_format

    logger.info(
        "Chamando chat completion (deployment=%s, msgs=%d)",
        config.chat_deployment,
        len(messages),
    )

    response = client.chat.completions.create(**kwargs)
    content = response.choices[0].message.content

    logger.info(
        "Resposta recebida: %d tokens (prompt=%d, completion=%d)",
        response.usage.total_tokens,
        response.usage.prompt_tokens,
        response.usage.completion_tokens,
    )

    return content


def get_embeddings(text: str | list[str]) -> list[list[float]]:
    """
    Calcula embeddings para um texto ou lista de textos.

    Args:
        text: Texto(s) para calcular embeddings

    Returns:
        Lista de vetores de embeddings (cada vetor tem 1536 dimensões para text-embedding-3-small)
    """
    client, config = _get_client()

    if isinstance(text, str):
        text = [text]

    logger.info(
        "Calculando embeddings (deployment=%s, textos=%d)",
        config.embedding_deployment,
        len(text),
    )

    response = client.embeddings.create(
        model=config.embedding_deployment,
        input=text,
    )

    return [item.embedding for item in response.data]


def get_single_embedding(text: str) -> list[float]:
    """Calcula embedding para um único texto. Retorna vetor de 1536 floats."""
    return get_embeddings(text)[0]
