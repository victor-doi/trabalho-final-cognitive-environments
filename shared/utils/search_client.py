"""
Factory para Azure AI Search client.

Fornece métodos para criar índices vetoriais e fazer upload/busca de documentos.
O índice é otimizado para documentos legais com campos de metadados extras
(page_ref, section, keywords).
"""

import logging
from azure.core.credentials import AzureKeyCredential
from azure.search.documents import SearchClient
from azure.search.documents.indexes import SearchIndexClient
from azure.search.documents.indexes.models import (
    HnswAlgorithmConfiguration,
    SearchableField,
    SearchField,
    SearchFieldDataType,
    SearchIndex,
    SimpleField,
    VectorSearch,
    VectorSearchProfile,
)
from azure.search.documents.models import VectorizedQuery
from .config import AzureSearchConfig

logger = logging.getLogger(__name__)


def _get_index_client() -> tuple[SearchIndexClient, AzureSearchConfig]:
    """Retorna client para gerenciamento de índices."""
    config = AzureSearchConfig.from_env()
    credential = AzureKeyCredential(config.api_key)
    client = SearchIndexClient(endpoint=config.endpoint, credential=credential)
    return client, config


def _get_search_client(index_name: str | None = None) -> tuple[SearchClient, AzureSearchConfig]:
    """Retorna client para operações de busca/upload em um índice."""
    config = AzureSearchConfig.from_env()
    credential = AzureKeyCredential(config.api_key)
    idx = index_name or config.index_name
    client = SearchClient(endpoint=config.endpoint, index_name=idx, credential=credential)
    return client, config


def ensure_index_exists(
    index_name: str | None = None,
    vector_dimensions: int = 1536,
) -> str:
    """
    Verifica se o índice existe no AI Search. Se não existir, cria com schema otimizado
    para documentos legais (campos extras: page_ref, section, keywords).

    Returns:
        Nome do índice criado/existente
    """
    index_client, config = _get_index_client()
    idx = index_name or config.index_name

    try:
        existing_indexes = [i.name for i in index_client.list_indexes()]
        if idx in existing_indexes:
            logger.info("Índice '%s' já existe.", idx)
            return idx
    except Exception as e:
        logger.warning("Erro ao listar índices: %s", e)

    fields = [
        SimpleField(
            name="id",
            type=SearchFieldDataType.String,
            key=True,
            filterable=True,
        ),
        SimpleField(
            name="chunk_id",
            type=SearchFieldDataType.Int32,
            filterable=True,
            sortable=True,
        ),
        SearchableField(
            name="title",
            type=SearchFieldDataType.String,
        ),
        SearchableField(
            name="content",
            type=SearchFieldDataType.String,
        ),
        SimpleField(
            name="source_document",
            type=SearchFieldDataType.String,
            filterable=True,
        ),
        SimpleField(
            name="page_ref",
            type=SearchFieldDataType.String,
            filterable=True,
        ),
        SimpleField(
            name="section",
            type=SearchFieldDataType.String,
            filterable=True,
        ),
        SimpleField(
            name="ingested_at",
            type=SearchFieldDataType.String,
            filterable=True,
            sortable=True,
        ),
        SearchField(
            name="content_vector",
            type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
            searchable=True,
            vector_search_dimensions=vector_dimensions,
            vector_search_profile_name="default-vector-profile",
        ),
    ]

    vector_search = VectorSearch(
        algorithms=[
            HnswAlgorithmConfiguration(name="default-hnsw"),
        ],
        profiles=[
            VectorSearchProfile(
                name="default-vector-profile",
                algorithm_configuration_name="default-hnsw",
            ),
        ],
    )

    index = SearchIndex(
        name=idx,
        fields=fields,
        vector_search=vector_search,
    )

    index_client.create_or_update_index(index)
    logger.info("Índice '%s' criado com sucesso (dims=%d).", idx, vector_dimensions)
    return idx


def upload_documents(
    documents: list[dict],
    index_name: str | None = None,
) -> int:
    """
    Faz upload de documentos para o índice do AI Search em batches de 100.

    Returns:
        Número de documentos enviados com sucesso
    """
    search_client, _ = _get_search_client(index_name)

    batch_size = 100
    total_uploaded = 0

    for i in range(0, len(documents), batch_size):
        batch = documents[i : i + batch_size]
        result = search_client.upload_documents(documents=batch)
        succeeded = sum(1 for r in result if r.succeeded)
        total_uploaded += succeeded
        logger.info(
            "Batch %d: %d/%d documentos indexados.",
            i // batch_size + 1,
            succeeded,
            len(batch),
        )

    return total_uploaded


def hybrid_search(
    query_text: str,
    query_vector: list[float],
    top_n: int = 5,
    index_name: str | None = None,
) -> list[dict]:
    """
    Busca híbrida (texto + vetor) no AI Search com Reciprocal Rank Fusion.

    Args:
        query_text: Texto da consulta (busca full-text BM25)
        query_vector: Vetor de embeddings da consulta (busca semântica)
        top_n: Número máximo de resultados
        index_name: Nome do índice (usa padrão se None)

    Returns:
        Lista de documentos ordenados por relevância
    """
    search_client, _ = _get_search_client(index_name)

    vector_query = VectorizedQuery(
        vector=query_vector,
        k_nearest_neighbors=top_n,
        fields="content_vector",
    )

    results = search_client.search(
        search_text=query_text,
        vector_queries=[vector_query],
        top=top_n,
        select=["id", "chunk_id", "title", "content", "source_document", "page_ref", "section"],
    )

    documents = []
    for result in results:
        documents.append(
            {
                "id": result["id"],
                "chunk_id": result.get("chunk_id"),
                "title": result.get("title", ""),
                "content": result["content"],
                "source_document": result.get("source_document", ""),
                "page_ref": result.get("page_ref", ""),
                "section": result.get("section", ""),
                "score": result["@search.score"],
            }
        )

    logger.info("Busca híbrida retornou %d resultados (top score: %.4f).", len(documents), documents[0]["score"] if documents else 0)
    return documents


def list_all_chunks(index_name: str | None = None, top: int = 100) -> list[dict]:
    """Lista todos os chunks indexados (para debug e verificação)."""
    search_client, _ = _get_search_client(index_name)

    results = search_client.search(
        search_text="*",
        top=top,
        select=["id", "chunk_id", "title", "source_document", "page_ref", "section", "ingested_at"],
        order_by=["chunk_id asc"],
    )

    return [
        {
            "id": r["id"],
            "chunk_id": r.get("chunk_id"),
            "title": r.get("title"),
            "source_document": r.get("source_document"),
            "page_ref": r.get("page_ref"),
            "section": r.get("section"),
            "ingested_at": r.get("ingested_at"),
        }
        for r in results
    ]
