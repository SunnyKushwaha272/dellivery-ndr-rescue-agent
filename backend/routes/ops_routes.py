import hmac
from flask import current_app
from agent.orchestrator import start_conversation
from integrations.tms_client import TMSException
from routes.chat_routes import make_token
import json
from datetime import datetime
from statistics import median
from flask import Blueprint, jsonify, request, current_app
from database.db import get_db
from agent.orchestrator import send_one_reminder

ops_bp = Blueprint('ops', __name__)

@ops_bp.get('/api/ops/overview')
def overview():
    db = get_db()
    total = db.execute('SELECT COUNT(*) n FROM conversations').fetchone()['n']
    resolved = db.execute("SELECT COUNT(*) n FROM conversations WHERE status IN ('reattempt_scheduled','rto_confirmed','prepaid','address_updated','opted_out')").fetchone()['n']
    rescued = db.execute("SELECT COUNT(DISTINCT awb) n FROM shipment_events WHERE event_type IN ('reattempt','address_update','prepaid')").fetchone()['n']
    contacted = db.execute("SELECT COUNT(DISTINCT conversation_id) n FROM messages WHERE sender='agent'").fetchone()['n']
    rescue_rate = round(rescued / total * 100, 1) if total else 0
    resolved_rows = db.execute("SELECT created_at, updated_at FROM conversations WHERE status IN ('reattempt_scheduled','rto_confirmed','prepaid','address_updated','opted_out')").fetchall()
    durations = []
    for row in resolved_rows:
        try:
            start = datetime.fromisoformat(row['created_at'])
            end = datetime.fromisoformat(row['updated_at'])
            durations.append(max(0.0, (end - start).total_seconds() / 60))
        except (TypeError, ValueError):
            pass
    median_minutes = round(median(durations), 1) if durations else None
    input_rate = current_app.config.get('GROQ_INPUT_COST_PER_1M_INR')
    output_rate = current_app.config.get('GROQ_OUTPUT_COST_PER_1M_INR')
    ai_cost = cost_per_rescued = None
    if input_rate not in (None, '') and output_rate not in (None, ''):
        try:
            usage = db.execute('SELECT COALESCE(SUM(prompt_tokens),0) p, COALESCE(SUM(completion_tokens),0) c FROM ai_usage').fetchone()
            ai_cost = round((usage['p'] * float(input_rate) + usage['c'] * float(output_rate)) / 1_000_000, 4)
            cost_per_rescued = round(ai_cost / rescued, 4) if rescued else None
        except (TypeError, ValueError):
            ai_cost = cost_per_rescued = None
    return jsonify({'contacted': contacted, 'resolved': resolved, 'rescued': rescued,
                    'rescued_percent': rescue_rate, 'median_time_to_resolve_minutes': median_minutes,
                    'ai_cost_inr': ai_cost, 'ai_cost_per_rescued_inr': cost_per_rescued,
                    'total_conversations': total})

@ops_bp.get('/api/ops/shipments')
def shipments():
    db = get_db()
    status = request.args.get('status')
    reason = request.args.get('reason_code')
    query = '''SELECT s.*, c.id conversation_id,c.status conversation_status,c.human_takeover
               FROM shipments s LEFT JOIN conversations c ON c.awb=s.awb WHERE 1=1'''
    args = []
    if status:
        query += ' AND s.status=?'; args.append(status)
    if reason:
        query += ' AND s.reason_code=?'; args.append(reason)
    query += ' ORDER BY s.last_seen DESC LIMIT 500'
    rows = [dict(r) for r in db.execute(query, args).fetchall()]
    for row in rows:
        row['address_json'] = json.loads(row['address_json'] or '{}')
        row.pop('raw_json', None)
    return jsonify({'data': rows})

@ops_bp.get('/api/ops/conversations/<conversation_id>')
def conversation_detail(conversation_id):
    db = get_db()
    conv = db.execute('SELECT * FROM conversations WHERE id=?', (conversation_id,)).fetchone()
    if not conv:
        return jsonify({'error': 'Conversation not found'}), 404
    messages = [dict(x) for x in db.execute('SELECT sender,text,created_at FROM messages WHERE conversation_id=? ORDER BY id', (conversation_id,)).fetchall()]
    return jsonify({'conversation': dict(conv), 'messages': messages})


