"""
Trabalho Final — RAG sobre Legislação Brasileira (LGPD)
Disciplina: Serviços Cognitivos em Cloud

Endpoints:
  POST /api/ingest        → Pipeline de ingestão: lê documento do Blob → chunking semântico
                            → embeddings → indexação no Azure AI Search
  POST /api/ingest/text   → Ingestão direta de texto (sem Blob) — útil para testes
  POST /api/query         → Consulta RAG: pergunta → busca vetorial → LLM → resposta fundamentada
  GET  /api/chunks        → Lista os chunks indexados (debug)
  GET  /api/health        → Health check

Variáveis de ambiente necessárias:
  AzureWebJobsStorage              — Connection string do Storage Account
  AZURE_OPENAI_ENDPOINT            — Endpoint do Azure OpenAI
  AZURE_OPENAI_KEY                 — API Key do Azure OpenAI
  AZURE_OPENAI_API_VERSION         — Versão da API (default: 2024-10-21)
  AZURE_OPENAI_CHAT_DEPLOYMENT     — Nome do deployment GPT-4o (default: gpt-4o)
  AZURE_OPENAI_EMBEDDING_DEPLOYMENT— Nome do deployment de embeddings (default: text-embedding-3-small)
  AZURE_SEARCH_ENDPOINT            — Endpoint do Azure AI Search
  AZURE_SEARCH_KEY                 — Admin Key do Azure AI Search
  AZURE_SEARCH_INDEX_NAME          — Nome do índice (default: lgpd-index)
  RAG_TOP_N                        — Número de chunks para RAG (default: 5)
"""

import hashlib
import json
import logging
import os
import sys
from datetime import datetime, timezone

import azure.functions as func

sys.path.insert(0, os.path.dirname(__file__))

from shared.utils.blob_helpers import extract_text_from_blob, write_json_blob
from shared.utils.openai_client import get_chat_completion, get_embeddings, get_single_embedding
from shared.utils.search_client import (
    ensure_index_exists,
    hybrid_search,
    list_all_chunks,
    upload_documents,
)

app = func.FunctionApp()

PROMPTS_DIR = os.path.join(os.path.dirname(__file__), "prompts")
TOP_N = int(os.environ.get("RAG_TOP_N", "5"))


def _load_prompt(filename: str) -> str:
    with open(os.path.join(PROMPTS_DIR, filename), "r", encoding="utf-8") as f:
        return f.read()


# ─────────────────────────────────────────────────────────────────────────────
# Pipeline de ingestão (shared)
# ─────────────────────────────────────────────────────────────────────────────

