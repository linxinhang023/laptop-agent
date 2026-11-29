"""Chunk UTF-8 documents, store originals in PostgreSQL and vectors in Chroma."""
import argparse
import hashlib
from pathlib import Path
from sqlalchemy import text
from app.db import engine, Session, Document, init_db
from app.rag import seed
from app.ollama import embed

def ingest(path=None,model='DemoBook-14',category='power'):
    if engine.dialect.name!='postgresql': raise ValueError('知识库必须使用 PostgreSQL')
    init_db();seed()
    from app.vectorstore import collection
    store=collection()
    if path:
        p=Path(path)
        if p.suffix.lower() not in ('.txt','.md'): raise ValueError('首版支持 UTF-8 txt/md')
        content=p.read_text(encoding='utf-8')
        version=hashlib.sha256(content.encode()).hexdigest()[:16]
        with Session.begin() as s:
            for i,start in enumerate(range(0,len(content),650)):
                chunk=content[start:start+800]
                key=hashlib.sha256(f'{p.resolve()}:{model}:{category}:{i}'.encode()).hexdigest()
                row=s.get(Document,key)
                if not row: row=Document(id=key);s.add(row)
                row.model=model;row.category=category;row.content=chunk;row.version=version;row.source=p.name+f'#chunk-{i}'
    with Session() as s:
        rows=[(r.id,r.content,{'model':r.model,'category':r.category,'source':r.source,'version':r.version}) for r in s.query(Document).all()]
    for offset in range(0,len(rows),8):
        batch=rows[offset:offset+8]
        vectors=embed([content for _,content,_ in batch])
        if len(vectors)!=len(batch): raise ValueError('embedding 数量不匹配')
        if any(len(v)!=1024 for v in vectors): raise ValueError('bge-m3 预期 1024 维')
        store.upsert(ids=[r[0] for r in batch],documents=[r[1] for r in batch],metadatas=[r[2] for r in batch],embeddings=vectors)
    print(f'Indexed {len(rows)} chunks')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--file');p.add_argument('--model',default='DemoBook-14');p.add_argument('--category',default='power')
    a=p.parse_args();ingest(a.file,a.model,a.category)
