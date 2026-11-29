"""Chroma vector retrieval plus PostgreSQL documents and reviewed memories."""
import time
import os
import json
import urllib.request
from sqlalchemy import text
from .db import Session, Document, Memory, engine
from .skills import CATEGORIES

MODELS = ['DemoBook-14', 'DemoBook-16']

def seed():
    with Session.begin() as s:
        for model in MODELS:
            for category, (_, _, steps) in CATEGORIES.items():
                key = f'{model}:{category}:v1'
                if not s.get(Document, key):
                    s.add(Document(id=key, model=model, category=category,
                        content='；'.join(steps), version='1', source=f'demo://manual/{model}/{category}'))

def retrieve(model, category, query, owner):
    with Session() as s:
        docs = s.query(Document).filter_by(model=model, category=category).all()
        tokens = set(query.lower().split())
        docs.sort(key=lambda d: sum(t in d.content.lower() for t in tokens), reverse=True)
        memories = s.query(Memory).filter_by(owner=owner, model=model, category=category,
            active=1, confirmed=1).filter(Memory.expires_at > time.time()).limit(3).all()
        documents = [{'id': d.id, 'content': d.content[:1500], 'version': d.version,
                    'source': d.source} for d in docs[:3]]
        if os.getenv('RAG_MODE') == 'vector':
            from .ollama import embed
            from .vectorstore import search
            vector=embed(query)[0]
            documents=search(model,category,vector)
        return {'documents': documents,
                'memories': [{'id': m.id, 'content': m.content[:500], 'version': m.version}
                             for m in memories]}
