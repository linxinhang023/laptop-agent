import asyncio
from sqlalchemy import text
from app.db import engine,init_db
from app.graph import runtime
from app.rag import retrieve

async def main():
    init_db()
    with engine.connect() as c:
        print('PostgreSQL:',c.execute(text('select current_database()')).scalar())
    async with runtime(): print('PostgreSQL checkpoints: OK')
    result=await asyncio.to_thread(retrieve,'DemoBook-14','battery','电池充不进电','demo-customer')
    print('Chroma results:',len(result['documents']))
    assert result['documents']

if __name__=='__main__':
    import sys
    if sys.platform=='win32': asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
