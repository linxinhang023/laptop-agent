import asyncio
import hmac
import json
import time
from contextlib import asynccontextmanager
from typing import Literal
from fastapi import FastAPI, Header, HTTPException, Depends
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import update
from . import config
from .db import Session, Ticket, Job, Approval, Repair, Event, Snapshot, Memory, init_db, uid
from .rag import seed
from .resilience import controls, RateLimited

@asynccontextmanager
async def lifespan(app):
    init_db()
    seed()
    yield

app = FastAPI(title='笔记本售后工单 Agent', lifespan=lifespan)

def identity(authorization: str = Header(default=''), x_customer_id: str = Header(default='demo-customer')):
    token = authorization.removeprefix('Bearer ')
    if hmac.compare_digest(token, config.ADMIN_TOKEN): return {'owner':'admin','admin':True}
    if not hmac.compare_digest(token, config.API_TOKEN): raise HTTPException(401,'无效令牌')
    # Demo uses a shared token; customer identity is bound to that credential, never a caller-supplied header.
    return {'owner':'demo-customer','admin':False}

def admin(user=Depends(identity)):
    if not user['admin']: raise HTTPException(403,'需要审核员权限')
    return user

def owned(s, ticket_id, user):
    ticket=s.get(Ticket,ticket_id)
    if not ticket or (not user['admin'] and ticket.owner!=user['owner']): raise HTTPException(404,'工单不存在')
    return ticket

def enqueue(s,ticket):
    s.add(Job(ticket_id=ticket.id,revision=ticket.version))

def mutate(s,ticket,**values):
    version=ticket.version
    changed=s.execute(update(Ticket).where(Ticket.id==ticket.id,Ticket.version==version)
                      .values(version=version+1,**values))
    if changed.rowcount!=1: raise HTTPException(409,'工单已更新，请重试')
    s.refresh(ticket)
    enqueue(s,ticket)

class NewTicket(BaseModel):
    model: str = Field(default='DemoBook-14',max_length=80)
    serial: str = Field(default='DEMO-001',max_length=80)
    symptom: str = Field(min_length=2,max_length=4000)

class Observation(BaseModel):
    version: int
    text: str = Field(max_length=2000)
    result: Literal['failed','resolved','unsafe','uncertain']

class Decision(BaseModel):
    version: int
    decision: Literal['approved','rejected','needs_information']
    reason: str = Field(min_length=1,max_length=2000)

class Consent(BaseModel):
    version: int
    accepted: bool

def check_version(ticket,version):
    if ticket.version!=version: raise HTTPException(409,'版本已变化')

@app.get('/health')
def health(): return {'ok':True,'mode':'demo','worker':'run separately'}

@app.post('/tickets',status_code=201)
def create(body:NewTicket,user=Depends(identity)):
    try: controls.limit('user:'+user['owner'])
    except RateLimited: raise HTTPException(429,'请求过多')
    with Session.begin() as s:
        ticket=Ticket(id=uid(),owner=user['owner'],**body.model_dump(),payload={'observations':[]})
        s.add(ticket)
        s.flush()
        enqueue(s,ticket)
        return {'id':ticket.id,'version':ticket.version,'status':ticket.status}

@app.get('/tickets/{ticket_id}')
def get_ticket(ticket_id:str,user=Depends(identity)):
    with Session() as s:
        t=owned(s,ticket_id,user)
        repair=s.query(Repair).filter_by(ticket_id=ticket_id).first()
        return {'id':t.id,'version':t.version,'status':t.status,'category':t.category,
                'model':t.model,'serial':t.serial,'symptom':t.symptom,**t.payload,
                'repair':{'id':repair.id,'status':repair.status,'cost':repair.cost} if repair else None}

@app.post('/tickets/{ticket_id}/observations')
def observe(ticket_id:str,body:Observation,user=Depends(identity)):
    with Session.begin() as s:
        t=owned(s,ticket_id,user)
        check_version(t,body.version)
        if t.status not in ('awaiting_customer','needs_information'): raise HTTPException(409,'当前不能提交排障结果')
        observations=t.payload.get('observations',[])+[body.model_dump(exclude={'version'})]
        # A clarification updates the symptom so the next triage can classify it.
        symptom=t.symptom+' '+body.text if t.status=='needs_information' else t.symptom
        mutate(s,t,payload={**t.payload,'observations':observations},symptom=symptom,status='queued')
        return {'version':t.version,'status':t.status}

@app.post('/tickets/{ticket_id}/consent')
def consent(ticket_id:str,body:Consent,user=Depends(identity)):
    with Session.begin() as s:
        t=owned(s,ticket_id,user)
        check_version(t,body.version)
        if t.status!='awaiting_approval': raise HTTPException(409,'尚未进入寄修审批')
        # CAS without changing the decision revision: consent is not a new repair proposal.
        result=s.execute(update(Ticket).where(Ticket.id==t.id,Ticket.version==body.version,
            Ticket.status=='awaiting_approval').values(payload={**t.payload,'shipping_consent':body.accepted}))
        if result.rowcount!=1: raise HTTPException(409,'状态已变化')
        return {'accepted':body.accepted}

