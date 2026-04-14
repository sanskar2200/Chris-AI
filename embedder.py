"""
embedder.py
Stores persona chunks in local JSON files and retrieves them with a lightweight
lexical similarity score. This keeps the RAG workflow without native vector
database dependencies.
"""

import json
import logging
import math
import re
from collections import Counter
from pathlib import Path

from config import CHUNK_OVERLAP, CHUNK_SIZE, DATA_DIR, PERSONAS, TOP_K_RESULTS

logger = logging.getLogger(__name__)

TOKEN_RE = re.compile(r"[a-z0-9']+")
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "but", "by", "do",
    "for", "from", "how", "i", "if", "in", "into", "is", "it", "my", "of",
    "on", "or", "that", "the", "their", "them", "there", "they", "this",
    "to", "was", "we", "what", "when", "where", "which", "who", "why",
    "with", "you", "your",
}


def _data_dir() -> Path:
    path = Path(DATA_DIR)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _collection_path(persona_id: str) -> Path:
    return _data_dir() / f"persona_{persona_id}.json"


def _load_chunks(persona_id: str) -> list[dict]:
    path = _collection_path(persona_id)
    if not path.exists():
        return []

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning(f"Failed to read store for '{persona_id}': {exc}")
        return []

    chunks = payload.get("chunks", [])
    if not isinstance(chunks, list):
        return []
    return [chunk for chunk in chunks if isinstance(chunk, dict) and chunk.get("text")]


def _save_chunks(persona_id: str, chunks: list[dict]) -> None:
    payload = {"persona_id": persona_id, "chunks": chunks}
    _collection_path(persona_id).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _builtin_chunks(persona_id: str) -> list[dict]:
    persona = PERSONAS.get(persona_id)
    if not persona:
        return []

    knowledge_sections = [
        {
            "source": "builtin:coach_profile",
            "source_type": "coach_profile",
            "text": (
                f"{persona['name']} is a {persona.get('specialty', 'fitness')} coach in CRISai. "
                f"Tagline: {persona.get('tagline', '')}. Description: {persona.get('description', '')} "
                f"Philosophy: {persona.get('philosophy', '')}"
            ),
        },
        {
            "source": "builtin:coach_style",
            "source_type": "coach_style",
            "text": (
                f"Coach style for {persona['name']}: {persona.get('system_prompt', '')} "
                f"Default fallback advice: {persona.get('fallback_response', '')}"
            ),
        },
        {
            "source": "builtin:coach_examples",
            "source_type": "coach_examples",
            "text": (
                f"Example reply from {persona['name']}: {persona.get('sample_response', '')}. "
                f"Typical user prompts: {' | '.join(persona.get('sample_prompts', []))}"
            ),
        },
        {
            "source": "builtin:coach_offer",
            "source_type": "coach_offer",
            "text": (
                f"{persona['name']} is in the {persona.get('tier', 'core')} trainer tier. "
                f"Category: {persona.get('category', '')}. "
                f"Price: {persona.get('price_inr', '')} INR per month. "
                f"Active users: {persona.get('active_users', '')}. Rating: {persona.get('rating', '')}."
            ),
        },
    ]

    return [
        {
            "text": section["text"],
            "metadata": {
                "source": section["source"],
                "source_type": section["source_type"],
                "persona_id": persona_id,
            },
        }
        for section in knowledge_sections
        if section["text"].strip()
    ]


def _tokenize(text: str) -> list[str]:
    return [
        token for token in TOKEN_RE.findall(text.lower())
        if len(token) > 1 and token not in STOPWORDS
    ]


def _cosine_similarity(query_terms: Counter, doc_terms: Counter) -> float:
    if not query_terms or not doc_terms:
        return 0.0

    dot = sum(query_terms[token] * doc_terms.get(token, 0) for token in query_terms)
    if dot == 0:
        return 0.0

    query_norm = math.sqrt(sum(count * count for count in query_terms.values()))
    doc_norm = math.sqrt(sum(count * count for count in doc_terms.values()))
    return dot / (query_norm * doc_norm)


def _term_coverage(query_terms: Counter, doc_terms: Counter) -> float:
    if not query_terms:
        return 0.0
    matched = sum(1 for token in query_terms if doc_terms.get(token))
    return matched / len(query_terms)


def chunk_text(text, chunk_size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
    words = text.split()
    if not words:
        return []

    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than 0")

    overlap = max(0, min(overlap, chunk_size - 1))
    step = max(1, chunk_size - overlap)

    chunks = []
    start = 0
    while start < len(words):
        chunk = " ".join(words[start:start + chunk_size]).strip()
        if chunk:
            chunks.append(chunk)
        start += step
    return chunks


def collection_doc_count(persona_id):
    stored = _load_chunks(persona_id)
    if stored:
        return len(stored)
    return len(_builtin_chunks(persona_id))


def clear_persona_collection(persona_id):
    path = _collection_path(persona_id)
    if path.exists():
        path.unlink()
        logger.info(f"Cleared local store for '{persona_id}'")


def ingest_documents(persona_id, documents):
    """Chunk and store all documents for a persona in a local JSON file."""
    all_chunks = []

    for doc in documents:
        text = str(doc.get("text", "")).strip()
        if not text:
            continue

        metadata = dict(doc.get("metadata", {}))
        chunks = chunk_text(text)
        for index, chunk in enumerate(chunks):
            all_chunks.append({
                "text": chunk,
                "metadata": {
                    **metadata,
                    "chunk_index": index,
                    "chunk_total": len(chunks),
                },
            })

    if not all_chunks:
        logger.warning(f"No chunks to ingest for '{persona_id}'")
        return 0

    _save_chunks(persona_id, all_chunks)
    logger.info(f"'{persona_id}' now has {len(all_chunks)} chunks in local store.")
    return len(all_chunks)


def retrieve_context(persona_id, query, top_k=TOP_K_RESULTS):
    """Rank stored chunks with lexical similarity and return the top results."""
    chunks = _load_chunks(persona_id)
    if not chunks:
        chunks = _builtin_chunks(persona_id)
    if not chunks:
        logger.warning(f"Collection for '{persona_id}' is empty - no retrieval context.")
        return []

    query_terms = Counter(_tokenize(query))
    if not query_terms:
        return []

    ranked_chunks = []
    lowered_query = query.lower()
    for chunk in chunks:
        metadata = chunk.get("metadata", {})
        text = chunk["text"]
        doc_terms = Counter(_tokenize(text))
        score = _cosine_similarity(query_terms, doc_terms)
        score += 0.35 * _term_coverage(query_terms, doc_terms)
        if lowered_query in text.lower():
            score += 0.15
        if score <= 0:
            continue

        ranked_chunks.append({
            "text": text,
            "source": metadata.get("source", "unknown"),
            "source_type": metadata.get("source_type", "unknown"),
            "score": round(min(score, 1.0), 3),
        })

    ranked_chunks.sort(key=lambda item: item["score"], reverse=True)
    return ranked_chunks[:top_k]
