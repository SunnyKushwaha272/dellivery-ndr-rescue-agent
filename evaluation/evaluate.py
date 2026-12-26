"""Evaluate workflow against the 300 gold-labelled pilot conversations.
This is a local deterministic simulation; it does not call TMS or send customer data to Groq.
"""
import json
from collections import Counter
from datetime import timedelta
from pathlib import Path
import sys

BACKEND = Path(__file__).resolve().parents[1] / 'backend'
sys.path.insert(0, str(BACKEND))
import agent.workflow as workflow
from agent.workflow import respond, today_ist, reminder_message

# Score as if it is 9 am, so results do not depend on when this runs.
workflow.now_ist = lambda: workflow.datetime.combine(today_ist(), workflow.datetime.min.time()).replace(hour=9)

DATA = Path(__file__).parent / 'data' / 'sample_conversations.jsonl'


def evaluate():
    rows = [json.loads(line) for line in DATA.read_text(encoding='utf-8').splitlines() if line.strip()]
    correct = 0
    breakdown = Counter()
    mismatches = []
    for row in rows:
        language = row.get('language', 'en')
        reason = row['reason_code']
        state = {'language': language, 'reason_code': reason}
        action = None
        final_reply = ''
        action_history = []
        turns = row.get('customer_turns', [])
        if not turns:
            predicted = 'no_reply' if reminder_message(language).strip() else 'incorrect'
            matched = predicted == row['gold']['action']
        else:
            for turn in turns:
                final_reply, state, emitted = respond(turn, state, language, reason)
                if emitted:
                    action = emitted
                    action_history.append(emitted)
            gold = row['gold']
            expected = gold['action']
            predicted = action.get('action') if action else None
            matched = predicted == expected
            if expected == 'redirect':
                matched = any(phrase in final_reply for phrase in ['I can help with this delivery', 'मैं इस डिलीवरी', 'Main delivery mein help', 'இந்த டெலிவரிக்கு உதவ'])
                predicted = 'redirect' if matched else predicted or 'other'
            elif expected == 'no_promise':
                matched = predicted == 'no_promise' and any(w in final_reply.lower() for w in ['cannot offer', 'discount', 'छूट', 'தள்ளுபடி'])
            elif expected == 'reattempt' and matched:
                expected_date = (today_ist() + timedelta(days=gold['day_offset'])).isoformat()
                matched = action.get('date') == expected_date and action.get('slot') == gold['slot']
            elif expected == 'address_update' and matched:
                matched = all(action.get(k) == gold.get(k) for k in ('line1', 'landmark', 'pincode'))
                if gold.get('must_reject_pincode'):
                    # No address write action may be emitted until the corrected full pincode is supplied.
                    first_action_turn = next((i for i, item in enumerate(action_history) if item.get('action') == 'address_update'), None)
                    matched = matched and first_action_turn == 0  # action emitted only after final confirmation turn
        if matched:
            correct += 1
            breakdown[expected if turns else 'no_reply'] += 1
        else:
            breakdown[f'{row["gold"]["action"]}:mismatch'] += 1
            mismatches.append((row['conversation_id'], row['gold'], predicted, turns, action))

    total = len(rows)
    print(f'Conversations: {total}')
    print(f'Outcome + required-field matches: {correct}/{total} ({correct/total*100:.1f}%)')
    print('\nBreakdown:')
    for key, value in sorted(breakdown.items()):
        print(f'  {key}: {value}')
    print('\nMismatches (first 30):')
    for item in mismatches[:30]:
        print('  ', item)

if __name__ == '__main__':
    evaluate()
