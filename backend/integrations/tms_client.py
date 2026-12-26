import time
import threading
from urllib.parse import urljoin
import requests

class TMSException(Exception):
    pass

class TMSClient:
    """Dellivery TMS client: shared per-key 30 rpm pacing, retries and idempotent writes."""
    _limiters = {}
    _limiters_guard = threading.Lock()

    def __init__(self, base_url, api_key, timeout=20, max_retries=5, min_interval=2.05, session=None):
        self.base_url = base_url.rstrip('/') + '/'
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries
        self.min_interval = min_interval
        self.session = session or requests.Session()
        with self._limiters_guard:
            self._limiter = self._limiters.setdefault(api_key, {'last_request': 0.0, 'lock': threading.Lock()})

    def request(self, method, path, params=None, body=None, idempotency_key=None):
        if not self.api_key:
            raise TMSException('TMS API key is missing')
        headers = {'Authorization': f'Bearer {self.api_key}', 'Accept': 'application/json'}
        if body is not None:
            headers['Content-Type'] = 'application/json'
        if idempotency_key:
            headers['Idempotency-Key'] = idempotency_key
        url = urljoin(self.base_url, path.lstrip('/'))
        for attempt in range(self.max_retries + 1):
            with self._limiter['lock']:
                delay = self.min_interval - (time.monotonic() - self._limiter['last_request'])
                if delay > 0:
                    time.sleep(delay)
                try:
                    response = self.session.request(method, url, headers=headers, params=params,
                                                    json=body, timeout=self.timeout)
                    self._limiter['last_request'] = time.monotonic()
                except requests.RequestException as exc:
                    if attempt == self.max_retries:
                        raise TMSException(f'Network error: {type(exc).__name__}') from exc
                    time.sleep(min(2 ** attempt, 12))
                    continue
            if response.status_code == 429:
                if attempt == self.max_retries:
                    raise TMSException('TMS rate limit exceeded')
                try:
                    wait = float(response.headers.get('Retry-After', min(2 ** attempt, 30)))
                except (TypeError, ValueError):
                    wait = min(2 ** attempt, 30)
                time.sleep(max(wait, 1))
                continue
            if 500 <= response.status_code < 600:
                if attempt == self.max_retries:
                    raise TMSException(
                        f'TMS server error {response.status_code}: '
                        f'{response.text[:500]}'
                    )
                time.sleep(min(2 ** attempt, 12))
                continue
            if not response.ok:
                raise TMSException(f'TMS {response.status_code}: {response.text[:250]}')
            if not response.text:
                return {}
            try:
                return response.json()
            except ValueError:
                return {'raw': response.text}
        raise TMSException('TMS request failed')

    def create_tenant(self, name):
        return self.request('POST', '/v1/sandbox/tenants', body={'name': name})

    def get_ndr(self, status='open', page=1, per_page=50):
        return self.request('GET', '/v1/ndr', params={'status': status, 'page': page, 'per_page': per_page})

    def get_ndrs(self, status='open', per_page=50):
        page, rows = 1, []
        while page:
            data = self.get_ndr(status, page, per_page)
            batch = data.get('data', data.get('ndr', data.get('items', [])))
            if isinstance(batch, list):
                rows.extend(batch)
            page = data.get('next_page')
        return rows

    def get_ndr_by_awb(self, awb):
        return self.request('GET', '/v1/ndr', params={'awb': awb})

    def get_shipment(self, awb):
        return self.request('GET', f'/v1/shipments/{awb}')

    def reattempt(self, awb, date, slot, note='', key=None):
        return self.request('POST', f'/v1/shipments/{awb}/reattempt',
                            body={'date': date, 'slot': slot, 'note': note}, idempotency_key=key)

    def update_address(self, awb, line1, landmark, city, pincode, key=None):
        return self.request('POST', f'/v1/shipments/{awb}/address',
                            body={'line1': line1, 'landmark': landmark, 'city': city,
                                  'pincode': str(pincode)}, idempotency_key=key)

    def prepaid(self, awb, key=None):
        return self.request('POST', f'/v1/shipments/{awb}/payment-mode',
                            body={'mode': 'prepaid'}, idempotency_key=key)

    def rto(self, awb, reason, key=None):
        return self.request('POST', f'/v1/shipments/{awb}/rto',
                            body={'reason': reason}, idempotency_key=key)

    def opt_out(self, awb, key=None):
        return self.request('POST', f'/v1/shipments/{awb}/opt-out', body={}, idempotency_key=key)

    def check_pincode(self, pincode):
        return self.request('GET', f'/v1/pincodes/{pincode}')

    def register_webhook(self, url):
        return self.request('POST', '/v1/webhooks', body={'url': url})

    def create_test_ndr(self, reason_code, language='en', customer_name='Test Customer'):
        return self.request('POST', '/v1/sandbox/ndr',
                            body={'reason_code': reason_code, 'language': language, 'customer_name': customer_name})
