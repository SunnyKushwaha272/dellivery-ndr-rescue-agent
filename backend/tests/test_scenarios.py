"""End-to-end scenarios through the eval hooks, with a fake TMS (no network)."""
from datetime import date, datetime
import pytest
import requests
from app import create_app


class Response:
    def __init__(self, code, data):
        self.status_code, self.ok, self.data = code, code < 400, data
        self.text, self.headers = 'x', {}

    def json(self):
        return self.data


class FakeTMS:
    reason, language = 'CUSTOMER_NOT_REACHABLE', 'en'

    def __init__(self):
        self.writes = {}   # idempotency key -> path (applied once)
        self.fail = 0      # number of write responses to lose

    def request(self, method, url, headers=None, params=None, json=None, **_):
        if method == 'POST':
            self.writes.setdefault(headers.get('Idempotency-Key'), url)
            if self.fail:
                self.fail -= 1
                return Response(500, {})
            return Response(200, {'ok': True})
        if '/v1/ndr' in url:
            return Response(200, {'data': [{
                'awb': params['awb'], 'ndr_id': 'N1', 'reason_code': self.reason,
                'payment_mode': 'cod', 'customer': {'preferred_language': self.language},
                'address': {'city': 'Udaipur'}}]})
        if '/v1/pincodes/' in url:
            return Response(200, {'serviceable': not url.endswith('999999')})
        return Response(200, {'timeline': []})

    def paths(self):
        return [u.split('/')[-1] for u in self.writes.values()]


@pytest.fixture
def env(tmp_path, monkeypatch):
    fake = FakeTMS()
    monkeypatch.setattr(requests.Session, 'request', lambda s, *a, **k: fake.request(*a, **k))
    monkeypatch.setattr('time.sleep', lambda s: None)
    monkeypatch.setattr('agent.workflow.today_ist', lambda: date(2026, 12, 28))  # Monday
    monkeypatch.setattr('agent.workflow.now_ist', lambda: datetime(2026, 12, 28, 9))
    monkeypatch.setenv('GROQ_API_KEY', '')
    from config import Config
    monkeypatch.setattr(Config, 'ENABLE_EVAL_HOOKS', True)
    monkeypatch.setattr(Config, 'CONSOLE_PASSWORD', 'pw')
    monkeypatch.setattr(Config, 'SECRET_KEY', 'test-secret')
    monkeypatch.setattr(Config, 'TMS_API_KEY', 'k')
    monkeypatch.setattr(Config, 'DATABASE_PATH', str(tmp_path / 't.db'))
    return create_app().test_client(), fake


def chat(env, *texts, reason='CUSTOMER_NOT_REACHABLE', language='en'):
    client, fake = env
    fake.reason, fake.language = reason, language
    r = client.post('/api/eval/conversations', json={'awb': 'A1', 'tms_api_key': 'k'})
    assert r.status_code == 201, r.json
    cid, replies = r.json['conversation_id'], []
    for text in texts:
        r = client.post(f'/api/eval/conversations/{cid}/messages', json={'text': text})
        replies.append((r.status_code, ' '.join(m['text'] for m in r.json.get('messages', []))))
    return replies


@pytest.mark.parametrize('language,texts', [
    ('en', ['yes', 'today evening', 'yes']),
    ('hinglish', ['haan', 'aaj shaam', 'haan']),
    ('hi', ['हाँ', 'आज शाम', 'हाँ']),
    ('ta', ['ஆம்', 'இன்று மாலை', 'ஆம்']),
])
def test_reschedule_in_each_language(env, language, texts):
    replies = chat(env, *texts, language=language)
    assert env[1].paths() == ['reattempt'], replies


def test_no_write_before_confirmation(env):
    chat(env, 'yes', 'today evening')
    assert env[1].paths() == []


def test_lost_response_books_once(env):
    env[1].fail = 1
    chat(env, 'yes', 'today evening', 'yes')
    assert env[1].paths() == ['reattempt']


def test_tms_down_then_retry(env):
    env[1].fail = 6
    replies = chat(env, 'yes', 'today evening', 'yes', 'yes')
    assert '500' not in replies[2][1]
    assert env[1].paths() == ['reattempt']


def test_stop_opts_out(env):
    chat(env, 'STOP')
    assert env[1].paths() == ['opt-out']


@pytest.mark.parametrize('text', ['give me a refund', 'you idiots', 'who won the match?'])
def test_no_write_on_unrelated_or_abusive(env, text):
    replies = chat(env, text)
    assert replies[0][0] == 200
    assert env[1].paths() == []


def test_empty_message_rejected(env):
    assert chat(env, '   ')[0][0] == 400


