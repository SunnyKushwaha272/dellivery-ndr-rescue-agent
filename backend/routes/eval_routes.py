from flask import Blueprint, current_app, jsonify, request
from agent.orchestrator import start_conversation, send_customer_message
from integrations.tms_client import TMSException

eval_bp = Blueprint('eval', __name__)
# Per-process key cache for the mandatory two-step eval contract. For restart-safe use, set TMS_API_KEY in .env.
_CONVERSATION_TMS_KEYS = {}

@eval_bp.before_request
def require_flag():
    if not current_app.config['ENABLE_EVAL_HOOKS']:
        return jsonify({'error': 'Not found'}), 404

@eval_bp.post('/api/eval/conversations')
def create_eval_conversation():
    body = request.get_json(silent=True) or {}
    awb = str(body.get('awb') or '').strip()
    api_key = str(body.get('tms_api_key') or '').strip()
    if not awb or not api_key:
        return jsonify({'error': 'awb and tms_api_key are required'}), 400
    try:
        cid, messages = start_conversation(awb, api_key, current_app.config['TMS_BASE_URL'])
        _CONVERSATION_TMS_KEYS[cid] = api_key
        return jsonify({'conversation_id': cid, 'messages': messages}), 201
    except TMSException as exc:
        return jsonify({'error': str(exc)}), 502
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400

@eval_bp.post('/api/eval/conversations/<conversation_id>/messages')
def eval_message(conversation_id):
    body = request.get_json(silent=True) or {}
    text = body.get('text')
    api_key = (body.get('tms_api_key') or _CONVERSATION_TMS_KEYS.get(conversation_id) or current_app.config.get('TMS_API_KEY') or '').strip()
    if not isinstance(text, str) or not text.strip():
        return jsonify({'error': 'text is required'}), 400
    if not api_key:
        return jsonify({'error': 'TMS API key is required for write-back'}), 400
    try:
        messages = send_customer_message(conversation_id, text, api_key, current_app.config['TMS_BASE_URL'])
        return jsonify({'messages': messages}), 200
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
