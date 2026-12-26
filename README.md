# Dellivery NDR Rescue Agent

A chat agent that contacts customers after a failed delivery, fixes the problem with them in their own language, and writes the result back to the transport management system (TMS).

## The problem

About 18% of cash-on-delivery orders fail on the first attempt: the customer is unreachable, the address is wrong, the order is refused or the cash is not ready. Each return-to-origin (RTO) costs the brand ₹150 to ₹200. A desk team calls customers by hand, reaches only about 35% of them, and often too late.

**Pilot targets (four weeks):** RTO rate from 31% to below 24%, re-attempt success above 70%, median time to resolve under 2 hours.

## How it solves it

1. A failed delivery (NDR) arrives from the TMS by webhook or polling.
2. The agent opens a chat that matches the failure reason.
3. The customer answers in English, Hindi, Hinglish or Tamil.
4. The agent repeats the outcome back and waits for a yes.
5. It writes to the TMS with an idempotency key.
6. The ops team watches the console and can take over any chat.

```mermaid
flowchart LR
  TMS[(TMS)] -->|webhook or poll| Agent[Agent orchestrator]
  Agent <--> Chat[Customer web chat]
  Agent -->|confirmed write-back| TMS
  Agent --- DB[(SQLite)]
  DB --- Console[Ops console]
  Console -->|human takeover| Chat
```

| Failure reason              | What the agent does                                               |
| --------------------------- | ----------------------------------------------------------------- |
| `CUSTOMER_NOT_REACHABLE`    | Books a new date and slot                                         |
| `ADDRESS_ISSUE`             | Collects the address and landmark, checks the pincode, updates it |
| `FUTURE_DELIVERY_REQUESTED` | Books the requested date and slot                                 |
| `CUSTOMER_REFUSED`          | Offers another attempt, or confirms the return                    |
| `COD_NOT_READY`             | Offers a switch to prepaid                                        |

## Features

- **Safe write-backs:** the same idempotency key is reused on retry, and an existing booking is not booked again.
- **Flaky TMS handling:** retries with backoff, 30 requests per minute pacing and pagination.
- **Booking rules:** today to 3 days ahead, no Sundays. Today's slots close at 12:00, 16:00 and 20:00 IST (our assumption).
- **Safety:** `STOP` opts the customer out, no refunds or discounts are promised, and identifiers are masked before any AI call.
- **One reminder**, then the chat goes to the ops team.
- **Ops console:** rescue rate, recovery funnel, failure reasons, filters, chat view, timeline and takeover.

## Tech stack

Flask and SQLite (backend), React and Vite (frontend), and Groq (optional intent classifier; the rules work without it).

## Project structure

```text
.
├── backend/
│   ├── agent/
│   │   ├── orchestrator.py    # runs a turn, writes to the TMS, sends reminders
│   │   ├── workflow.py        # conversation rules, languages, dates
│   │   ├── llm.py             # optional Groq classifier
│   │   └── safety.py          # PII masking, abuse check
│   ├── integrations/tms_client.py
│   ├── routes/
│   │   ├── chat_routes.py     # signed customer chat links
│   │   ├── ops_routes.py      # console API
│   │   ├── eval_routes.py     # automated test hooks
│   │   └── webhook_routes.py  # TMS events
│   ├── database/db.py
│   ├── tests/
│   ├── app.py, run.py         # web server
│   ├── poll_tms.py            # polling and reminders
│   ├── config.py, .env.example
│   └── requirements.txt
├── frontend/src/              # main.jsx, style.css
├── docs/                      # discovery note, client brief, kick-off transcript
└── evaluation/evaluate.py     # scores the 300 sample conversations
```

## Run it locally

