import hashlib
import json
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from database.db import get_db
from agent.workflow import initial_message, respond, reminder_message
from integrations.tms_client import TMSClient, TMSException

IST = ZoneInfo('Asia/Kolkata')


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _extract_ndr(payload):
    if isinstance(payload, list):
        return payload[0] if payload else None

    if isinstance(payload, dict):
        for key in ('data', 'ndr', 'items'):
            value = payload.get(key)

            if isinstance(value, list):
                return value[0] if value else None

            if isinstance(value, dict):
                return value

        if payload.get('awb'):
            return payload

    return None


def save_shipment(db, ndr):
    customer = ndr.get('customer') or {}
    address = ndr.get('address') or {}

    db.execute(
        '''INSERT INTO shipments(
            awb, ndr_id, brand, reason_code, status,
            customer_name, preferred_language, city,
            payment_mode, cod_amount, address_json, raw_json
        )
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(awb) DO UPDATE SET
            ndr_id=excluded.ndr_id,
            brand=excluded.brand,
            reason_code=excluded.reason_code,
            customer_name=excluded.customer_name,
            preferred_language=excluded.preferred_language,
            city=excluded.city,
            payment_mode=excluded.payment_mode,
            cod_amount=excluded.cod_amount,
            address_json=excluded.address_json,
            raw_json=excluded.raw_json,
            last_seen=CURRENT_TIMESTAMP''',
        (
            ndr.get('awb'),
            ndr.get('ndr_id'),
            ndr.get('brand'),
            ndr.get('reason_code'),
            'open',
            customer.get('name'),
            customer.get('preferred_language'),
            address.get('city'),
            ndr.get('payment_mode'),
            ndr.get('cod_amount'),
            _json(address),
            _json(ndr)
        )
    )


def ensure_conversation(awb, language=None):
    db = get_db()

    existing = db.execute(
        'SELECT id FROM conversations WHERE awb=? ORDER BY created_at DESC LIMIT 1',
        (awb,)
    ).fetchone()

    if existing:
        cid = existing['id']

        messages = [
            dict(x) for x in db.execute(
                'SELECT text FROM messages WHERE conversation_id=? ORDER BY id',
                (cid,)
            ).fetchall()
        ]

        return cid, messages

    shipment = db.execute(
        'SELECT * FROM shipments WHERE awb=?',
        (awb,)
    ).fetchone()

    language = (
        language
        or (shipment['preferred_language'] if shipment else None)
        or 'en'
    )

    if language not in {'en', 'hi', 'hinglish', 'ta'}:
        language = 'en'

    cid = str(uuid.uuid4())

    reason = (
        shipment['reason_code']
        if shipment else 'CUSTOMER_NOT_REACHABLE'
    )

    state = {
        'language': language,
        'reason_code': reason,
        'reminder_sent': False
    }

    if reason == 'CUSTOMER_NOT_REACHABLE':
        state['awaiting_reattempt_consent'] = True

    elif reason == 'FUTURE_DELIVERY_REQUESTED':
        state['awaiting_slot'] = True

    elif reason == 'ADDRESS_ISSUE':
        state['awaiting_address'] = True

    elif reason == 'COD_NOT_READY':
        state['confirm_prepaid'] = True

    elif reason == 'CUSTOMER_REFUSED':
        state['awaiting_refusal_choice'] = True

    db.execute(
        'INSERT INTO conversations(id,awb,state_json,language) VALUES(?,?,?,?)',
        (cid, awb, _json(state), language)
    )

    first = initial_message(language, reason)

    db.execute(
        'INSERT INTO messages(conversation_id,sender,text) VALUES(?,?,?)',
        (cid, 'agent', first)
    )

    db.commit()

    return cid, [{'text': first}]


def start_conversation(awb, api_key, base_url):
    if not awb or not api_key:
        raise ValueError('AWB and TMS API key are required.')

    tms = TMSClient(base_url, api_key)

    ndr = _extract_ndr(tms.get_ndr_by_awb(awb))

    if not ndr:
        raise ValueError(f'No NDR found for AWB {awb}')

    if ndr.get('awb') != awb:
        raise ValueError('TMS returned an NDR that does not match the requested AWB.')

    db = get_db()

    save_shipment(db, ndr)
    db.commit()

    return ensure_conversation(awb)


