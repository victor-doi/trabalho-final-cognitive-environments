"""
Helpers para Azure Blob Storage.

Fornece métodos para ler/gravar blobs e extrair texto de PDFs e arquivos de texto.
PDFs escaneados (sem texto embutido): converte páginas em imagens e usa GPT-4o Vision.
"""

import base64
import io
import json
import logging
from azure.storage.blob import BlobServiceClient
from .config import StorageConfig

logger = logging.getLogger(__name__)

_service_client: BlobServiceClient | None = None


def _get_service_client() -> BlobServiceClient:
    """Retorna BlobServiceClient singleton."""
    global _service_client
    if _service_client is None:
        config = StorageConfig.from_env()
        _service_client = BlobServiceClient.from_connection_string(config.connection_string)
        logger.info("Blob Storage client inicializado.")
    return _service_client


def read_blob(container_name: str, blob_path: str) -> bytes:
    """
    Lê o conteúdo de um blob como bytes.

    Args:
        container_name: Nome do container (ex: "documents")
        blob_path: Caminho do blob dentro do container

    Returns:
        Conteúdo do blob em bytes
    """
    service = _get_service_client()
    blob_client = service.get_blob_client(container=container_name, blob=blob_path)
    data = blob_client.download_blob().readall()
    logger.info("Blob lido: %s/%s (%d bytes)", container_name, blob_path, len(data))
    return data


def write_blob(container_name: str, blob_path: str, data: bytes | str) -> str:
    """
    Grava dados em um blob. Cria o container se não existir.

    Returns:
        URL do blob gravado
    """
    service = _get_service_client()

    container_client = service.get_container_client(container_name)
    try:
        container_client.create_container()
        logger.info("Container '%s' criado.", container_name)
    except Exception:
        pass  # Container já existe

    blob_client = service.get_blob_client(container=container_name, blob=blob_path)

    if isinstance(data, str):
        data = data.encode("utf-8")

    blob_client.upload_blob(data, overwrite=True)
    logger.info("Blob gravado: %s/%s (%d bytes)", container_name, blob_path, len(data))
    return blob_client.url


def write_json_blob(container_name: str, blob_path: str, obj: dict | list) -> str:
    """Grava objeto como JSON em um blob."""
    data = json.dumps(obj, ensure_ascii=False, indent=2)
    return write_blob(container_name, blob_path, data)


def extract_text_from_blob(container_name: str, blob_path: str) -> str:
    """
    Lê um blob e extrai texto dependendo da extensão:
    - .txt / .md  → decodifica como UTF-8
    - .pdf        → extrai via PyMuPDF (com fallback OCR via GPT-4o Vision)

    Returns:
        Texto extraído do arquivo
    """
    data = read_blob(container_name, blob_path)
    extension = blob_path.rsplit(".", 1)[-1].lower() if "." in blob_path else ""

    if extension in ("txt", "md", "text"):
        text = data.decode("utf-8", errors="replace")
        logger.info("Texto extraído de TXT: %d caracteres.", len(text))
        return text

    if extension == "pdf":
        return _read_pdf_as_text(data)

    # Fallback: tenta como texto
    try:
        text = data.decode("utf-8", errors="replace")
        logger.info("Blob lido como texto (fallback): %d caracteres.", len(text))
        return text
    except Exception as e:
        raise ValueError(f"Formato de arquivo não suportado: .{extension}") from e


def _read_pdf_as_text(pdf_bytes: bytes, min_chars_per_page: int = 50) -> str:
    """
    Extrai texto de um PDF.

    Estratégia:
    1. Tenta extração direta com PyMuPDF (sem custo de LLM).
    2. Se o texto for muito curto (PDF escaneado), usa GPT-4o Vision para OCR.
    """
    import fitz  # pymupdf

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    total_pages = len(doc)

    pages_text: list[str] = []
    for i, page in enumerate(doc):
        text = page.get_text().strip()
        if text:
            pages_text.append(f"--- Página {i + 1} ---\n{text}")

    total_chars = sum(len(t) for t in pages_text)
    avg_chars = total_chars / total_pages if total_pages else 0

    if avg_chars >= min_chars_per_page:
        full_text = "\n\n".join(pages_text)
        logger.info("PDF (texto embutido): %d págs, %d chars.", total_pages, len(full_text))
        return full_text

    # OCR via GPT-4o Vision para PDFs escaneados
    logger.info("PDF escaneado detectado (média %.0f chars/pág). Iniciando OCR via GPT-4o Vision.", avg_chars)

    from .openai_client import get_chat_completion

    ocr_pages: list[str] = []
    for i, page in enumerate(doc):
        mat = fitz.Matrix(150 / 72, 150 / 72)
        pix = page.get_pixmap(matrix=mat, colorspace=fitz.csRGB)
        png_bytes = pix.tobytes("png")
        b64_img = base64.b64encode(png_bytes).decode("utf-8")

        logger.info("OCR página %d/%d...", i + 1, total_pages)

        response = get_chat_completion(
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                "Transcreva TODO o texto visível nesta página, "
                                "mantendo a estrutura (títulos, artigos, listas). "
                                "Retorne apenas o texto, sem comentários."
                            ),
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{b64_img}"},
                        },
                    ],
                }
            ],
            temperature=0.0,
            max_tokens=4096,
        )
        ocr_pages.append(f"--- Página {i + 1} ---\n{response.strip()}")

    full_text = "\n\n".join(ocr_pages)
    logger.info("PDF (OCR Vision): %d págs, %d chars.", total_pages, len(full_text))
    return full_text


def list_blobs(container_name: str, prefix: str = "") -> list[str]:
    """Lista blobs em um container com prefixo opcional."""
    service = _get_service_client()
    container_client = service.get_container_client(container_name)
    blobs = container_client.list_blobs(name_starts_with=prefix)
    return [blob.name for blob in blobs]
