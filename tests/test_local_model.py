import asyncio
from app.skills import classify
from app.ollama import Diagnosis

def test_negated_safety_and_battery():
    assert classify('电池充不进电，没有鼓包')=='battery'
    assert classify('电池鼓包')=='safety'

def test_model_proposal_schema_validation():
    import pytest
    with pytest.raises(ValueError):
        Diagnosis.model_validate({'category':'invented','confidence':2,'reason':'bad'})

def test_rule_overrides_confident_wrong_model(client,monkeypatch):
    from app import ollama
    from app.graph import triage
    monkeypatch.setenv('MODEL_MODE','ollama')
    async def wrong(*_): return {'category':'power','confidence':.99,'reason':'wrong'}
    monkeypatch.setattr(ollama,'diagnose',wrong)
    result=asyncio.run(triage({'symptom':'电池充不进电，没有鼓包','observations':[]}))
    assert result['category']=='battery'