def _idempotency_key(conversation_id, action, payload):
    raw = f'{conversation_id}:{action}:{_json(payload)}'
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def _has_scheduled_reattempt(value):
    if isinstance(value, list):
        return any(_has_scheduled_reattempt(item) for item in value)

    if not isinstance(value, dict):
        return False

    label = ' '.join(
        str(value.get(k, ''))
        for k in ('event_type', 'type', 'status', 'event', 'name')
    ).lower()

    if (
        ('reattempt' in label or 'reschedule' in label)
        and not any(x in label for x in ('cancelled', 'failed', 'rejected'))
    ):
        return True

    return any(
        _has_scheduled_reattempt(v)
        for v in value.values()
        if isinstance(v, (dict, list))
    )


def execute_action(
    conversation_id,
    awb,
    action,
    api_key,
    base_url,
    retry=False
):
    if not action:
        return None

    name = action.get('action')

    if not name:
        raise ValueError('Action name is missing.')

    db = get_db()

    shipment = db.execute(
        'SELECT * FROM shipments WHERE awb=?',
        (awb,)
    ).fetchone()

    if not shipment:
        raise ValueError(f'Shipment {awb} was not found in the local database.')

    tms = TMSClient(base_url, api_key)

    # The same confirmed action gets the same idempotency key.
    # This protects against duplicate writes when retrying.
    key = _idempotency_key(
        conversation_id,
        name,
        action
    )

    if name in {'close_politely', 'no_promise'}:
        return {
            'action': name,
            'status': 'closed'
        }

    # Prevent duplicate reattempt bookings.
    if name == 'reattempt' and not retry:

        existing = db.execute(
            """
            SELECT 1 FROM shipment_events
            WHERE awb=? AND event_type='reattempt'
            LIMIT 1
            """,
            (awb,)
        ).fetchone()

        if existing:
            raise ValueError(
                'A delivery reattempt is already recorded for this shipment. '
                'Operations must review before another booking.'
            )

        shipment_state = tms.get_shipment(awb)

        if _has_scheduled_reattempt(shipment_state):
            raise ValueError(
                'TMS already shows a scheduled reattempt. '
                'Operations must review before another booking.'
            )

    # Execute the confirmed customer action.
    if name == 'opt_out':

        result = tms.opt_out(awb, key)

    elif name == 'reattempt':

        result = tms.reattempt(
            awb,
            action['date'],
            action['slot'],
            'Customer confirmed delivery reattempt',
            key
        )

    elif name == 'address_update':

        pin_result = tms.check_pincode(action['pincode'])

        serviceable = pin_result.get(
            'serviceable',
            pin_result.get(
                'deliverable',
                pin_result.get('is_serviceable')
            )
        )

        if (
            serviceable is False
            or str(pin_result.get('status', '')).lower()
            in {'unserviceable', 'not_serviceable'}
        ):
            raise ValueError(
                'This pincode is not serviceable. '
                'Please provide a different pincode.'
            )

        result = tms.update_address(
            awb,
            action['line1'],
            action['landmark'],
            shipment['city'] or '',
            action['pincode'],
            key
        )

    elif name == 'prepaid':

        if str(shipment['payment_mode'] or '').lower() == 'prepaid':
            return {
                'action': name,
                'status': 'already_completed'
            }

        result = tms.prepaid(awb, key)

    elif name == 'rto':

        result = tms.rto(
            awb,
            action.get('reason', 'Customer confirmed refusal'),
            key
        )

    else:
        raise ValueError(f'Unsupported action: {name}')

    # Record successful TMS write-back.
    db.execute(
        'INSERT INTO shipment_events(awb,event_type,details_json) VALUES(?,?,?)',
        (awb, name, _json(result))
    )

    shipment_status = {
        'reattempt': 'reattempt_scheduled',
        'address_update': 'address_updated',
        'prepaid': 'prepaid',
        'rto': 'rto_confirmed',
        'opt_out': 'opted_out'
    }.get(name, 'open')

    db.execute(
        'UPDATE shipments SET status=? WHERE awb=?',
        (shipment_status, awb)
    )

    # Keep the local payment mode synchronized after a successful write.
    if name == 'prepaid':
        db.execute(
            "UPDATE shipments SET payment_mode='prepaid' WHERE awb=?",
            (awb,)
        )

    db.commit()

    return {
        'action': name,
        'status': 'written_to_tms',
        'result': result
    }


