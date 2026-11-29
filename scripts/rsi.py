"""Human-reviewed RSI candidate gate. Does not claim autonomous recursive learning."""
import argparse
import asyncio
import json
from app.db import Session, SkillRelease, init_db
from app.skills import load_skill, CATEGORIES
from scripts.evaluate import evaluate

async def candidate(category):
    skill=load_skill(category)
    skill.pop('release_id',None)
    skill['version']=skill['version']+'-candidate'
    if category=='battery':
        skill['steps'][1]='确认适配器规格；先核查充电保护阈值，再考虑其他原因。'
    else:
        skill['steps'][0]+=' 先核对机型和已尝试步骤，避免重复排查。'
    baseline=await evaluate('dev')
    after=await evaluate('dev',skill)
    # Explicitly weak gate: rejects routing regressions, does not establish improvement.
    report={'baseline':baseline,'candidate':after,'gate_passed':after['accuracy']>=baseline['accuracy'],
            'improvement_proven':False,'note':'模板生成候选；须人工检查失败证据，当前指标只验证路由不退化。'}
    with Session.begin() as s:
        row=SkillRelease(category=category,document=skill,status='candidate',report=report)
        s.add(row); s.flush(); return row.id

def publish(release_id):
    with Session.begin() as s:
        row=s.get(SkillRelease,release_id)
        if not row or not row.report or not row.report.get('gate_passed'): raise ValueError('候选未通过评测')
        s.query(SkillRelease).filter_by(category=row.category,status='active').update({'status':'archived'})
        row.status='active'

def rollback(category):
    with Session.begin() as s:
        s.query(SkillRelease).filter_by(category=category,status='active').update({'status':'archived'})
        # Reverts to the checked-in baseline, never selects an unreviewed candidate.

if __name__=='__main__':
    import sys
    if sys.platform=='win32': asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['candidate','publish','rollback'])
    p.add_argument('target')
    args=p.parse_args(); init_db()
    if args.action=='candidate':
        if args.target not in CATEGORIES: raise ValueError('未知类别')
        print(asyncio.run(candidate(args.target)))
    elif args.action=='publish': publish(args.target)
    else: rollback(args.target)
