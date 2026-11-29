"""Persisted conversations. Full transcript is retained; bounded context is derived.
Explicit outcome buttons avoid silently interpreting ambiguous user messages as failure.
"""
import uuid
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import update
from .api import identity
from .db import Session, Conversation, Message, Ticket, Job, uid

router=APIRouter(prefix='/conversations')

def own(s,cid,user):
    c=s.get(Conversation,cid)
    if not c or c.owner!=user['owner'] or c.archived: raise HTTPException(404,'会话不存在')
    return c

def add(s,cid,role,content,key):
    if not s.query(Message).filter_by(dedupe=key).first():
        s.add(Message(conversation_id=cid,role=role,content=content,dedupe=key))

def sync(s,c):
    t=s.get(Ticket,c.ticket_id) if c.ticket_id else None
    if not t: return None
    plan=t.payload.get('plan',{})
    if t.status not in ('queued','approved') and plan.get('message'):
        add(s,c.id,'assistant',plan['message'],f'{c.id}:reply:{t.version}:{t.status}')
    elif t.status=='repair_created':
        add(s,c.id,'assistant','寄修申请已批准，寄修单已创建。请联系人工客服确认寄送安排。',f'{c.id}:repair')
    observations=t.payload.get('observations',[])
    # Stable structured summary, not a model-generated assertion of unverified facts.
    c.summary={'model':t.model,'serial':t.serial,'original_symptom':t.symptom[:2000],
        'category':t.category,'status':t.status,'completed_steps':len(observations),
        'recent_results':observations[-3:],'current_step':plan.get('message','')[:1000]}
    return t

@router.get('')
def listing(user=Depends(identity)):
    with Session() as s:
        return [{'id':c.id,'title':c.title,'created_at':c.created_at} for c in
                s.query(Conversation).filter_by(owner=user['owner'],archived=0).order_by(Conversation.created_at.desc()).all()]

@router.post('')
def create(user=Depends(identity)):
    with Session.begin() as s:
        c=Conversation(id=uid(),owner=user['owner']);s.add(c)
        add(s,c.id,'assistant','您好，我是笔记本售后助手。请描述故障，我会结合设备信息逐步排查。若有电池鼓包、冒烟、焦味或进液，请先停止使用并告知。',c.id+':welcome')
        return {'id':c.id}

class Rename(BaseModel):
    title:str=Field(min_length=1,max_length=80)

@router.patch('/{cid}')
def rename(cid:str,body:Rename,user=Depends(identity)):
    with Session.begin() as s: own(s,cid,user).title=body.title
    return {'ok':True}

@router.delete('/{cid}')
def archive(cid:str,user=Depends(identity)):
    with Session.begin() as s: own(s,cid,user).archived=1
    return {'ok':True}

@router.get('/{cid}')
def read(cid:str,user=Depends(identity)):
    with Session.begin() as s:
        c=own(s,cid,user);t=sync(s,c);s.flush()
        messages=s.query(Message).filter_by(conversation_id=cid).order_by(Message.id).all()
        # Model context is bounded independently from the visible transcript.
        recent=[{'role':m.role,'content':m.content[:1500]} for m in messages[-8:]]
        return {'id':cid,'title':c.title,'messages':[{'id':m.id,'role':m.role,'content':m.content,'created_at':m.created_at} for m in messages],
            'context':{'summary':c.summary,'recent_message_count':len(recent),'window':8},
            'status':t.status if t else 'new','version':t.version if t else 0,'ticket_id':c.ticket_id}

class Send(BaseModel):
    content:str=Field(min_length=1,max_length=2000)
    request_id:str=Field(default_factory=lambda:str(uuid.uuid4()),max_length=80)
    version:int=0
    result:str|None=None
    model:str=Field(default='DemoBook-14',max_length=80)
    serial:str=Field(default='DEMO-001',max_length=80)

