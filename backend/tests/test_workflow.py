from datetime import date
from agent.workflow import parse_delivery_date, extract_slot, respond


def test_explicit_date_with_comma():
    parsed, error = parse_delivery_date('December 24, 2026, afternoon', today=date(2026, 12, 23))
    assert parsed == '2026-12-24'
    assert error is None


def test_date_then_slot_is_retained():
    state = {'language': 'en', 'reason_code': 'CUSTOMER_NOT_REACHABLE'}
    _, state, _ = respond('day after tomorrow', state, 'en', 'CUSTOMER_NOT_REACHABLE')
    _, state, _ = respond('afternoon', state, 'en', 'CUSTOMER_NOT_REACHABLE')
    assert state['pending_date']
    assert state['pending_slot'] == 'afternoon'
    assert state['confirm_reattempt'] is True


def test_confirmation_returns_reattempt_action():
    state = {'confirm_reattempt': True, 'pending_date': '2026-12-24', 'pending_slot': 'afternoon'}
    _, state, action = respond('YES', state, 'en', 'CUSTOMER_NOT_REACHABLE')
    assert action == {'action': 'reattempt', 'date': '2026-12-24', 'slot': 'afternoon'}


def test_stop_returns_opt_out():
    _, state, action = respond('STOP', {}, 'en', 'CUSTOMER_NOT_REACHABLE')
    assert state['opted_out'] is True
    assert action['action'] == 'opt_out'


def test_sunday_rejected():
    parsed, error = parse_delivery_date('2026-12-27', today=date(2026, 12, 24))
    assert parsed is None and error == 'sunday'


def test_hindi_and_tamil_date_slots():
    state = {'language': 'hi'}
    _, state, _ = respond('हाँ चाहिए, परसों शाम में आ जाइए।', state, 'hi', 'CUSTOMER_NOT_REACHABLE')
    assert state['pending_slot'] == 'evening'
    assert state['confirm_reattempt'] is True

    state = {'language': 'ta'}
    _, state, _ = respond('ஆம் வேண்டும். நாளை மறுநாள் மாலை வாருங்கள்.', state, 'ta', 'CUSTOMER_NOT_REACHABLE')
    assert state['pending_slot'] == 'evening'
    assert state['confirm_reattempt'] is True


def test_address_short_pincode_then_correction():
    state = {'language': 'hinglish'}
    _, state, action = respond('Address galat hai. Flat 302, Shanti Apartments, Sector 21, SBI ATM ke paas, pincode 41102', state, 'hinglish', 'ADDRESS_ISSUE')
    assert action is None
    assert state['pending_address']['rejected_pincode'] == '41102'
    _, state, action = respond('Sorry, 411021 hai', state, 'hinglish', 'ADDRESS_ISSUE')
    assert action is None
    _, state, action = respond('Haan sahi hai', state, 'hinglish', 'ADDRESS_ISSUE')
    assert action['pincode'] == '411021'
    assert action['line1'] == 'Flat 302, Shanti Apartments, Sector 21'
