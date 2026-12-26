from flask import Blueprint, jsonify, request
from database.db import get_db
from agent.orchestrator import save_shipment, ensure_conversation

webhook_bp = Blueprint('webhook', __name__)

@webhook_bp.post('/api/webhooks/tms')
def tms_webhook():
    payload = request.get_json(silent=True) or {}
    ndr = payload.get('data', payload)
    if isinstance(ndr, list):
        ndr = ndr[0] if ndr else {}
    if not ndr.get('awb') or not ndr.get('ndr_id'):
        return jsonify({'error': 'Expected NDR event with awb and ndr_id'}), 400
    db = get_db()
    if db.execute('SELECT 1 FROM processed_ndrs WHERE ndr_id=?', (ndr['ndr_id'],)).fetchone():
        return jsonify({'status': 'duplicate_ignored'}), 200
    save_shipment(db, ndr)
    db.execute('INSERT INTO processed_ndrs(ndr_id) VALUES(?)', (ndr['ndr_id'],))
    db.commit()
    ensure_conversation(ndr['awb'])
    return jsonify({'status': 'accepted'}), 202
