import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def load_env(path):
    if path.exists():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            key, sep, value = line.strip().partition('=')
            if sep and key and not key.startswith('#'):
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

load_env(ROOT / '.env')
load_env(Path(os.getenv('OLLAMA_ENV_FILE', r'C:\Users\35049\Desktop\ollama\.env')))
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql+psycopg://localhost:5432/laptop_agent')
CHECKPOINT_URL = os.getenv('CHECKPOINT_URL', DATABASE_URL.replace('postgresql+psycopg:', 'postgresql:'))
os.environ.setdefault('MODEL_MODE', 'ollama')
os.environ.setdefault('RAG_MODE', 'vector')
os.environ.setdefault('OLLAMA_MODEL', 'qwen3.5:0.8b')
os.environ.setdefault('EMBEDDING_MODEL', 'bge-m3')
os.environ.setdefault('OLLAMA_BASE_URL', 'http://localhost:11434')
REDIS_URL = os.getenv('REDIS_URL', '')
API_TOKEN = os.getenv('API_TOKEN', 'dev-user-token')
ADMIN_TOKEN = os.getenv('ADMIN_TOKEN', 'dev-admin-token')
TIMEOUT = float(os.getenv('CALL_TIMEOUT', '45'))
RATE_LIMIT = int(os.getenv('RATE_LIMIT', '60'))
LEASE_SECONDS = 180
"""- **database**：数据库
- **checkpoint**：检查点（AI Agent / LangGraph 术语，保存对话、任务状态，中断后恢复）
- **model**：模型
- **mode**：模式
- **embed / embedding**：嵌入、向量化
- **base url**：基础地址（接口根路径）
- **token**：令牌、密钥（鉴权用）
- **timeout**：超时
- **rate limit**：限流、频率限制
- **lease**：租约（分布式锁术语：拿到锁之后的有效时长）
- **RAG**：Retrieval-Augmented Generation，检索增强生成"""