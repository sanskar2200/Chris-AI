"""
ingest.py
Run this once before starting the server.
Scrapes all data sources and stores them in the local JSON retrieval store.

Usage:
    python ingest.py
    python ingest.py --persona jeff_cavaliere
    python ingest.py --reset
"""

import argparse
import logging
import sys

from config import PERSONAS
from embedder import clear_persona_collection, collection_doc_count, ingest_documents
from scraper import scrape_persona

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger(__name__)


def ingest_one(persona_id, reset=False):
    persona = PERSONAS[persona_id]
    name = persona["name"]
    current_count = collection_doc_count(persona_id)

    if current_count > 0 and not reset:
        logger.info(f"'{name}' already has {current_count} chunks. Skipping. Use --reset to re-ingest.")
        return

    if reset and current_count > 0:
        logger.info(f"Resetting '{name}'...")
        clear_persona_collection(persona_id)

    logger.info("")
    logger.info(f"{'=' * 50}")
    logger.info(f"  Ingesting: {name}")
    logger.info(f"{'=' * 50}")

    docs = scrape_persona(persona_id)
    if not docs:
        logger.error(f"No documents scraped for '{name}'. Check your sources in config.py.")
        return

    logger.info(f"Scraped {len(docs)} documents. Now chunking and storing...")
    count = ingest_documents(persona_id, docs)
    logger.info(f"Done! Stored {count} chunks for '{name}'.")


def main():
    parser = argparse.ArgumentParser(description="Ingest persona data into the local store.")
    parser.add_argument("--persona", type=str, help="Ingest a single persona by ID", default=None)
    parser.add_argument("--reset", action="store_true", help="Wipe existing data and re-ingest")
    args = parser.parse_args()

    if args.persona:
        if args.persona not in PERSONAS:
            logger.error(f"Unknown persona '{args.persona}'. Available: {list(PERSONAS.keys())}")
            sys.exit(1)
        ingest_one(args.persona, reset=args.reset)
    else:
        for persona_id in PERSONAS:
            ingest_one(persona_id, reset=args.reset)

    logger.info("")
    logger.info("All done! You can now start the server:")
    logger.info("    python -m uvicorn main:app --host 127.0.0.1 --port 8000")
    logger.info("    or on Windows: start.cmd")
    logger.info("")
    logger.info("-- Summary --")
    for pid, persona in PERSONAS.items():
        count = collection_doc_count(pid)
        status = "Ready" if count > 0 else "Empty"
        logger.info(f"  [{status}]  {persona['name']}: {count} chunks")


if __name__ == "__main__":
    main()
