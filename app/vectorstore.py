"""Chroma vectors are separate from PostgreSQL business persistence."""
import os
from functools import lru_cache
from .config import ROOT

@lru_cache(maxsize=1)
def collection():
    import chromadb
    from chromadb.config import Settings
    settings=Settings(anonymized_telemetry=False)
    if os.getenv('CHROMA_HOST'):
        client=chromadb.HttpClient(host=os.environ['CHROMA_HOST'],port=int(os.getenv('CHROMA_PORT','8001')),settings=settings)
    else:
        client=chromadb.PersistentClient(path=os.getenv('CHROMA_PATH',str(ROOT/'data'/'chroma')),settings=settings)
    return client.get_or_create_collection('laptop_manuals_bge_m3',metadata={'hnsw:space':'cosine'},embedding_function=None)

def search(model,category,vector):
    result=collection().query(query_embeddings=[vector],n_results=3,
        where={'$and':[{'model':model},{'category':category}]},include=['documents','metadatas','distances'])
    return [{'id':key,'content':content,'source':meta['source'],'version':meta['version'],'distance':distance}
        for key,content,meta,distance in zip(result['ids'][0],result['documents'][0],result['metadatas'][0],result['distances'][0])]