@ops_bp.get('/api/ops/shipments/<awb>/timeline')
def shipment_timeline(awb):
    db = get_db()
    shipment = db.execute('SELECT awb,status,reason_code FROM shipments WHERE awb=?', (awb,)).fetchone()
    if not shipment:
        return jsonify({'error': 'Shipment not found'}), 404
    events = [dict(row) for row in db.execute('SELECT event_type,details_json,created_at FROM shipment_events WHERE awb=? ORDER BY id', (awb,)).fetchall()]
    # Add every chat message, without its text, so the timeline is complete.
    events += [dict(row) for row in db.execute(
        "SELECT m.sender || '_message' AS event_type, '{}' AS details_json, m.created_at FROM messages m "
        "JOIN conversations c ON c.id=m.conversation_id WHERE c.awb=? ORDER BY m.id", (awb,)).fetchall()]
    events.sort(key=lambda e: e['created_at'])
    for event in events:
        event['details'] = json.loads(event.pop('details_json') or '{}')
    return jsonify({'shipment': dict(shipment), 'events': events})

@ops_bp.post('/api/ops/conversations/<conversation_id>/takeover')
def takeover(conversation_id):
    db = get_db()
    cur = db.execute('UPDATE conversations SET human_takeover=1,status="human_takeover",updated_at=CURRENT_TIMESTAMP WHERE id=?', (conversation_id,))
    db.commit()
    if not cur.rowcount:
        return jsonify({'error': 'Conversation not found'}), 404
    return jsonify({'status': 'human_takeover'})

@ops_bp.post('/api/ops/conversations/<conversation_id>/release')
def release(conversation_id):
    db = get_db()
    cur = db.execute('UPDATE conversations SET human_takeover=0,status="active",updated_at=CURRENT_TIMESTAMP WHERE id=?', (conversation_id,))
    db.commit()
    if not cur.rowcount:
        return jsonify({'error': 'Conversation not found'}), 404
    return jsonify({'status': 'released'})

@ops_bp.post('/api/ops/conversations/<conversation_id>/reminder')
def reminder(conversation_id):
    return jsonify({'sent': send_one_reminder(conversation_id)})

@ops_bp.post('/api/ops/conversations/<conversation_id>/reply')
def operator_reply(conversation_id):
    text = str((request.get_json(silent=True) or {}).get('text') or '').strip()
    db = get_db()
    conv = db.execute('SELECT human_takeover,status FROM conversations WHERE id=?', (conversation_id,)).fetchone()
    if not text or not conv or not conv['human_takeover']:
        return jsonify({'error': 'Take over the conversation and enter a message first.'}), 400
    db.execute("INSERT INTO messages(conversation_id,sender,text) VALUES(?,'operator',?)", (conversation_id, text))
    db.commit()
    return jsonify({'status': 'sent'})

@ops_bp.before_request
def require_password():
    password = current_app.config['CONSOLE_PASSWORD']
    given = request.headers.get('X-Console-Password', '')
    if request.method != 'OPTIONS' and not (password and hmac.compare_digest(given.encode(), password.encode())):
        return jsonify({'error': 'Wrong or missing console password.'}), 401


@ops_bp.post('/api/ops/start')
def start_chat():
    awb = str((request.get_json(silent=True) or {}).get('awb') or '').strip()
    key = current_app.config['TMS_API_KEY']
    if not awb or not key:
        return jsonify({'error': 'Enter an AWB and set TMS_API_KEY on the server.'}), 400
    try:
        cid, _ = start_conversation(awb, key, current_app.config['TMS_BASE_URL'])
    except TMSException as exc:
        return jsonify({'error': str(exc)}), 502
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    return jsonify({'conversation_id': cid}), 201


@ops_bp.get('/api/ops/conversations/<conversation_id>/link')
def chat_link(conversation_id):
    return jsonify({'token': make_token(conversation_id)})


@ops_bp.after_request
def log_handover(response):
    name = request.path.rsplit('/', 1)[-1]
    if request.method == 'POST' and name in ('takeover', 'release') and response.status_code == 200:
        db = get_db()
        db.execute("INSERT INTO shipment_events(awb,event_type,details_json) "
                   "SELECT awb,?,'{}' FROM conversations WHERE id=?", (name, request.view_args['conversation_id']))
        db.commit()
    return response
