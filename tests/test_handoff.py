from tests.test_business import USER

def test_handoff_is_real_state_change_without_model(client):
    cid=client.post('/conversations',headers=USER).json()['id']
    result=client.post(f'/conversations/{cid}/messages',headers=USER,json={'content':'转人工'})
    assert result.status_code==200
    data=client.get('/conversations/'+cid,headers=USER).json()
    assert data['status']=='human_required'
    assert '尚未连接真人客服' in data['messages'][-1]['content']
    assert len(data['messages'][-1]['content'])<150

def test_explosion_stops_immediately(client):
    cid=client.post('/conversations',headers=USER).json()['id']
    client.post(f'/conversations/{cid}/messages',headers=USER,json={'content':'电脑爆炸了'})
    data=client.get('/conversations/'+cid,headers=USER).json()
    assert data['status']=='human_required'
    assert '远离设备' in data['messages'][-1]['content']
