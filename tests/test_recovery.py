import asyncio
import pytest
from app.db import Session, Ticket, uid
from app.graph import runtime
from app import graph as module

def test_failed_node_resumes_without_replaying_successful_lookup(client, monkeypatch):
    calls=[]
    actual=module.model_invoke
    async def counted(name,args):
        calls.append(name)
        return await actual(name,args)
    async def failing(_): raise ConnectionError('injected model crash')
    monkeypatch.setattr(module,'model_invoke',counted)
    good=module.recommend
    monkeypatch.setattr(module,'recommend',failing)
    tid=uid()
    with Session.begin() as s:
        s.add(Ticket(id=tid,owner='demo-customer',model='DemoBook-14',serial='DEMO-001',symptom='无法开机'))
    cfg={'configurable':{'thread_id':tid}}
    async def run():
        async with runtime() as graph:
            with pytest.raises(ConnectionError):
                await graph.ainvoke({'ticket_id':tid,'owner':'demo-customer','model':'DemoBook-14',
                    'serial':'DEMO-001','symptom':'无法开机','observations':[],'revision':1},cfg)
            snapshot=await graph.aget_state(cfg)
            assert snapshot.next==('decide',)
        monkeypatch.setattr(module,'recommend',good)
        async with runtime() as graph:
            result=await graph.ainvoke(None,cfg)
            assert result['status']=='awaiting_customer'
    asyncio.run(run())
    assert calls==['warranty']
