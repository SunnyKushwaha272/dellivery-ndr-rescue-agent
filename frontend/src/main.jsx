import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";

const API = import.meta.env.VITE_API_URL || "http://127.0.0.1:5000";
const REASONS = [
  "CUSTOMER_NOT_REACHABLE",
  "ADDRESS_ISSUE",
  "FUTURE_DELIVERY_REQUESTED",
  "CUSTOMER_REFUSED",
  "COD_NOT_READY",
];
const nice = (v) => (v || "not started").replaceAll("_", " ").toLowerCase();

async function api(path, body, method = body ? "POST" : "GET") {
  const r = await fetch(API + path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body && JSON.stringify(body),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `Request failed (${r.status})`);
  return data;
}

function App() {
  const [m, setM] = useState({});
  const [rows, setRows] = useState([]);
  const [reason, setReason] = useState("");
  const [search, setSearch] = useState("");
  const [cid, setCid] = useState("");
  const [detail, setDetail] = useState(null);
  const [text, setText] = useState("");
  const [awb, setAwb] = useState("");
  const [link, setLink] = useState("");
  useEffect(() => setLink(""), [cid]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function load(id = cid) {
    const [o, s] = await Promise.all([
      api("/api/ops/overview"),
      api("/api/ops/shipments"),
    ]);
    setM(o);
    setRows(s.data);
    if (!id) return;
    const d = await api(`/api/ops/conversations/${id}`);
    d.events = (
      await api(`/api/ops/shipments/${d.conversation.awb}/timeline`)
    ).events;
    setDetail(d);
  }
  useEffect(() => {
    const tick = () => load().catch(() => {});
    tick();
    const t = setInterval(tick, 5000);
    return () => clearInterval(t);
  }, [cid]);

  async function run(fn) {
    setBusy(true);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError(e.message);
    }
    setBusy(false);
  }
  const start = (e) => {
    e.preventDefault();
    run(async () => {
      const d = await api("/api/ops/start", { awb });
      setDetail(null);
      setCid(d.conversation_id);
      await load(d.conversation_id);
    });
  };
  const human = !!detail?.conversation.human_takeover;
  const send = (e) => {
    e.preventDefault();
    run(async () => {
      await api(`/api/ops/conversations/${cid}/reply`, { text });
      setText("");
      await load();
    });
  };
  const action = (name) =>
    run(async () => {
      await api(`/api/ops/conversations/${cid}/${name}`, null, "POST");
      await load();
    });

  const shown = rows.filter(
    (s) =>
      (!reason || s.reason_code === reason) &&
      s.awb.toLowerCase().includes(search.toLowerCase()),
  );
  const rate = Number(m.rescued_percent) || 0;
  const funnel = [
    ["In queue", rows.length],
    ["Contacted", m.contacted || 0],
    ["Resolved", m.resolved || 0],
    ["Rescued", m.rescued || 0],
  ];
  const top = Math.max(1, ...funnel.map((x) => x[1]));
  const reasons = REASONS.map((r) => [
    r,
    rows.filter((x) => x.reason_code === r).length,
  ]);
  const most = Math.max(1, ...reasons.map((x) => x[1]));

  return (
    <main>
      <header>
        <div>
          <h1>Dellivery Recovery Desk</h1>
          <p>Turning failed deliveries into completed ones</p>
        </div>
        <span className="live">Refreshes every 5 s</span>
      </header>
      <div className="insights">
        <article className="hero">
          <div
            className="ring"
            style={{ "--p": rate }}
            role="img"
            aria-label={`Rescue rate ${rate}%`}
          >
            <b>{rate}%</b>
            <small>rescued</small>
          </div>
          <dl>
            <dt>Median time to resolve</dt>
            <dd>
              {m.median_time_to_resolve_minutes != null
                ? `${m.median_time_to_resolve_minutes} min`
                : "–"}
            </dd>
            <dt>AI cost per rescue</dt>
            <dd>
              {m.ai_cost_per_rescued_inr != null
                ? `₹${m.ai_cost_per_rescued_inr}`
                : "–"}
            </dd>
          </dl>
        </article>
        <article>
          <h2>Recovery funnel</h2>
          {funnel.map(([l, v], i) => (
            <div className="row" key={l}>
              <span>{l}</span>
              <i>
                <u
                  className={`s${i}`}
                  style={{ width: `${(v / top) * 100}%` }}
                />
              </i>
              <b>{v}</b>
            </div>
          ))}
        </article>
        <article>
          <h2>Why deliveries fail</h2>
          {reasons.map(([r, v]) => (
            <button
              className={`row ${reason === r ? "on" : ""}`}
              key={r}
              aria-pressed={reason === r}
              onClick={() => setReason(reason === r ? "" : r)}
            >
              <span>{nice(r)}</span>
              <i>
                <u style={{ width: `${(v / most) * 100}%` }} />
              </i>
              <b>{v}</b>
            </button>
          ))}
        </article>
      </div>
      {error && (
        <p className="error" role="alert">
          {error} <button onClick={() => setError("")}>Dismiss</button>
        </p>
      )}
      <div className="desk">
        <aside>
          <form onSubmit={start}>
            <input
              aria-label="Shipment AWB"
              placeholder="Shipment AWB"
              value={awb}
              onChange={(e) => setAwb(e.target.value)}
              required
            />
            <button disabled={busy}>Start conversation</button>
          </form>
          <input
            aria-label="Search AWB"
            placeholder="Search AWB"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <select
            aria-label="Failure reason"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          >
            <option value="">All failure reasons</option>
            {REASONS.map((r) => (
              <option key={r} value={r}>
                {nice(r)}
              </option>
            ))}
          </select>
          <ul className="queue">
            {shown.map((s) => (
              <li key={s.awb}>
                <button
                  className={s.conversation_id === cid ? "on" : ""}
                  disabled={!s.conversation_id}
                  onClick={() => {
                    setDetail(null);
                    setCid(s.conversation_id);
                  }}
                >
                  <b>{s.awb}</b>
                  <span className={`tag ${s.conversation_status}`}>
                    {nice(s.conversation_status)}
                  </span>
                  <small>
                    {nice(s.reason_code)}, {s.city}
                  </small>
                </button>
              </li>
            ))}
          </ul>
          {!shown.length && (
            <p className="empty">
              No shipments match. Start a conversation or run the TMS poller.
            </p>
          )}
        </aside>
        <section className="chat">
          {detail ? (
            <>
              <div className="bar">
                <b>{detail.conversation.awb}</b>
                <button
                  onClick={() =>
                    run(async () => {
                      const { token } = await api(
                        `/api/ops/conversations/${cid}/link`,
                      );
                      setLink(`${location.origin}/?chat=${token}`);
                    })
                  }
                >
                  Customer link
                </button>
                <button
                  disabled={busy}
                  onClick={() => action(human ? "release" : "takeover")}
                >
                  {human ? "Return to agent" : "Take over"}
                </button>
                <button
                  disabled={busy || human}
                  onClick={() => action("reminder")}
                >
                  Send reminder
                </button>
              </div>
              {link && (
                <a href={link} target="_blank" rel="noreferrer">
                  Open customer chat (copy this link for the phone)
                </a>
              )}
              <div className="log">
                {detail.messages.map((x, i) => (
                  <p key={i} className={x.sender}>
                    <small>{x.sender}</small>
                    {x.text}
                  </p>
                ))}
              </div>
              <form onSubmit={send}>
                <input
                  aria-label="Message"
                  disabled={!human}
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  placeholder={
                    human ? "Reply as operator" : "Take over to reply"
                  }
                />
                <button disabled={busy || !text.trim()}>
                  {busy ? "Sending" : "Send"}
                </button>
              </form>
            </>
          ) : (
            <p className="empty">Choose a shipment to see its conversation.</p>
          )}
        </section>
        <aside>
          <h2>Timeline</h2>
          {detail?.events.length ? (
            <ol>
              {detail.events.map((e, i) => (
                <li key={i} className={e.event_type}>
                  <b>{nice(e.event_type)}</b>
                  <small>{e.created_at} UTC</small>
                </li>
              ))}
            </ol>
          ) : (
            <p className="empty">No events yet.</p>
          )}
        </aside>
      </div>
    </main>
  );
}

