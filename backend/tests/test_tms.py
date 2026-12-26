import requests
from integrations.tms_client import TMSClient

class Response:
    status_code = 200
    ok = True
    text = '{"ok": true}'
    headers = {}
    def json(self):
        return {'ok': True}

class LostResponseSession:
    def __init__(self):
        self.calls = []
    def request(self, method, url, headers=None, **kwargs):
        self.calls.append(headers.get('Idempotency-Key'))
        if len(self.calls) == 1:
            # Simulate: upstream accepted the write, but the client lost the response.
            raise requests.ConnectionError('simulated lost response')
        return Response()


def test_retry_reuses_same_idempotency_key(monkeypatch):
    monkeypatch.setattr('integrations.tms_client.time.sleep', lambda _seconds: None)
    session = LostResponseSession()
    client = TMSClient('https://example.test', 'test-key', min_interval=0, max_retries=1, session=session)
    result = client.reattempt('AWB123', '2026-12-24', 'afternoon', key='stable-key')
    assert result == {'ok': True}
    assert session.calls == ['stable-key', 'stable-key']