def _run_ingest_pipeline(document_text: str, source_name: str) -> dict:
    """
    Executa o pipeline completo de ingestão a partir de texto já extraído:
      1. Chunking semântico via LLM
      2. Geração de embeddings (text-embedding-3-small)
      3. Indexação no Azure AI Search

    Args:
        document_text: Texto completo do documento
        source_name: Nome do arquivo/fonte (usado como metadado)

    Returns:
        dict com total_chunks, indexed, chunks_summary
    """
    if not document_text.strip():
        raise ValueError(f"Documento '{source_name}' está vazio ou sem texto extraível.")

    logging.info("📝 Texto recebido: %d caracteres (fonte: %s)", len(document_text), source_name)

    # ── 1. Chunking semântico via LLM ────────────────────────────────────────
    system_prompt = _load_prompt("chunking_system.md")
    user_message = (
        f"Processe o seguinte documento e divida em chunks semânticos:\n\n{document_text}"
    )

    logging.info("🔪 Iniciando chunking semântico...")
    raw_response = get_chat_completion(
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ],
        temperature=0.1,
        response_format={"type": "json_object"},
    )

    parsed = json.loads(raw_response)
    chunks = parsed.get("chunks", parsed) if isinstance(parsed, dict) else parsed
    if not isinstance(chunks, list):
        chunks = [chunks]

    logging.info("✅ %d chunks gerados pelo LLM", len(chunks))

    # ── 2. Garantir que o índice existe ──────────────────────────────────────
    index_name = ensure_index_exists()

    # ── 3. Gerar embeddings em batches de 16 ─────────────────────────────────
    contents = [c.get("content", "") for c in chunks]
    all_embeddings: list[list[float]] = []

    logging.info("🧮 Gerando embeddings para %d chunks...", len(chunks))
    for i in range(0, len(contents), 16):
        batch_embeddings = get_embeddings(contents[i : i + 16])
        all_embeddings.extend(batch_embeddings)

    # ── 4. Montar documentos e indexar ───────────────────────────────────────
    ingested_at = datetime.now(timezone.utc).isoformat()
    documents = []
    for i, chunk in enumerate(chunks):
        doc_id = hashlib.md5(
            f"{source_name}_{chunk.get('chunk_id', i + 1)}".encode()
        ).hexdigest()

        metadata = chunk.get("metadata", {})

        documents.append({
            "id": doc_id,
            "chunk_id": chunk.get("chunk_id", i + 1),
            "title": chunk.get("title", f"Chunk {i + 1}"),
            "content": chunk.get("content", ""),
            "source_document": source_name,
            "page_ref": metadata.get("page_ref", ""),
            "section": metadata.get("section", ""),
            "ingested_at": ingested_at,
            "content_vector": all_embeddings[i],
        })

    uploaded = upload_documents(documents, index_name)
    logging.info("✅ Indexação concluída: %d/%d docs em '%s'", uploaded, len(documents), index_name)

    return {
        "total_chunks": len(chunks),
        "indexed": uploaded,
        "index_name": index_name,
        "source_document": source_name,
        "ingested_at": ingested_at,
        "chunks_summary": [
            {
                "chunk_id": d["chunk_id"],
                "title": d["title"],
                "page_ref": d["page_ref"],
                "chars": len(d["content"]),
            }
            for d in documents
        ],
    }


# ─────────────────────────────────────────────────────────────────────────────
# Endpoint 1: POST /api/ingest — Ingestão a partir do Blob Storage
# ─────────────────────────────────────────────────────────────────────────────