function Chat({ token }) {
  const [list, setList] = useState([]);
  const [text, setText] = useState("");
  const [note, setNote] = useState("");
  const load = () =>
    api(`/api/chat/${token}`)
      .then((d) => setList(d.messages))
      .catch((e) => setNote(e.message));
  useEffect(() => {
    load();
    const t = setInterval(load, 4000);
    return () => clearInterval(t);
  }, []);
  const send = async (e) => {
    e.preventDefault();
    setNote("Sending");
    try {
      await api(`/api/chat/${token}`, { text });
      setText("");
      setNote("");
      await load();
    } catch (err) {
      setNote(err.message);
    }
  };
  return (
    <main className="phone chat">
      <header>
        <h1>Dellivery support</h1>
      </header>
      <div className="log">
        {list.map((x, i) => (
          <p key={i} className={x.sender}>
            {x.text}
          </p>
        ))}
      </div>
      {note && <small role="status">{note}</small>}
      <form onSubmit={send}>
        <input
          aria-label="Message"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Type a message"
        />
        <button disabled={note === "Sending" || !text.trim()}>Send</button>
      </form>
    </main>
  );
}

const token = new URLSearchParams(location.search).get("chat");
createRoot(document.getElementById("root")).render(
  token ? <Chat token={token} /> : <App />,
);