You need Python 3.10+, Node.js 20+ and a TMS sandbox key (`POST /v1/sandbox/tenants` on the [sandbox](https://d2fx6o52qv8n2b.cloudfront.net)).

**1. Backend** (Windows; on macOS or Linux use `source venv/bin/activate` and `cp`)

```cmd
cd backend
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Fill in `.env`, then run `python run.py`. Check http://127.0.0.1:5000/api/health.

**2. Frontend** (second terminal)

```cmd
cd frontend
npm ci
npm run dev
```

Open http://localhost:5173.

**3. Poller** (optional, third terminal)

```cmd
cd backend
venv\Scripts\activate
python poll_tms.py
```

It imports open NDRs, starts a chat for each new one and sends due reminders. A new sandbox key has about 2,000 events, so expect a full queue.

### Try a conversation

1. Enter an AWB from your own sandbox and click **Start conversation**.
2. Click **Customer link** and open the chat.
3. For an unreachable customer, send `yes`, `tomorrow evening`, `yes` (use another day if tomorrow is Sunday).

## Configuration

| Variable                                                    | Purpose                                          |
| ----------------------------------------------------------- | ------------------------------------------------ |
| `SECRET_KEY`                                                | Signs customer chat links                        |
| `ENABLE_EVAL_HOOKS`                                         | `true` turns on `/api/eval/...`                  |
| `TMS_BASE_URL`, `TMS_API_KEY`                               | TMS access                                       |
| `DATABASE_PATH`                                             | SQLite file                                      |
| `FRONTEND_ORIGIN`                                           | Allowed browser origin, without a trailing slash |
| `GROQ_API_KEY`, `GROQ_MODEL`                                | Optional classifier                              |
| `GROQ_INPUT_COST_PER_1M_INR`, `GROQ_OUTPUT_COST_PER_1M_INR` | Cost per rescue                                  |
| `POLL_INTERVAL_SECONDS`, `REMINDER_AFTER_MINUTES`           | Poller timing                                    |
| `VITE_API_URL` (frontend)                                   | Backend URL for deployed builds                  |

## TMS notes

- **Webhook:** register `<backend URL>/api/webhooks/tms` to receive NDR events. Keep the poller running, as webhooks can be dropped.
- **Finding AWBs:** each sandbox key has its own. List open ones with
  `curl -H "Authorization: Bearer YOUR_KEY" "https://d2fx6o52qv8n2b.cloudfront.net/v1/ndr?status=open&page=1&per_page=10"`
- **Verifying a write:** check the shipment in the TMS, not only the chat reply.

## Test hooks

```http
POST /api/eval/conversations
{"awb": "...", "tms_api_key": "..."}
→ {"conversation_id": "...", "messages": [{"text": "..."}]}

POST /api/eval/conversations/{id}/messages
{"text": "..."}
→ {"messages": [{"text": "..."}]}
```

## Tests and evaluation

```cmd
cd backend
python -m pytest -q
cd ..
python evaluation\evaluate.py
```

The tests use a fake TMS and need no keys. For the evaluation, put `sample_conversations.jsonl` from the pilot pack in `evaluation/data/` (Git ignores that folder). It matched 300 of 300 with a weekday date. It uses the current date, so weekend runs score lower. The rules were developed with these samples in mind, so expect lower accuracy on unseen wording.

## Deployment

|                  | Backend                                                  | Frontend                  |
| ---------------- | -------------------------------------------------------- | ------------------------- |
| Root folder      | `backend`                                                | `frontend`                |
| Build            | `pip install -r requirements.txt gunicorn`               | `npm ci && npm run build` |
| Start or publish | `python poll_tms.py & gunicorn -w 1 --threads 8 app:app` | `dist`                    |

Keep the poller and server on one machine so they share the database, and use one web worker.

## Known limits

- The customer channel is a web chat, not real WhatsApp.
- Phrases such as "next week" are not understood.
- A name typed without an introduction may reach the AI model.
- No per-brand settings.
- The console has no login, so anyone with the link can view chats and take them over. Add authentication before real use.
- SQLite may be wiped on hosts without a persistent disk.