@router.post('/{cid}/messages')
async def send(cid:str,body:Send,user=Depends(identity)):
    from .resilience import controls, RateLimited
    try: controls.limit('chat:'+user['owner'])
    except RateLimited: raise HTTPException(429,'发送太频繁，请稍后重试')
    from .dialogue import understand, answer
    from .rag import retrieve
    from .skills import classify
    import asyncio
    intent,outcome=await understand(body.content,body.result)
    with Session.begin() as s:
        c=own(s,cid,user)
        key=cid+':user:'+body.request_id
        if s.query(Message).filter_by(dedupe=key).first(): return {'ok':True}
        t=sync(s,c)
        if outcome=='resolved' and t and t.status not in ('queued','approved','repair_created','closed'):
            old=t.version
            message='好的，已记录您反馈的问题已解决，并停止自动排障。如需结束本次服务，可以确认结单。'
            changed=s.execute(update(Ticket).where(Ticket.id==t.id,Ticket.version==old).values(
                version=old+1,status='resolved',payload={**t.payload,'plan':{},'customer_reported_resolved':True}))
            if changed.rowcount!=1: raise HTTPException(409,'状态已变化，请重试')
            add(s,cid,'user',body.content,key)
            add(s,cid,'assistant',message,key+':answer')
            return {'ok':True,'intent':'feedback','advanced':True}
        if intent=='handoff' or outcome=='unsafe':
            safety=outcome=='unsafe'
            if not t:
                t=Ticket(id=uid(),owner=user['owner'],model=body.model,serial=body.serial,
                    symptom=body.content,status='human_required',category='safety' if safety else 'unknown',payload={'observations':[]})
                s.add(t);s.flush();c.ticket_id=t.id
            else:
                old_version=t.version
                changed=s.execute(update(Ticket).where(Ticket.id==t.id,Ticket.version==old_version).values(
                    version=old_version+1,status='human_required',payload={**t.payload,'plan':{},'handoff_requested':True}))
                if changed.rowcount!=1: raise HTTPException(409,'状态已变化，请重试')
                s.query(Job).filter(Job.ticket_id==t.id,Job.status.in_(['queued','running'])).update({'status':'superseded'})
            reply=('请立即远离设备，不要触碰、充电或继续使用；如有明火或烟雾，请联系当地消防或急救。\n\n' if safety else '')+'已记录人工处理请求，并暂停自动排障。当前演示系统尚未连接真人客服，请通过商家官方客服渠道联系人工。'
            add(s,cid,'user',body.content,key)
            add(s,cid,'assistant',reply,key+':answer')
            return {'ok':True,'intent':'handoff','advanced':False}
        recent=s.query(Message).filter_by(conversation_id=cid).order_by(Message.id.desc()).limit(8).all()
        context={'summary':c.summary,'recent':[{'role':m.role,'content':m.content[:1200]} for m in reversed(recent)]}
        advance=(not t and intent in ('symptom','feedback')) or (t and t.status=='needs_information' and intent=='symptom') or (t and t.status=='awaiting_customer' and outcome is not None)
        model=t.model if t else body.model
        category=classify(body.content)
        if category=='unknown' and t: category=t.category
    if not advance:
        error=False
        try:
            evidence=await asyncio.to_thread(retrieve,model,category,body.content,user['owner'])
            docs=[d for d in evidence['documents'] if d.get('distance',0)<=.55]
            context['memories']=evidence['memories']
        except Exception:
            docs=[];error=True
        reply=await answer(body.content,context,docs,error)
        with Session.begin() as s:
            c=own(s,cid,user)
            if not s.query(Message).filter_by(dedupe=key).first():
                add(s,cid,'user',body.content,key)
                add(s,cid,'assistant',reply,key+':answer')
                if c.title=='新的售后咨询': c.title=body.content[:24]
        return {'ok':True,'intent':intent,'advanced':False,'knowledge_found':bool(docs)}
    body.result=outcome
    with Session.begin() as s:
        c=own(s,cid,user)
        key=cid+':user:'+body.request_id
        if s.query(Message).filter_by(dedupe=key).first(): return {'ok':True}
        t=sync(s,c)
        if not t:
            t=Ticket(id=uid(),owner=user['owner'],model=body.model,serial=body.serial,
                     symptom=body.content,payload={'observations':[],'chat_context':{'recent':[{'role':'user','content':body.content}]}})
            s.add(t);s.flush();c.ticket_id=t.id;c.title=body.content[:24]
            s.add(Job(ticket_id=t.id,revision=t.version))
        else:
            if t.version!=body.version: raise HTTPException(409,'进度已更新，请刷新后再发送')
            if t.status in ('queued','approved'): raise HTTPException(409,'正在处理上一条消息，请稍候')
            observations=t.payload.get('observations',[])
            values={}
            if t.status=='needs_information':
                values['symptom']=t.symptom+' '+body.content
            elif t.status=='awaiting_customer':
                if body.result not in ('failed','resolved','unsafe','uncertain'):
                    raise HTTPException(422,'请选择本次排障结果后发送')
                observations=observations+[{'text':body.content,'result':body.result}]
            else: raise HTTPException(409,'当前工单已进入审批或人工处理，暂不接受排障反馈')
            recent=s.query(Message).filter_by(conversation_id=cid).order_by(Message.id.desc()).limit(7).all()
            context={'summary':c.summary,'recent':[{'role':m.role,'content':m.content[:1000]} for m in reversed(recent)]+[{'role':'user','content':body.content}]}
            changed=s.execute(update(Ticket).where(Ticket.id==t.id,Ticket.version==body.version).values(
                version=body.version+1,status='queued',payload={**t.payload,'observations':observations,'chat_context':context},**values))
            if changed.rowcount!=1: raise HTTPException(409,'并发更新，请重试')
            s.add(Job(ticket_id=t.id,revision=body.version+1))
        add(s,cid,'user',body.content,key)
        return {'ok':True}
