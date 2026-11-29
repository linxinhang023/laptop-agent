import json
import asyncio
import os
from contextlib import asynccontextmanager
from typing import TypedDict
from langgraph.graph import StateGraph, END
from . import config
from .skills import classify, load_skill
from .rag import retrieve
from .tools import invoke, model_invoke
from .model import recommend
from .db import Session, Ticket

class State(TypedDict, total=False):
    ticket_id: str
    owner: str
    model: str
    serial: str
    symptom: str
    observations: list
    category: str
    status: str
    context: dict
    warranty: dict
    skill: dict
    plan: dict
    revision: int
    shipping_consent: bool
    chat_context: dict

async def triage(state):
    observations = state.get('observations', [])
    all_text = state['symptom'] + ' ' + ' '.join(o.get('text','') for o in observations)
    category = classify(all_text)
    # Preserve the original branch unless a later observation establishes a safety issue.
    if category != 'safety': category = classify(state['symptom'])
    if category!='safety' and os.getenv('MODEL_MODE')=='ollama':
        from .ollama import diagnose
        try:
            diagnosis=await diagnose(state['symptom'],observations)
            if diagnosis['confidence']>=.65 and (category=='unknown' or diagnosis['category']=='safety'):
                category=diagnosis['category']
        except Exception:
            pass # Rule fallback; unknown remains a clarification request.
    return {'category':category}

def route(state):
    return 'stop' if state['category'] in ('safety','unknown') else 'lookup'

def stop(state):
    safety = state['category'] == 'safety'
    return {'status':'human_required' if safety else 'needs_information',
            'plan':{'action':'human' if safety else 'clarify', 'message':
                '停止使用与充电；如能安全操作则断开外部电源，不拆机。转人工评估后续处理。' if safety
                else '请说明是否有电源灯、风扇、屏幕显示，以及具体报错。', 'evidence':[]}}

async def lookup(state):
    warranty = await model_invoke('warranty', {'serial': state['serial']})
    query=state['symptom']+' '+ ' '.join(o.get('text','') for o in state.get('observations',[])[-2:])
    context = await asyncio.to_thread(retrieve, state['model'], state['category'], query, state['owner'])
    return {'warranty':warranty, 'context':context, 'skill':load_skill(state['category'])}

async def decide(state):
    context, skill = state['context'], state['skill']
    if not context['documents'] or not state['warranty'].get('verified'):
        return {'status':'human_required','plan':{'action':'human','message':'资料或设备凭证不足，转人工核验。','evidence':context['documents']}}
    observations = state.get('observations', [])
    if observations and observations[-1]['result'] == 'resolved':
        return {'status':'resolved','plan':{'action':'resolved','message':'请确认问题已经解决，然后结单。','evidence':context['documents']}}
    if observations and observations[-1]['result'] == 'unsafe':
        return {'status':'human_required','plan':{'action':'human','message':'用户报告风险，停止远程排查并转人工。','evidence':context['documents']}}
    if any(o['result']=='uncertain' for o in observations):
        return {'status':'human_required','plan':{'action':'human','message':'排障结果无法可靠判断，转人工技术支持。','evidence':context['documents']}}
    if len(observations) < len(skill['steps']):
        step = skill['steps'][len(observations)]
        response = await recommend({'next_step':step,'evidence':context['documents'],
            'memories':context['memories'], 'observations':observations[-3:],
            'conversation':state.get('chat_context',{})})
        return {'status':'awaiting_customer','plan':{'action':'troubleshoot','step_index':len(observations),
            'message':response['text'],'model':response,'evidence':context['documents'],
            'memory_ids':[m['id'] for m in context['memories']]}}
    in_warranty = state['warranty'].get('in_warranty', False)
    return {'status':'awaiting_approval','plan':{'action':'repair','message':
        '安全远程排查未解决，建议寄修检测。' + ('保修责任以检测与审批为准。' if in_warranty else '已过保，费用需另行报价确认。'),
        'in_warranty':in_warranty,'evidence':context['documents']}}

def approved_route(state):
    with Session() as s:
        ticket = s.get(Ticket, state['ticket_id'])
        return 'repair' if ticket and ticket.status == 'approved' else 'triage'

async def repair(state):
    result = await model_invoke('create_repair', {'ticket_id':state['ticket_id'],
                                          'idempotency_key':'repair:'+state['ticket_id']})
    return {'status':'repair_created','plan':{'action':'repair_created', **result}}

def build(checkpointer):
    graph = StateGraph(State)
    graph.add_node('entry', lambda state: {})
    for name, function in [('triage',triage),('stop',stop),('lookup',lookup),('decide',decide),('repair',repair)]:
        graph.add_node(name,function)
    graph.set_entry_point('entry')
    graph.add_conditional_edges('entry', approved_route, {'repair':'repair','triage':'triage'})
    graph.add_conditional_edges('triage',route,{'stop':'stop','lookup':'lookup'})
    graph.add_edge('lookup','decide')
    for name in ('stop','decide','repair'): graph.add_edge(name,END)
    return graph.compile(checkpointer=checkpointer)

@asynccontextmanager
async def runtime():
    if config.CHECKPOINT_URL.startswith('postgres'):
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        async with AsyncPostgresSaver.from_conn_string(config.CHECKPOINT_URL) as saver:
            await saver.setup()
            yield build(saver)
    else:
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
        async with AsyncSqliteSaver.from_conn_string(config.CHECKPOINT_URL) as saver:
            await saver.setup()
            yield build(saver)
