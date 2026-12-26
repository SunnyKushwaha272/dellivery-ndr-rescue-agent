from integrations.tms_client import TMSClient

class R:
    def __init__(self, code): self.status_code, self.ok, self.text, self.headers = code, code < 400, '{}', {}
    def json(self): return {}

class Flaky:
    def __init__(self): self.keys = []
    def request(self, *a, **k):
        self.keys.append(k['headers'].get('Idempotency-Key'))
        return R(500 if len(self.keys) < 4 else 200)

def test_retries_500_with_same_key(monkeypatch):
    monkeypatch.setattr('time.sleep', lambda s: None)
    s = Flaky()
    TMSClient('http://x', 'k-flaky', session=s).prepaid('A1', key='abc')
    assert s.keys == ['abc'] * 4