def send_customer_message(conversation_id, text, api_key, base_url):
    db = get_db()

    conv = db.execute(
        'SELECT * FROM conversations WHERE id=?',
        (conversation_id,)
    ).fetchone()

    if not conv:
        raise ValueError('Conversation not found')

    if conv['human_takeover']:
        raise ValueError(
            'This conversation is currently assigned to a human operator.'
        )

    text = (text or '').strip()

    if not text:
        raise ValueError('Customer message cannot be empty.')

    state = json.loads(conv['state_json'])

    if state.get('opted_out'):
        raise ValueError(
            'Customer has opted out. No further messages are allowed.'
        )

    db.execute(
        'INSERT INTO messages(conversation_id,sender,text) VALUES(?,?,?)',
        (conversation_id, 'customer', text)
    )

    shipment = db.execute(
        'SELECT reason_code FROM shipments WHERE awb=?',
        (conv['awb'],)
    ).fetchone()

    if not shipment:
        raise ValueError('Shipment record not found.')

    # Retry the previously confirmed write-back instead of generating
    # a new action. The original idempotency key remains unchanged.
    affirmative_replies = (
        'yes', 'yes please', 'haan', 'han', 'haa',
        'हाँ', 'हां', 'ஆம்', 'confirm'
    )

    retrying = (
        bool(state.get('pending_writeback'))
        and text.casefold().strip(' .!') in affirmative_replies
    )

    if retrying:

        action = state['pending_writeback']
        new_state = state
        reply = 'I will retry the confirmed update safely.'

    else:

        reply, new_state, action = respond(
            text,
            state,
            conv['language'],
            shipment['reason_code']
        )

        if action and action.get('action') not in {
            'close_politely',
            'no_promise'
        }:
            new_state['pending_writeback'] = action

    db.execute(
        '''
        UPDATE conversations
        SET state_json=?, status=?, updated_at=CURRENT_TIMESTAMP
        WHERE id=?
        ''',
        (
            _json(new_state),
            new_state.get('status', conv['status']),
            conversation_id
        )
    )

    # Release the SQLite write lock before slow TMS calls.
    db.commit()

    if action:

        try:

            action_result = execute_action(
                conversation_id,
                conv['awb'],
                action,
                api_key,
                base_url,
                retry=retrying
            )

            if action_result and action_result.get('status') in {
                'written_to_tms',
                'already_completed'
            }:

                new_state.pop('pending_writeback', None)

                if action.get('action') == 'reattempt':

                    new_state['reattempt_scheduled'] = True
                    new_state['status'] = 'reattempt_scheduled'

                elif action.get('action') == 'address_update':

                    new_state['status'] = 'address_updated'

                elif action.get('action') == 'prepaid':

                    new_state['status'] = 'prepaid'

                elif action.get('action') == 'opt_out':

                    new_state['opted_out'] = True
                    new_state['status'] = 'opted_out'

                elif action.get('action') == 'rto':

                    new_state['status'] = 'rto_confirmed'

                # One full message in the customer's language.
                done = 0 if action_result.get('status') == 'written_to_tms' else 1
                reply = {
                    'en': ('Your request has been recorded successfully.', 'Your payment is already recorded as prepaid.'),
                    'hi': ('आपका अनुरोध दर्ज कर लिया गया है।', 'आपका भुगतान पहले से prepaid दर्ज है।'),
                    'hinglish': ('Aapki request record ho gayi hai.', 'Aapka payment pehle se prepaid record hai.'),
                    'ta': ('உங்கள் கோரிக்கை பதிவு செய்யப்பட்டது.', 'உங்கள் கட்டணம் ஏற்கனவே prepaid என பதிவாகியுள்ளது.')
                }.get(conv['language'], ('Your request has been recorded successfully.', 'Your payment is already recorded as prepaid.'))[done]

                if action.get('action') == 'opt_out':
                    reply = {
                        'hi': 'आपको संदेश सूची से हटा दिया गया है। अब कोई स्वचालित संदेश नहीं भेजा जाएगा।',
                        'hinglish': 'Aapko opt out kar diya gaya hai. Ab koi automated message nahi aayega.',
                        'ta': 'நீங்கள் விலக்கப்பட்டுள்ளீர்கள். இனி தானியங்கி செய்திகள் அனுப்பப்படாது.'
                    }.get(conv['language'], 'You have been opted out. We will not send further automated messages.')

            elif action_result and action_result.get('status') == 'closed':

                new_state.pop('pending_writeback', None)

                if action.get('action') == 'no_promise':
                    new_state['status'] = 'needs_human'

        except (TMSException, ValueError, KeyError) as exc:

            # Keep pending_writeback in state so a confirmed action
            # can be retried safely after the issue is investigated.
            new_state['status'] = 'writeback_failed'
            lang = conv['language']

            # A 4xx rejection will not succeed on retry, so it goes to the ops team.
            if isinstance(exc, TMSException) and not str(exc).startswith('TMS 4'):
                # Keep pending_writeback: YES retries with the same key.
                reply = {
                    'hi': 'सिस्टम अभी व्यस्त है। दोबारा कोशिश के लिए YES लिखें।',
                    'hinglish': 'System abhi busy hai. Dobara try karne ke liye YES likhein.',
                    'ta': 'கணினி இப்போது பிஸியாக உள்ளது. மீண்டும் முயற்சிக்க YES என்று பதிலளிக்கவும்.'
                }.get(lang, 'Our system is busy right now. Reply YES to try again.')
            elif 'pincode' in str(exc):
                new_state.pop('pending_writeback', None)
                new_state['awaiting_address'] = True
                new_state['status'] = 'active'
                reply = str(exc)
            else:
                new_state.pop('pending_writeback', None)
                new_state['status'] = 'needs_human'
                reply = 'Our team will check this and get back to you.'

            db.execute(
                '''
                INSERT INTO shipment_events(awb,event_type,details_json)
                VALUES(?,?,?)
                ''',
                (
                    conv['awb'],
                    'writeback_failed',
                    _json({
                        'error': str(exc),
                        'action': action.get('action')
                    })
                )
            )

        db.execute(
            '''
            UPDATE conversations
            SET state_json=?, status=?, updated_at=CURRENT_TIMESTAMP
            WHERE id=?
            ''',
            (
                _json(new_state),
                new_state.get('status', conv['status']),
                conversation_id
            )
        )

    if reply:

        db.execute(
            'INSERT INTO messages(conversation_id,sender,text) VALUES(?,?,?)',
            (conversation_id, 'agent', reply)
        )

    db.commit()

    return [{'text': reply}] if reply else []


