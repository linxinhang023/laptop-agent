import asyncio
import time
import pytest
from app.graph import runtime
from app.worker import run_once, claim
from app.db import Session, Repair, Job, Memory, Ticket
from app.rag import retrieve
from app.tools import create_repair, invoke
from app.resilience import Controls, CircuitOpen, RateLimited

USER={'Authorization':'Bearer dev-user-token'}
ADMIN={'Authorization':'Bearer dev-admin-token'}

def tick():
    async def run():
        async with runtime() as graph:
            assert await run_once(graph)
    asyncio.run(run())

def new(client,symptom='无法开机',**kwargs):
    r=client.post('/tickets',headers=USER,json={'symptom':symptom,**kwargs})
    assert r.status_code==201,r.text
    return r.json()['id']

def get(client,tid): return client.get('/tickets/'+tid,headers=USER).json()

def to_approval(client,tid):
    tick()
    for _ in range(3):
        t=get(client,tid)
        assert t['status']=='awaiting_customer',t
        r=client.post(f'/tickets/{tid}/observations',headers=USER,
            json={'version':t['version'],'text':'按步骤尝试，问题依旧','result':'failed'})
        assert r.status_code==200,r.text
        tick()
    assert get(client,tid)['status']=='awaiting_approval'

@pytest.mark.parametrize('symptom,category',[
 ('无法开机','power'),('开机黑屏','display'),('蓝屏重启','crash'),('充不进电','battery'),
 ('风扇噪声过热','thermal'),('wifi连不上','network'),('键盘失灵','input'),('硬盘无法识别','storage')])
def test_eight_branches(client,symptom,category):
    tid=new(client,symptom)
    tick()
    t=get(client,tid)
    assert t['category']==category
    assert t['status']=='awaiting_customer'
    assert t['plan']['evidence']

def test_safety(client):
    tid=new(client,'电池鼓包还充不进电')
    tick()
    assert get(client,tid)['status']=='human_required'

def test_approval_idempotency_and_shipping(client):
    tid=new(client)
    to_approval(client,tid)
    t=get(client,tid)
    body={'version':t['version'],'decision':'approved','reason':'符合寄修条件'}
    assert client.post(f'/tickets/{tid}/approval',headers=USER,json=body).status_code==403
    assert client.post(f'/tickets/{tid}/approval',headers=ADMIN,json=body).status_code==409
    assert client.post(f'/tickets/{tid}/consent',headers=USER,json={'version':t['version'],'accepted':True}).status_code==200
    assert client.post(f'/tickets/{tid}/approval',headers=ADMIN,json=body).status_code==200
    tick()
    assert get(client,tid)['status']=='repair_created'
    first=create_repair(tid,'repair:'+tid)
    assert create_repair(tid,'repair:'+tid)==first
    with Session() as s: assert s.query(Repair).count()==1
    for status in ['received','diagnosing','awaiting_quote']:
        assert client.post(f'/tickets/{tid}/repair-status',headers=ADMIN,json={'status':status,'cost':300}).status_code==200
    assert client.post(f'/tickets/{tid}/repair-status',headers=ADMIN,json={'status':'repairing'}).status_code==409
    assert client.post(f'/tickets/{tid}/quote-consent',headers=USER).status_code==200
    for status in ['repairing','returning','delivered']:
        assert client.post(f'/tickets/{tid}/repair-status',headers=ADMIN,json={'status':status}).status_code==200
    assert client.post(f'/tickets/{tid}/close',headers=USER).status_code==200

def test_restart_memory_and_cas(client):
    tid=new(client,'电池充不进电')
    tick() # Opens/closes a new saver for every turn, exercising disk persistence.
    t=get(client,tid)
    data={'version':t['version'],'text':'关闭充电保护后已恢复','result':'resolved'}
    assert client.post(f'/tickets/{tid}/observations',headers=USER,json=data).status_code==200
    assert client.post(f'/tickets/{tid}/observations',headers=USER,json=data).status_code==409
    tick()
    candidate=client.post(f'/tickets/{tid}/close',headers=USER).json()['memory_candidate']
    assert retrieve('DemoBook-14','battery','充电','demo-customer')['memories']==[]
    assert client.put('/memories/'+candidate,headers=ADMIN,json={'content':'已确认该设备启用了充电阈值。','confirmed':True}).status_code==200
    assert len(retrieve('DemoBook-14','battery','充电','demo-customer')['memories'])==1
    assert retrieve('DemoBook-14','battery','充电','another-customer')['memories']==[]
    with Session.begin() as s: s.get(Memory,candidate).expires_at=time.time()-1
    assert retrieve('DemoBook-14','battery','充电','demo-customer')['memories']==[]

def test_unapproved_tool_rejected(client):
    tid=new(client)
    with pytest.raises(ValueError,match='未批准'): create_repair(tid,'repair:'+tid)

def test_claim_exclusion_and_expired_lease(client):
    tid=new(client)
    job=claim('one')
    assert job and claim('two') is None
    with Session.begin() as s: s.get(Job,job).lease_until=time.time()-1
    assert claim('two')==job

def test_retry_circuit_rate_limit():
    c=Controls()
    calls=[]
    async def operation():
        calls.append(1)
        if len(calls)<2: raise TimeoutError()
        return 'ok'
    assert asyncio.run(c.call('test',operation))=='ok'
    assert len(calls)==2
    for _ in range(3): c.failed('bad')
    with pytest.raises(CircuitOpen): c.check('bad')
    c.limit('one',1)
    with pytest.raises(RateLimited): c.limit('one',1)

def test_stdio_mcp(client,monkeypatch):
    monkeypatch.setenv('TOOL_TRANSPORT','mcp')
    result=asyncio.run(invoke('warranty',{'serial':'DEMO-001'}))
    assert result['verified'] is True
