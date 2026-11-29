import os
import tempfile
from pathlib import Path

TMP=Path(tempfile.mkdtemp(prefix='laptop-agent-tests-'))
os.environ['DATABASE_URL']='sqlite:///'+str(TMP/'business.db')
os.environ['CHECKPOINT_URL']=str(TMP/'checkpoints.db')
os.environ['REDIS_URL']=''
os.environ['MODEL_MODE']='mock'
os.environ['RAG_MODE']='lexical'
os.environ['TOOL_TRANSPORT']='local'

import pytest
from fastapi.testclient import TestClient
from app.api import app
from app.db import Base, engine

@pytest.fixture
def client():
    Base.metadata.drop_all(engine)
    with TestClient(app) as client:
        yield client
