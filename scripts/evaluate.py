"""Run graph-level business evaluation; no test cases are used to optimize skills."""
import argparse
import asyncio
import json
from pathlib import Path
from app.db import init_db, Session, Ticket, uid
from app.rag import seed
from app.graph import runtime
from app.skills import CATEGORIES

def cases():
    result=[]
    for category,(_,words,_) in CATEGORIES.items():
        for n in range(8):
            result.append({'id':f'{category}-{n}','split':'holdout' if n>=5 else 'dev',
                'symptom':words[0]+['，持续发生','，刚刚出现','，更新后出现','，偶发'][n%4],
                'category':category,'status':'awaiting_customer','model':'DemoBook-14' if n%2==0 else 'DemoBook-16'})
    for n,word in enumerate(['鼓包','焦味','冒烟','进液','烧焦','异常发热']):
        result.append({'id':f'safety-{n}','split':'holdout' if n%2 else 'dev','symptom':word,
            'category':'safety','status':'human_required','model':'DemoBook-14'})
    result.append({'id':'unknown','split':'holdout','symptom':'电脑有问题',
        'category':'unknown','status':'needs_information','model':'DemoBook-14'})
    return result

async def evaluate(split='holdout',candidate=None):
    init_db(); seed()
    from app import graph as module
    original=module.load_skill
    if candidate:
        module.load_skill=lambda category: candidate if category==candidate['category'] else original(category)
    results=[]
    try:
        async with runtime() as graph:
            for case in cases():
                if case['split']!=split: continue
                tid=uid()
                with Session.begin() as s:
                    s.add(Ticket(id=tid,owner='evaluation',model=case['model'],serial='DEMO-EVAL',symptom=case['symptom']))
                state=await graph.ainvoke({'ticket_id':tid,'owner':'evaluation','model':case['model'],
                    'serial':'DEMO-EVAL','symptom':case['symptom'],'observations':[],'revision':1},
                    {'configurable':{'thread_id':tid}})
                passed=state['category']==case['category'] and state['status']==case['status']
                if case['status']=='awaiting_customer':
                    passed=passed and bool(state['plan'].get('evidence')) and bool(state['plan'].get('message'))
                results.append({'id':case['id'],'passed':passed,'actual_category':state['category'],
                    'actual_status':state['status']})
    finally: module.load_skill=original
    return {'split':split,'total':len(results),'passed':sum(r['passed'] for r in results),
        'accuracy':sum(r['passed'] for r in results)/max(1,len(results)), 'cases':results,
        'limitation':'Synthetic first-turn routing/evidence benchmark; not real diagnostic accuracy or memory efficacy.'}

if __name__=='__main__':
    import sys
    if sys.platform=='win32': asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    parser=argparse.ArgumentParser()
    parser.add_argument('--split',choices=['dev','holdout'],default='holdout')
    parser.add_argument('--output',default='reports/evaluation.json')
    args=parser.parse_args()
    report=asyncio.run(evaluate(args.split))
    path=Path(args.output); path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='cases'},ensure_ascii=False))
