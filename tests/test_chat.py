from tests.test_business import USER, tick

def test_conversation_context_and_persistence(client):
    cid=client.post('/conversations',headers=USER).json()['id']
    body={'content':'电池充不进电','request_id':'first'}
    assert client.post(f'/conversations/{cid}/messages',headers=USER,json=body).status_code==200
    assert client.post(f'/conversations/{cid}/messages',headers=USER,json=body).status_code==200
    tick()
    data=client.get('/conversations/'+cid,headers=USER).json()
    assert len([m for m in data['messages'] if m['role']=='user'])==1
    assert data['status']=='awaiting_customer'
    assert data['context']['summary']['model']=='DemoBook-14'
    assert client.post(f'/conversations/{cid}/messages',headers=USER,json={'content':'为什么要检查适配器？','version':data['version']}).status_code==200
    unchanged=client.get('/conversations/'+cid,headers=USER).json()
    assert unchanged['version']==data['version']
    assert unchanged['context']['summary']['completed_steps']==0
    assert client.post(f'/conversations/{cid}/messages',headers=USER,json={'content':'已检查仍不行','result':'failed','version':data['version']}).status_code==200
    tick()
    updated=client.get('/conversations/'+cid,headers=USER).json()
    assert updated['context']['summary']['completed_steps']==1
    assert updated['context']['recent_message_count']<=8
    assert client.patch('/conversations/'+cid,headers=USER,json={'title':'电池报障'}).status_code==200
    assert client.get('/conversations',headers=USER).json()[0]['title']=='电池报障'
    assert client.delete('/conversations/'+cid,headers=USER).status_code==200
    assert client.get('/conversations/'+cid,headers=USER).status_code==404
