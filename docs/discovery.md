# Dellivery NDR Recovery Pilot — Discovery

## Users and workflow

**Primary users:** NDR desk agents and the Head of Last-Mile Operations. **End customer:** the recipient of a failed delivery, contacted in their preferred language through a WhatsApp-style chat channel.

**Current process:** courier records an NDR; the NDR desk works from a spreadsheet and calls customers; customers are reached too late; unresolved shipments progress toward return-to-origin (RTO).

**Pilot workflow:** ingest NDR events from the TMS webhook and poll the paginated NDR feed as a reliability fallback; create one conversation per shipment; explain the failed attempt in the customer's language; identify the reason and collect the customer's requested resolution; validate all required fields; ask for explicit confirmation; write the confirmed outcome to TMS with an idempotency key; record an event timeline; expose conversations and operational metrics to the desk; permit human takeover.

## Scope

- Handle `CUSTOMER_NOT_REACHABLE`, `ADDRESS_ISSUE`, `FUTURE_DELIVERY_REQUESTED`, `CUSTOMER_REFUSED`, and `COD_NOT_READY`.
- Support English, Hindi, Roman-script Hinglish, and Tamil.
- Offer a new delivery slot, corrected address, prepaid switch, or confirmed RTO as appropriate.
- Reattempt date window is today through three days ahead, excluding Sundays; slots are morning, afternoon, and evening.
- Validate a six-digit pincode through the TMS before address write-back.
- Send one reminder only when a customer does not reply, then route the conversation to operations.
- Honour STOP through the TMS opt-out endpoint and suppress further automated messages.
- Ops console: shipment queue, filters, conversation history, human takeover, contacted/resolved/rescued counts, rescue percentage, and time-to-resolution data foundation.

## Out of scope for this pilot

- Production WhatsApp Business onboarding or paid messaging-provider setup; the included web chat is the pilot customer channel.
- Courier dispatch optimization, refunds, discounts, free delivery promises, and payment collection itself.
- Autonomous handling of unsupported exceptions; these go to the human desk.

## Success measures

- Reach every NDR customer within 30 minutes of failed attempt.
- Four-week target: pilot-brand RTO rate below 24% (from 31%); reattempt success above 70%; median resolution under two hours.
- Track contacted, resolved, rescued, rescue percentage, time to resolve, and AI/provider cost per rescued shipment. Provider pricing must be configured from the active contract rather than guessed.

## Risks and controls

| Risk | Control |
|---|---|
| TMS is slow, rate-limited (30 requests/minute), or returns 5xx | Shared request pacing, Retry-After handling, bounded exponential retry, polling fallback |
| A write succeeds but its response is lost | Stable Idempotency-Key per conversation/action; never create a new key for a retry of the same action |
| Double-booked reattempt | Require explicit confirmation, validate date/slot, and use idempotent write |
| Invalid or unserviceable pincode | Require six digits and call TMS pincode serviceability before address write |
| Customer PII reaches external AI logs | Redact phone, email, pincode and address-like text before optional Groq intent classification; do not log raw request bodies |
| STOP is ignored | Persist opt-out state and call TMS opt-out; suppress all subsequent automated messages |
| Angry/off-topic customer | Close politely or steer back; route unresolved cases to human operators |
| Brand promise or legal risk | Never offer refund, discount, or free delivery; use only approved resolution choices |

## Open implementation dependencies

- Confirm TMS pincode response fields and address update requirements against live sandbox responses.
- Connect a production customer channel only after credentials, consent, templates, and delivery callbacks are approved.
- Configure actual AI/provider pricing to calculate cost per rescued shipment; do not infer cost from an API key or model name.

## Assumptions and known limits

- Today's slots close at 12:00 (morning), 16:00 (afternoon) and 20:00 IST (evening). To be confirmed with Operations.
- Conversation rules are deterministic. Unusual wording such as "next week" or "after 2 days" is not understood.
- Masking withholds address-like messages from the AI model; a name typed without an introduction may not be detected.
- Per-brand tone, actions and languages are not configurable in this pilot.
- SQLite and in-memory evaluation keys require a single server process.