@app.route(route="ingest", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def http_ingest(req: func.HttpRequest) -> func.HttpResponse:
    """
    POST /api/ingest
    Body JSON: {"container": "documents", "blob_name": "lgpd.txt"}

    Lê o arquivo do Blob Storage, executa o pipeline de chunking + embeddings
    e indexa os chunks no Azure AI Search.
    """
    logging.info("📥 Requisição de ingestão recebida")

    try:
        body = req.get_json()
    except ValueError:
        return func.HttpResponse(
            json.dumps({"error": "Body JSON inválido."}),
            mimetype="application/json",
            status_code=400,
        )

    blob_name = body.get("blob_name", "").strip()
    container = body.get("container", "documents").strip()

    if not blob_name:
        return func.HttpResponse(
            json.dumps({"error": "'blob_name' é obrigatório."}),
            mimetype="application/json",
            status_code=400,
        )

    try:
        document_text = extract_text_from_blob(container, blob_name)
        result = _run_ingest_pipeline(document_text, blob_name)

        write_json_blob(
            "chunks",
            f"{blob_name.rsplit('.', 1)[0]}/chunks.json",
            result["chunks_summary"],
        )

        return func.HttpResponse(
            json.dumps({"status": "ok", **result}, ensure_ascii=False, indent=2),
            mimetype="application/json",
            status_code=200,
        )
    except Exception as e:
        logging.exception("❌ Erro no pipeline de ingestão: %s", e)
        return func.HttpResponse(
            json.dumps({"error": str(e)}),
            mimetype="application/json",
            status_code=500,
        )


# ─────────────────────────────────────────────────────────────────────────────
# Endpoint 2: POST /api/ingest/text — Ingestão de texto direto (sem Blob)
# ─────────────────────────────────────────────────────────────────────────────

@app.route(route="ingest/text", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def http_ingest_text(req: func.HttpRequest) -> func.HttpResponse:
    """
    POST /api/ingest/text
    Body JSON: {"text": "Conteúdo do documento...", "source_name": "meu_doc.txt"}

    Útil para testes locais sem precisar de Blob Storage.
    Aceita texto direto no body e executa o pipeline completo de ingestão.
    """
    logging.info("📥 Ingestão de texto direto recebida")

    try:
        body = req.get_json()
    except ValueError:
        return func.HttpResponse(
            json.dumps({"error": "Body JSON inválido."}),
            mimetype="application/json",
            status_code=400,
        )

    text = body.get("text", "").strip()
    source_name = body.get("source_name", "documento_direto.txt").strip()

    if not text:
        return func.HttpResponse(
            json.dumps({"error": "'text' é obrigatório e não pode ser vazio."}),
            mimetype="application/json",
            status_code=400,
        )

    try:
        result = _run_ingest_pipeline(text, source_name)
        return func.HttpResponse(
            json.dumps({"status": "ok", **result}, ensure_ascii=False, indent=2),
            mimetype="application/json",
            status_code=200,
        )
    except Exception as e:
        logging.exception("❌ Erro no pipeline de ingestão (texto direto): %s", e)
        return func.HttpResponse(
            json.dumps({"error": str(e)}),
            mimetype="application/json",
            status_code=500,
        )


# ─────────────────────────────────────────────────────────────────────────────
# Endpoint 3: POST /api/query — Consulta RAG
# ─────────────────────────────────────────────────────────────────────────────

@app.route(route="query", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def http_query(req: func.HttpRequest) -> func.HttpResponse:
    """
    POST /api/query
    Body JSON: {"question": "Quais são os direitos do titular de dados?"}

    Pipeline RAG:
      1. Gera embedding da pergunta
      2. Busca híbrida (vetor + BM25) no Azure AI Search
      3. Monta contexto com os top-N chunks
      4. Chama GPT-4o com o prompt RAG
      5. Retorna resposta estruturada com fontes e scores
    """
    logging.info("🔍 Consulta RAG recebida")

    try:
        body = req.get_json()
        question = body.get("question", "").strip()
    except (ValueError, AttributeError):
        return func.HttpResponse(
            json.dumps({"error": 'Body inválido. Envie: {"question": "sua pergunta"}'}),
            mimetype="application/json",
            status_code=400,
        )

    if not question:
        return func.HttpResponse(
            json.dumps({"error": "'question' é obrigatório e não pode ser vazio."}),
            mimetype="application/json",
            status_code=400,
        )

    logging.info("❓ Pergunta: %s", question)

    # ── 1. Embedding da pergunta ──────────────────────────────────────────────
    logging.info("🧮 Calculando embedding da pergunta...")
    question_embedding = get_single_embedding(question)

    # ── 2. Busca híbrida no AI Search ─────────────────────────────────────────
    logging.info("🔎 Buscando top %d chunks (busca híbrida)...", TOP_N)
    search_results = hybrid_search(
        query_text=question,
        query_vector=question_embedding,
        top_n=TOP_N,
    )

    if not search_results:
        logging.warning("⚠️ Nenhum chunk encontrado no índice.")
        return func.HttpResponse(
            json.dumps({
                "answer": "Não há documentos indexados na base de conhecimento. "
                          "Execute o endpoint /api/ingest primeiro para indexar documentos.",
                "confidence": "low",
                "sources": [],
                "found_in_context": False,
            }),
            mimetype="application/json",
            status_code=200,
        )

    logging.info(
        "📦 %d chunks recuperados (melhor score: %.4f)",
        len(search_results),
        search_results[0]["score"],
    )

    # ── 3. Montar contexto ────────────────────────────────────────────────────
    context_parts = []
    for i, chunk in enumerate(search_results, 1):
        context_parts.append(
            f"[CHUNK {i} - {chunk.get('title', 'Sem título')}]\n{chunk['content']}"
        )
    context = "\n\n---\n\n".join(context_parts)

    # ── 4. Chamada ao LLM com prompt RAG ─────────────────────────────────────
    system_prompt = _load_prompt("rag_system.md")
    user_message = (
        f"## Contexto (chunks recuperados da base de conhecimento):\n\n{context}"
        f"\n\n---\n\n## Pergunta do usuário:\n{question}"
    )

    logging.info("🤖 Chamando GPT-4o com %d chunks de contexto...", len(search_results))
    raw_response = get_chat_completion(
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ],
        temperature=0.1,
        response_format={"type": "json_object"},
    )

    # ── 5. Parse e enriquecimento da resposta ─────────────────────────────────
    try:
        result = json.loads(raw_response)
    except json.JSONDecodeError:
        result = {"answer": raw_response, "confidence": "medium", "sources": [], "found_in_context": True}

    # Enriquecer sources com metadados da busca vetorial
    result["sources"] = [
        {
            "chunk": chunk["content"][:500] + ("..." if len(chunk["content"]) > 500 else ""),
            "source": chunk.get("source_document", ""),
            "page_ref": chunk.get("page_ref", ""),
            "section": chunk.get("section", ""),
            "score": round(chunk["score"], 4),
        }
        for chunk in search_results
    ]
    result["chunks_found"] = len(search_results)

    logging.info(
        "✅ Resposta RAG gerada (confidence=%s, found_in_context=%s)",
        result.get("confidence"),
        result.get("found_in_context"),
    )

    return func.HttpResponse(
        json.dumps(result, ensure_ascii=False, indent=2),
        mimetype="application/json",
        status_code=200,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Endpoint 4: GET /api/chunks — Listar chunks indexados (debug)
# ─────────────────────────────────────────────────────────────────────────────

@app.route(route="chunks", methods=["GET"], auth_level=func.AuthLevel.FUNCTION)
def http_list_chunks(req: func.HttpRequest) -> func.HttpResponse:
    """
    GET /api/chunks?top=50

    Lista os chunks indexados no AI Search para verificação e debug.
    Parâmetros opcionais: top (default: 100)
    """
    top = int(req.params.get("top", 100))

    try:
        chunks = list_all_chunks(top=top)
        return func.HttpResponse(
            json.dumps(
                {"total": len(chunks), "chunks": chunks},
                ensure_ascii=False,
                indent=2,
            ),
            mimetype="application/json",
            status_code=200,
        )
    except Exception as e:
        logging.exception("❌ Erro ao listar chunks: %s", e)
        return func.HttpResponse(
            json.dumps({"error": str(e)}),
            mimetype="application/json",
            status_code=500,
        )


# ─────────────────────────────────────────────────────────────────────────────
# Endpoint 5: GET /api/health — Health check
# ─────────────────────────────────────────────────────────────────────────────

@app.route(route="health", methods=["GET"], auth_level=func.AuthLevel.ANONYMOUS)
def http_health(req: func.HttpRequest) -> func.HttpResponse:
    """
    GET /api/health

    Verifica se a aplicação está no ar. Retorna 200 com status das configurações.
    Não exige function key (AuthLevel.ANONYMOUS).
    """
    checks = {
        "azure_openai": bool(os.environ.get("AZURE_OPENAI_ENDPOINT")),
        "azure_search": bool(os.environ.get("AZURE_SEARCH_ENDPOINT")),
        "storage": bool(os.environ.get("AzureWebJobsStorage")),
        "index_name": os.environ.get("AZURE_SEARCH_INDEX_NAME", "lgpd-index"),
        "rag_top_n": TOP_N,
    }

    all_ok = all(v for k, v in checks.items() if isinstance(v, bool))

    return func.HttpResponse(
        json.dumps({
            "status": "healthy" if all_ok else "degraded",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "checks": checks,
        }, ensure_ascii=False, indent=2),
        mimetype="application/json",
        status_code=200 if all_ok else 503,
    )
