from tests.test_business import USER
from app.db import Session, Ticket

def test_resolved_overrides_stale_unsafe_selection(client):
    cid=client.post('/conversations',headers=USER).json()['id']
    client.post(f'/conversations/{cid}/messages',headers=USER,json={'content':'转人工'})
    for content in ['问题好了','修好了']:
        response=client.post(f'/conversations/{cid}/messages',headers=USER,json={'content':content,'result':'unsafe'})
        assert response.status_code==200
        data=client.get('/conversations/'+cid,headers=USER).json()
        assert data['status']=='resolved'
        assert '已解决' in data['messages'][-1]['content']
