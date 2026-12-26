"""Optional Groq intent classifier. Only redacted message text is sent externally."""
import json
import os
from agent.safety import mask_for_llm

ALLOWED = {'reschedule', 'address', 'prepaid', 'refusal', 'opt_out', 'other'}


def classify_with_groq(text):
    api_key = os.getenv('GROQ_API_KEY', '').strip()
    if not api_key:
        return 'other'
    try:
        from groq import Groq
        client = Groq(api_key=api_key)
        response = client.chat.completions.create(
            model=os.getenv('GROQ_MODEL', 'llama-3.3-70b-versatile'),
            temperature=0,
            max_tokens=40,
            messages=[
                {'role': 'system', 'content': 'Classify this delivery-support message. Return ONLY JSON: {"intent":"reschedule|address|prepaid|refusal|opt_out|other"}. Do not extract personal data.'},
                {'role': 'user', 'content': mask_for_llm(text)}
            ]
        )
        usage = getattr(response, 'usage', None)
        try:
            from flask import has_app_context
            if has_app_context() and usage:
                from database.db import get_db
                get_db().execute('INSERT INTO ai_usage(model,prompt_tokens,completion_tokens) VALUES(?,?,?)',
                                 (os.getenv('GROQ_MODEL', 'llama-3.3-70b-versatile'),
                                  int(getattr(usage, 'prompt_tokens', 0) or 0),
                                  int(getattr(usage, 'completion_tokens', 0) or 0)))
                get_db().commit()
        except Exception:
            pass
        raw = response.choices[0].message.content or '{}'
        intent = json.loads(raw).get('intent', 'other')
        return intent if intent in ALLOWED else 'other'
    except Exception:
        # Deterministic rules remain the safe fallback if Groq is unavailable.
        return 'other'
