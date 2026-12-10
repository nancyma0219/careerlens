import agents, litellm, pytest
def test_transient_error_is_retried_once(monkeypatch):
    calls=[]
    def fake(**k):
        calls.append(1)
        if len(calls)==1: raise litellm.Timeout(message='slow',model='m',llm_provider='vertex_ai')
        return 'ok'
    monkeypatch.setattr(litellm,'completion',fake); monkeypatch.setattr(agents.time,'sleep',lambda s:None)
    assert agents._completion(model='m') == 'ok' and len(calls)==2
def test_real_error_is_not_retried(monkeypatch):
    calls=[]
    def fake(**k): calls.append(1); raise ValueError('bad request')
    monkeypatch.setattr(litellm,'completion',fake)
    with pytest.raises(ValueError): agents._completion(model='m')
    assert len(calls)==1
