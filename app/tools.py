"""Local business tools. Shared by in-process function calling and stdio MCP."""
import asyncio
import os
from datetime import date
from sqlalchemy.exc import IntegrityError
from .db import Session, Ticket, Repair, Approval, uid
from .resilience import controls

def warranty(serial: str) -> dict:
    # Deliberately synthetic fixture; expiry can be changed through a serial prefix.
    if not serial.startswith(('DEMO-', 'EXPIRED-')):
        return {'verified': False, 'reason': '未找到模拟设备，请人工核验凭证'}
    expiry = '2020-01-01' if serial.startswith('EXPIRED-') else '2099-01-01'
    return {'verified': True, 'serial': serial, 'expires': expiry,
            'in_warranty': date.fromisoformat(expiry) >= date.today(), 'source': 'local-demo-orders-v1'}

def create_repair(ticket_id: str, idempotency_key: str) -> dict:
    with Session() as s:
        existing = s.query(Repair).filter_by(ticket_id=ticket_id).first()
        if existing:
            if existing.idempotency_key != idempotency_key: raise ValueError('幂等键冲突')
            return {'repair_id': existing.id, 'status': existing.status}
        ticket = s.get(Ticket, ticket_id)
        if not ticket: raise ValueError('工单不存在')
        approval = s.query(Approval).filter_by(ticket_id=ticket_id, version=ticket.version,
                                              decision='approved').first()
        if not approval: raise ValueError('当前方案未批准')
        if not ticket.payload.get('shipping_consent'): raise ValueError('用户未确认寄修与数据备份提示')
        row = Repair(id=uid(), ticket_id=ticket_id, idempotency_key=idempotency_key,
                     detail={'serial': ticket.serial, 'simulated': True})
        s.add(row)
        try: s.commit()
        except IntegrityError:
            s.rollback()
            row = s.query(Repair).filter_by(ticket_id=ticket_id).one()
            if row.idempotency_key != idempotency_key: raise ValueError('幂等键冲突')
        return {'repair_id': row.id, 'status': row.status}

FUNCTIONS = {'warranty': warranty, 'create_repair': create_repair}

async def model_invoke(name,arguments):
    from .db import event
    if os.getenv('MODEL_MODE')=='ollama':
        try:
            from .ollama import propose_tool
            proposal=await propose_tool(name,arguments)
            event(arguments.get('ticket_id','tool-audit'),'function_call',tool=name,validated=True)
        except Exception as exc:
            # Only read-only tools may fall back to a deterministic call.
            event(arguments.get('ticket_id','tool-audit'),'function_call_fallback',tool=name,error=type(exc).__name__)
            if name!='warranty': raise ValueError('写工具提议失败，需人工处理') from exc
    return await invoke(name,arguments)
SCHEMAS = [
 {'type':'function','function':{'name':'warranty','description':'查询模拟订单和保修',
  'parameters':{'type':'object','properties':{'serial':{'type':'string'}},'required':['serial'],'additionalProperties':False}}},
 {'type':'function','function':{'name':'create_repair','description':'审批后创建寄修单',
  'parameters':{'type':'object','properties':{'ticket_id':{'type':'string'},'idempotency_key':{'type':'string'}},
                'required':['ticket_id','idempotency_key'],'additionalProperties':False}}}]

async def invoke(name, arguments):
    if name not in FUNCTIONS: raise ValueError('未知工具')
    async def operation():
        if os.getenv('TOOL_TRANSPORT', 'local') == 'mcp':
            import sys
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
            params = StdioServerParameters(command=sys.executable, args=['-m','app.mcp_server'], env=dict(os.environ))
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool(name, arguments)
                    if result.is_error: raise ValueError(str(result.content))
                    import json
                    if result.structured_content is not None: return result.structured_content
                    return json.loads(result.content[0].text)
        return await asyncio.to_thread(FUNCTIONS[name], **arguments)
    return await controls.call('tool:' + name, operation)