@app.post('/tickets/{ticket_id}/approval')
def approve(ticket_id:str,body:Decision,user=Depends(admin)):
    with Session.begin() as s:
        t=owned(s,ticket_id,user)
        check_version(t,body.version)
        if t.status!='awaiting_approval': raise HTTPException(409,'当前不待审批')
        if body.decision=='approved' and not t.payload.get('shipping_consent'):
            raise HTTPException(409,'需用户先确认寄修及数据备份提示')
        target={'approved':'approved','rejected':'human_required','needs_information':'needs_information'}[body.decision]
        # Approval gets the new revision, matching the execution revision exactly.
        mutate(s,t,status=target)
        s.add(Approval(ticket_id=t.id,version=t.version,decision=body.decision,
                       reviewer=user['owner'],reason=body.reason))
        if body.decision!='approved':
            s.flush()
            s.query(Job).filter_by(ticket_id=t.id,revision=t.version).update({'status':'done'})
        return {'version':t.version,'status':t.status}

class RepairUpdate(BaseModel):
    status: Literal['received','diagnosing','awaiting_quote','repairing','returning','delivered']
    cost: int = Field(default=0,ge=0)

@app.post('/tickets/{ticket_id}/repair-status')
def repair_status(ticket_id:str,body:RepairUpdate,user=Depends(admin)):
    transitions={'awaiting_shipment':['received'],'received':['diagnosing'],
        'diagnosing':['awaiting_quote','repairing'],'awaiting_quote':['repairing'],
        'repairing':['returning'],'returning':['delivered']}
    with Session.begin() as s:
        t=owned(s,ticket_id,user)
        r=s.query(Repair).filter_by(ticket_id=t.id).with_for_update().first()
        if not r or body.status not in transitions.get(r.status,[]): raise HTTPException(409,'非法维修状态转换')
        if body.status=='awaiting_quote':
            r.cost=body.cost
            r.quote_accepted=0
        if body.status=='repairing' and r.cost>0 and not r.quote_accepted: raise HTTPException(409,'报价未确认')
        r.status=body.status
        return {'status':r.status}

@app.post('/tickets/{ticket_id}/quote-consent')
def quote_consent(ticket_id:str,user=Depends(identity)):
    with Session.begin() as s:
        owned(s,ticket_id,user)
        r=s.query(Repair).filter_by(ticket_id=ticket_id).with_for_update().first()
        if not r or r.status!='awaiting_quote': raise HTTPException(409,'当前无待确认报价')
        r.quote_accepted=1
        return {'accepted':True,'cost':r.cost}

@app.post('/tickets/{ticket_id}/close')
def close(ticket_id:str,user=Depends(identity)):
    with Session.begin() as s:
        t=owned(s,ticket_id,user)
        r=s.query(Repair).filter_by(ticket_id=t.id).first()
        if t.status!='resolved' and (not r or r.status!='delivered'): raise HTTPException(409,'尚未解决或签收')
        t.status='closed'
        # No transcript or PII is automatically turned into trusted long-term memory.
        if t.category in ('safety','unknown'): return {'status':'closed'}
        m=Memory(owner=t.owner,model=t.model,category=t.category,
            content='已完成工单，需审核后补充可复用解决方案。',source_ticket=t.id,
            expires_at=time.time()+90*86400,confirmed=0)
        s.add(m)
        s.flush()
        return {'status':'closed','memory_candidate':m.id}

class MemoryReview(BaseModel):
    content: str = Field(min_length=1,max_length=2000)
    confirmed: bool
    active: bool = True

@app.put('/memories/{memory_id}')
def review_memory(memory_id:str,body:MemoryReview,user=Depends(admin)):
    with Session.begin() as s:
        m=s.get(Memory,memory_id)
        if not m: raise HTTPException(404,'记忆不存在')
        m.content=body.content
        m.confirmed=int(body.confirmed)
        m.active=int(body.active)
        m.version+=1
        return {'id':m.id,'version':m.version}

@app.get('/tickets/{ticket_id}/snapshots')
def snapshots(ticket_id:str,user=Depends(admin)):
    with Session() as s:
        owned(s,ticket_id,user)
        return [{'revision':r.revision,'body':r.body} for r in s.query(Snapshot).filter_by(ticket_id=ticket_id).all()]

@app.get('/tickets/{ticket_id}/events')
async def events(ticket_id:str,after:int=0,user=Depends(identity)):
    with Session() as s: owned(s,ticket_id,user)
    async def stream():
        cursor=after
        # Bounded connection, client reconnects with the last event ID.
        for _ in range(60):
            with Session() as s:
                rows=s.query(Event).filter(Event.ticket_id==ticket_id,Event.id>cursor).order_by(Event.id).all()
                for row in rows:
                    cursor=row.id
                    yield f'id: {row.id}\ndata: {json.dumps({"kind":row.kind,**row.body},ensure_ascii=False)}\n\n'
            yield ': heartbeat\n\n'
            await asyncio.sleep(1)
    return StreamingResponse(stream(),media_type='text/event-stream')

@app.get('/',response_class=HTMLResponse)
def home():
    return (config.ROOT / 'static' / 'index.html').read_text(encoding='utf-8')

from .chat import router as chat_router
app.include_router(chat_router)
