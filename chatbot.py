"""
chatbot.py
RAG chat pipeline with two modes:
  1. Groq-backed persona generation when GROQ_API_KEY is configured.
  2. Local fallback mode that answers from retrieved context without failing.
"""

import logging
import re

try:
    from groq import Groq
except ImportError:
    Groq = None

from config import CHAT_MODEL, GROQ_API_KEY, PERSONAS
from embedder import collection_doc_count, retrieve_context

logger = logging.getLogger(__name__)

_groq_client = None

def _get_groq_client():
    global _groq_client
    if _groq_client is not None:
        return _groq_client
    if not GROQ_API_KEY or Groq is None:
        return None
    _groq_client = Groq(api_key=GROQ_API_KEY)
    return _groq_client


def _build_context_block(chunks):
    if not chunks:
        return "(No specific knowledge retrieved - answer from general persona knowledge.)"

    lines = ["RELEVANT KNOWLEDGE FROM YOUR DATA:"]
    for index, chunk in enumerate(chunks, 1):
        lines.append(
            f"\n[{index}] (relevance: {chunk.get('score', 0):.2f}) "
            f"source: {chunk.get('source', '')}"
        )
        lines.append(chunk["text"])
    return "\n".join(lines)


def _build_system_message(persona_id, context_chunks):
    persona = PERSONAS[persona_id]
    return (
        f"{persona['system_prompt']}\n\n"
        "----------------------------------------\n"
        f"{_build_context_block(context_chunks)}\n"
        "----------------------------------------\n"
        "Instructions:\n"
        "- Always respond in character as the persona above.\n"
        "- Ground your answer in the retrieved knowledge when relevant.\n"
        "- If retrieved knowledge does not cover the topic, use general persona knowledge but stay in character.\n"
        "- Never break character or say you are an AI unless directly asked.\n"
        "- Keep responses focused and practical - this is a fitness Q&A."
    )


def _split_sentences(text: str) -> list[str]:
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned:
        return []
    return [sentence.strip() for sentence in re.split(r"(?<=[.!?])\s+", cleaned) if sentence.strip()]


def _build_excerpt(text: str, keywords: set[str], max_chars: int = 180) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned:
        return ""

    lowered = cleaned.lower()
    start = 0
    matches = [lowered.find(keyword) for keyword in keywords if lowered.find(keyword) >= 0]
    if matches:
        start = max(0, min(matches) - 60)

    end = min(len(cleaned), start + max_chars)
    excerpt = cleaned[start:end].strip(" ,.;:")
    if start > 0:
        excerpt = "..." + excerpt
    if end < len(cleaned):
        excerpt = excerpt + "..."
    return excerpt


def _local_fallback_reply(persona_id: str, user_message: str, context_chunks: list[dict]) -> str:
    persona = PERSONAS[persona_id]
    keywords = {
        token for token in re.findall(r"[a-z0-9']+", user_message.lower())
        if len(token) > 2
    }

    prefix = persona.get("fallback_prefix", "Here is the direct answer.")
    if not context_chunks:
        fallback = persona.get(
            "fallback_response",
            "Keep the basics tight, stay realistic, and adjust based on actual behavior.",
        )
        return f"{prefix} {fallback}"

    excerpts = []
    seen = set()
    for chunk in context_chunks[:3]:
        excerpt = _build_excerpt(chunk["text"], keywords)
        normalized = excerpt.lower()
        if not excerpt or normalized in seen:
            continue
        seen.add(normalized)
        excerpts.append(excerpt)
        if len(excerpts) == 2:
            break

    if excerpts:
        body = " From the retrieved material: " + " ".join(excerpts)
    else:
        body = " " + persona.get(
            "fallback_response",
            "Keep the basics tight, stay realistic, and adjust based on actual behavior.",
        )

    return f"{prefix}{body}"


def _build_safe_history(history):
    return [
        message for message in history[-10:]
        if isinstance(message, dict)
        and message.get("role") in ("user", "assistant")
        and message.get("content")
    ]


def chat(persona_id, user_message, history=None):
    """Return a persona reply using Groq when available, else local fallback mode."""
    if persona_id not in PERSONAS:
        raise ValueError(f"Unknown persona: {persona_id}")

    history = history or []
    has_knowledge = collection_doc_count(persona_id) > 0
    context_chunks = retrieve_context(persona_id, user_message)

    messages = [{"role": "system", "content": _build_system_message(persona_id, context_chunks)}]
    messages.extend(_build_safe_history(history))
    messages.append({"role": "user", "content": user_message})

    client = _get_groq_client()
    mode = "local_fallback"

    if client is not None:
        logger.info(
            f"Calling Groq ({CHAT_MODEL}) for '{persona_id}' with {len(context_chunks)} context chunks"
        )
        try:
            response = client.chat.completions.create(
                model=CHAT_MODEL,
                messages=messages,
                temperature=0.7,
                max_tokens=800,
            )
            reply = response.choices[0].message.content.strip()
            mode = "groq"
        except Exception as exc:
            logger.warning(f"Groq call failed for '{persona_id}', using local fallback: {exc}")
            reply = _local_fallback_reply(persona_id, user_message, context_chunks)
    else:
        reply = _local_fallback_reply(persona_id, user_message, context_chunks)

    return {
        "reply": reply,
        "persona_id": persona_id,
        "persona_name": PERSONAS[persona_id]["name"],
        "sources": list({chunk["source"] for chunk in context_chunks}),
        "context_chunks": len(context_chunks),
        "has_knowledge": has_knowledge,
        "backend_mode": mode,
    }
