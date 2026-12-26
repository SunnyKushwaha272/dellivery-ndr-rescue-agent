"""Customer chat. Each link is signed, so it cannot be guessed."""
import hashlib
import hmac
from flask import Blueprint, abort, current_app, jsonify, request
from agent.orchestrator import send_customer_message
from database.db import get_db
from routes.eval_routes import _CONVERSATION_TMS_KEYS

chat_bp = Blueprint('chat', __name__)


def make_token(conversation_id):
    secret = current_app.config['SECRET_KEY']
    if secret == 'dev-only-change-me':
        abort(503, 'Set SECRET_KEY on the server.')
    sig = hmac.new(secret.encode(), str(conversation_id).encode(), hashlib.sha256).hexdigest()[:32]
    return f'{conversation_id}.{sig}'


def load(token):
    cid = token.rsplit('.', 1)[0]
    if not hmac.compare_digest(token.encode(), make_token(cid).encode()):
        abort(404)
    row = get_db().execute('SELECT human_takeover FROM conversations WHERE id=?', (cid,)).fetchone()
    if not row:
        abort(404)
    return cid, row['human_takeover']


@chat_bp.get('/api/chat/<token>')
def history(token):
    cid, _ = load(token)
    rows = get_db().execute('SELECT sender, text FROM messages WHERE conversation_id=? ORDER BY id', (cid,))
    return jsonify({'messages': [dict(r) for r in rows]})


@chat_bp.post('/api/chat/<token>')
def send(token):
    cid, human = load(token)
    text = str((request.get_json(silent=True) or {}).get('text') or '').strip()[:1000]
    if not text:
        return jsonify({'error': 'Enter a message.'}), 400
    if human:
        db = get_db()
        db.execute("INSERT INTO messages(conversation_id,sender,text) VALUES(?,'customer',?)", (cid, text))
        db.commit()
    else:
        key = _CONVERSATION_TMS_KEYS.get(cid) or current_app.config['TMS_API_KEY']
        try:
            send_customer_message(cid, text, key, current_app.config['TMS_BASE_URL'])
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400
    return jsonify({'status': 'sent'})
