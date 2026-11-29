import asyncio
import logging
import time
import uuid
from sqlalchemy import or_, and_, update
from . import config
from .db import Session, Job, Ticket, Snapshot, init_db, event
from .graph import runtime
from .rag import seed
from .resilience import controls, Busy

log = logging.getLogger(__name__)

def claim(worker):
    now = time.time()
    eligible = or_(and_(Job.status=='queued', Job.available_at<=now),
                   and_(Job.status=='running', Job.lease_until<now))
    with Session.begin() as s:
        job = s.query(Job).filter(eligible).order_by(Job.available_at,Job.id).first()
        if not job: return None
        result = s.execute(update(Job).where(Job.id==job.id, eligible).values(
            status='running',worker=worker,lease_until=now+config.LEASE_SECONDS,attempts=Job.attempts+1))
        return job.id if result.rowcount == 1 else None

async def heartbeat(job_id, worker):
    while True:
        await asyncio.sleep(20)
        with Session.begin() as s:
            s.execute(update(Job).where(Job.id==job_id,Job.worker==worker,Job.status=='running')
                      .values(lease_until=time.time()+config.LEASE_SECONDS))

async def process(job_id, worker, graph):
    with Session() as s:
        job = s.get(Job, job_id)
        ticket = s.get(Ticket, job.ticket_id)
        if ticket.version != job.revision:
            with Session.begin() as out: out.get(Job,job_id).status='superseded'
            return
        values = {'ticket_id':ticket.id,'owner':ticket.owner,'model':ticket.model,'serial':ticket.serial,
                  'symptom':ticket.symptom,'revision':ticket.version, **ticket.payload}
        ticket_id, revision = ticket.id, ticket.version
    cfg = {'configurable':{'thread_id':ticket_id}, 'recursion_limit':15}
    with controls.lock(ticket_id):
        checkpoint = await graph.aget_state(cfg)
        # Resume an incomplete graph only if it belongs to this exact business revision.
        resume = checkpoint.values.get('revision') == revision and bool(checkpoint.next)
        result = await asyncio.wait_for(graph.ainvoke(None if resume else values, cfg), timeout=120)
        with Session.begin() as s:
            job = s.get(Job, job_id)
            ticket = s.get(Ticket,ticket_id)
            if job.worker != worker or job.status != 'running' or ticket.version != revision:
                return
            ticket.status = result['status']
            ticket.category = result['category'] if 'category' in result else ticket.category
            ticket.payload = {**ticket.payload,'plan':result['plan']}
            if not s.query(Snapshot).filter_by(ticket_id=ticket_id,revision=revision).first():
                s.add(Snapshot(ticket_id=ticket_id,revision=revision,body=result))
            job.status='done'
        event(ticket_id,'completed',revision=revision,status=result['status'])

async def run_once(graph, worker=None):
    worker = worker or str(uuid.uuid4())
    job_id = claim(worker)
    if not job_id: return False
    pulse = asyncio.create_task(heartbeat(job_id,worker))
    try:
        await process(job_id,worker,graph)
    except Exception as exc:
        log.exception('job_failed id=%s',job_id)
        with Session.begin() as s:
            job = s.get(Job,job_id)
            if job.worker == worker and job.status == 'running':
                job.error=type(exc).__name__
                job.status='queued' if job.attempts < 3 else 'failed'
                job.available_at=time.time() + min(2**job.attempts,30)
                if job.status=='failed': s.get(Ticket,job.ticket_id).status='human_required'
    finally:
        pulse.cancel()
        try: await pulse
        except asyncio.CancelledError: pass
    return True

async def main():
    init_db()
    seed()
    worker=str(uuid.uuid4())
    async with runtime() as graph:
        while True:
            if not await run_once(graph,worker): await asyncio.sleep(.5)

if __name__=='__main__':
    import sys
    if sys.platform=='win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