def send_one_reminder(conversation_id, min_age_minutes=0):
    db = get_db()

    conv = db.execute(
        'SELECT * FROM conversations WHERE id=?',
        (conversation_id,)
    ).fetchone()

    if not conv or conv['reminder_sent'] or conv['human_takeover']:
        return False

    customer_count = db.execute(
        """
        SELECT COUNT(*) n FROM messages
        WHERE conversation_id=? AND sender='customer'
        """,
        (conversation_id,)
    ).fetchone()['n']

    if customer_count:
        return False

    if min_age_minutes:

        try:

            created = datetime.fromisoformat(conv['created_at'])

            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)

            now_utc = datetime.now(timezone.utc)

            elapsed_seconds = (now_utc - created).total_seconds()

            if elapsed_seconds < min_age_minutes * 60:
                return False

        except (TypeError, ValueError):
            return False

    state = json.loads(conv['state_json'])

    if state.get('opted_out'):
        return False

    reminder = reminder_message(conv['language'])

    db.execute(
        '''
        UPDATE conversations
        SET reminder_sent=1, status="needs_human",
            updated_at=CURRENT_TIMESTAMP
        WHERE id=?
        ''',
        (conversation_id,)
    )

    db.execute(
        'INSERT INTO messages(conversation_id,sender,text) VALUES(?,?,?)',
        (conversation_id, 'agent', reminder)
    )

    db.commit()

    return True


def remind_due_conversations(min_age_minutes=10):
    db = get_db()

    ids = [
        row['id']
        for row in db.execute(
            """
            SELECT id FROM conversations
            WHERE status='active'
            AND reminder_sent=0
            AND human_takeover=0
            """
        ).fetchall()
    ]

    return sum(
        1
        for cid in ids
        if send_one_reminder(cid, min_age_minutes=min_age_minutes)
    )