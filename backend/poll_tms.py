"""Polling fallback for flaky/lossy TMS webhooks. Run: python poll_tms.py"""
import time
from app import create_app
from config import Config
from database.db import get_db
from integrations.tms_client import TMSClient, TMSException
from agent.orchestrator import save_shipment, ensure_conversation, remind_due_conversations

app = create_app()


def poll_once():
    if not Config.TMS_API_KEY:
        raise RuntimeError('Set TMS_API_KEY in backend/.env before polling')
    tms = TMSClient(Config.TMS_BASE_URL, Config.TMS_API_KEY)
    rows = tms.get_ndrs(status='open', per_page=50)
    with app.app_context():
        db = get_db()
        added = 0
        for ndr in rows:
            ndr_id = ndr.get('ndr_id')
            if not ndr_id or db.execute('SELECT 1 FROM processed_ndrs WHERE ndr_id=?', (ndr_id,)).fetchone():
                continue
            save_shipment(db, ndr)
            db.execute('INSERT INTO processed_ndrs(ndr_id) VALUES(?)', (ndr_id,))
            added += 1
        db.commit()
        for ndr in rows:
            if ndr.get('awb'):
                ensure_conversation(ndr['awb'])
        remind_due_conversations(Config.REMINDER_AFTER_MINUTES)
        return added

if __name__ == '__main__':
    while True:
        try:
            count = poll_once()
            print(f'Polled TMS; imported {count} new NDR events.')
        except (TMSException, RuntimeError) as exc:
            print(f'TMS polling error: {type(exc).__name__}')
        time.sleep(Config.POLL_INTERVAL_SECONDS)
