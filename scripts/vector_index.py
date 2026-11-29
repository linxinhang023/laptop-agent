"""Compatibility entry point: vectors now live in Chroma, not pgvector."""
from scripts.ingest import ingest
if __name__ == '__main__':
    ingest()
