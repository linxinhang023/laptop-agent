from tests.test_business import USER

def test_general_chat_without_ticket_and_rag_notice(client):
    cid=client.post('/conversations',headers=USER).json()['id']
    result=client.post(f'/conversations/{cid}/messages',headers=USER,json={'content':'你好，能聊聊吗？'}).json()
    assert result['advanced'] is False
    data=client.get('/conversations/'+cid,headers=USER).json()
    assert data['ticket_id'] is None
    assert '知识库未找到匹配资料' in data['messages'][-1]['content']

def test_chat_allowed_during_approval(client):
    from app.db import Session, Ticket, Conversation, uid
    cid=client.post('/conversations',headers=USER).json()['id']
    with Session.begin() as s:
        tid=uid();s.add(Ticket(id=tid,owner='demo-customer',model='DemoBook-14',serial='DEMO-001',symptom='无法开机',status='awaiting_approval',payload={'observations':[]}))
        s.get(Conversation,cid).ticket_id=tid
    response=client.post(f'/conversations/{cid}/messages',headers=USER,json={'content':'审批一般要多久？','version':1})
    assert response.status_code==200
    with Session() as s: assert s.get(Ticket,tid).status=='awaiting_approval'