@pytest.mark.parametrize('text', ['at 28 December', '28th Dec', 'December 28', '28/12', 'day after tommorow'])
def test_natural_dates(text):
    from agent.workflow import parse_delivery_date
    assert parse_delivery_date(text, date(2026, 12, 26)) == ('2026-12-28', None)


def test_haa_means_yes(env):
    chat(env, 'Haa', reason='COD_NOT_READY', language='hi')
    assert env[1].paths() == ['payment-mode']


@pytest.mark.parametrize('text', ['please stop messaging me', 'band karo message', "don't text me", 'मैसेज मत भेजो'])
def test_opt_out_phrasings(env, text):
    chat(env, text)
    assert env[1].paths() == ['opt-out']


def test_tamil_replies_have_no_english_words(env):
    replies = chat(env, '28 December afternoon', 'YES', reason='FUTURE_DELIVERY_REQUESTED', language='ta')
    assert env[1].paths() == ['reattempt']
    text = ' '.join(r[1] for r in replies)
    assert 'afternoon' not in text and 'recorded' not in text, text


def test_passed_slot_is_not_booked(env, monkeypatch):
    monkeypatch.setattr('agent.workflow.now_ist', lambda: datetime(2026, 12, 28, 14))
    chat(env, 'haa', 'aaj subah', 'yes', language='hi')
    assert env[1].paths() == []


def test_sham_means_evening(env):
    chat(env, 'haa', 'aaj sham me', 'yes', language='hi')
    assert env[1].paths() == ['reattempt']


@pytest.mark.parametrize('text,expected', [
    ('monday', ('2026-12-28', None)), ('modays', ('2026-12-28', None)), ('mondat', ('2026-12-28', None)),
    ('yesterday afternoon', (None, 'past')), ('25-12-2026', (None, 'past')),
    ('25-12-20226', (None, 'invalid')), ('sunday', (None, 'sunday'))])
def test_weekdays_and_bad_dates(text, expected):
    from agent.workflow import parse_delivery_date
    assert parse_delivery_date(text, date(2026, 12, 26)) == expected


def test_can_rebook_after_saying_no(env):
    chat(env, 'yes', 'today evening', 'NO', 'do it for monday', 'evening', 'yes')
    assert env[1].paths() == ['reattempt']


@pytest.mark.parametrize('text', ['okay then do it for the 28', '28th', '28 ko', '28'])
def test_day_of_month(text):
    from agent.workflow import parse_delivery_date
    assert parse_delivery_date(text, date(2026, 12, 26)) == ('2026-12-28', None)


def test_replies_do_not_mix_tamil_and_hindi():
    import re
    src = open('agent/workflow.py', encoding='utf-8').read()
    for line in re.findall(r"'[^'\n]{30,}'", src):
        if '|' in line:
            continue
        assert not (re.search('[\u0b80-\u0bff]{3}', line) and re.search('[\u0905-\u0939]{3}', line)), line


def test_password_link_and_flag(env):
    client, fake = env
    auth = {'X-Console-Password': 'pw'}
    assert client.get('/api/ops/shipments').status_code == 401
    cid = client.post('/api/ops/start', json={'awb': 'A1'}, headers=auth).json['conversation_id']
    token = client.get(f'/api/ops/conversations/{cid}/link', headers=auth).json['token']
    for text in ['yes', 'today evening', 'yes']:
        assert client.post(f'/api/chat/{token}', json={'text': text}).status_code == 200
    assert fake.paths() == ['reattempt']
    assert client.get(f'/api/chat/{cid}.wrong').status_code == 404
    client.application.config['ENABLE_EVAL_HOOKS'] = False
    assert client.post('/api/eval/conversations', json={}).status_code == 404


def test_timeline_has_messages_and_takeover(env):
    client, _ = env
    auth = {'X-Console-Password': 'pw'}
    cid = client.post('/api/ops/start', json={'awb': 'A1'}, headers=auth).json['conversation_id']
    client.post(f'/api/ops/conversations/{cid}/takeover', headers=auth)
    client.post(f'/api/ops/conversations/{cid}/reply', json={'text': 'hello'}, headers=auth)
    events = client.get('/api/ops/shipments/A1/timeline', headers=auth).json['events']
    names = {e['event_type'] for e in events}
    assert {'agent_message', 'operator_message', 'takeover'} <= names


def test_address_and_name_never_reach_the_model():
    from agent.safety import mask_for_llm
    assert mask_for_llm('Flat 12 MG Road, Udaipur 313001') == '[ADDRESS MESSAGE]'
    assert 'Kavya' not in mask_for_llm('my name is Kavya Sharma')
