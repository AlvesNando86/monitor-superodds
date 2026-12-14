import os, json, sqlite3, hashlib, time, html, secrets
from datetime import datetime, timezone
from typing import Optional
import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

APP_NAME = "Alerta Super Odds Cloud"
DB_PATH = os.getenv("DB_PATH", "data/alerts.db")
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_IDS = [x.strip() for x in os.getenv("TELEGRAM_CHAT_IDS", "").split(",") if x.strip()]
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "").strip()
MIN_ODD = float(os.getenv("MIN_ODD", "1.50"))
MAX_ODD = float(os.getenv("MAX_ODD", "1000"))
DEDUP_SECONDS = int(os.getenv("DEDUP_SECONDS", "21600"))

SITES = {"99play", "betarobet", "br365", "oddsturbo", "finta", "velvetspin"}

app = FastAPI(title=APP_NAME, version="1.0.0")

bearer = HTTPBearer(auto_error=False)

def check_token(cred: Optional[HTTPAuthorizationCredentials] = Depends(bearer)):
    if not WEBHOOK_SECRET:
        raise HTTPException(503, "Configure WEBHOOK_SECRET no ambiente.")
    if not cred or not secrets.compare_digest(cred.credentials.encode(), WEBHOOK_SECRET.encode()):
        raise HTTPException(401, "Não autorizado.")

def db():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE IF NOT EXISTS alerts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        site TEXT NOT NULL, event_name TEXT NOT NULL, odd REAL NOT NULL,
        event_key TEXT NOT NULL, received_at TEXT NOT NULL, payload TEXT NOT NULL,
        telegram_status TEXT NOT NULL DEFAULT 'pending'
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS dedup (
        event_key TEXT PRIMARY KEY, sent_at INTEGER NOT NULL
    )""")
    conn.commit()
    return conn

def normalize_site(site: str) -> str:
    s = site.lower().strip().replace(".com", "").replace(".io", "").replace(".win", "").replace(".fun", "")
    aliases = {"99play": "99play", "br365": "br365", "oddsturbo": "oddsturbo",
               "betarobet": "betarobet", "finta": "finta", "velvetspin": "velvetspin"}
    if s not in aliases:
        raise HTTPException(400, "Casa não reconhecida.")
    return aliases[s]

async def telegram_send(text: str):
    if not BOT_TOKEN or not CHAT_IDS:
        return False, "Telegram não configurado"
    ok_any = False
    errors = []
    async with httpx.AsyncClient(timeout=12) as client:
        for chat in CHAT_IDS:
            try:
                r = await client.post(
                    f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
                    json={"chat_id": chat, "text": text, "disable_web_page_preview": True}
                )
                data = r.json()
                if r.is_success and data.get("ok"):
                    ok_any = True
                else:
                    errors.append(data.get("description", f"HTTP {r.status_code}"))
            except Exception as e:
                errors.append(str(e))
    return ok_any, "; ".join(errors)

@app.get("/", response_class=HTMLResponse)
async def dashboard():
    conn = db()
    rows = conn.execute("SELECT * FROM alerts ORDER BY id DESC LIMIT 100").fetchall()
    total = conn.execute("SELECT COUNT(*) n FROM alerts").fetchone()["n"]
    conn.close()
    body = "".join(
        f"<tr><td>{r['received_at']}</td><td>{r['site']}</td><td>{html.escape(r['event_name'])}</td><td>{r['odd']:.2f}</td><td>{html.escape(r['telegram_status'])}</td></tr>"
        for r in rows
    )
    return f"""<!doctype html><html lang='pt-br'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>
    <title>{APP_NAME}</title><style>
    body{{font:15px Arial;background:#10151d;color:#edf2f7;margin:24px}} .card{{background:#1b2532;padding:18px;border-radius:12px;margin-bottom:16px}}
    table{{width:100%;border-collapse:collapse}}td,th{{padding:10px;border-bottom:1px solid #344255;text-align:left}}small{{color:#a9b7c8}}
    .ok{{color:#75d69a}} .warn{{color:#ffce70}} a{{color:#9cc7ff}}
    </style><h2>🔔 {APP_NAME}</h2><div class='card'><b>Total de alertas recebidos: {total}</b><br>
    <small>Este painel recebe eventos enviados por uma fonte/API autorizada. Ele não acessa nem coleta odds diretamente dos sites.</small></div>
    <div class='card'><b>Integração Telegram:</b> {'Configurada' if BOT_TOKEN and CHAT_IDS else 'Pendente de configuração'}<br>
    <b>Faixa atual:</b> {MIN_ODD:.2f} a {MAX_ODD:.2f}<br><b>Casas aceitas:</b> {', '.join(sorted(SITES))}</div>
    <div class='card'><table><thead><tr><th>Recebido em (UTC)</th><th>Casa</th><th>Evento</th><th>Odd</th><th>Telegram</th></tr></thead><tbody>{body}</tbody></table></div></html>"""

@app.get("/health")
async def health():
    return {"ok": True, "service": APP_NAME, "telegram_configured": bool(BOT_TOKEN and CHAT_IDS),
            "authorized_sources_required": True, "utc": datetime.now(timezone.utc).isoformat()}

@app.get("/api/alerts")
async def alerts(limit: int = 50):
    limit = max(1, min(limit, 200))
    conn = db()
    rows = conn.execute("SELECT id,site,event_name,odd,received_at,telegram_status FROM alerts ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.post("/webhook/{site}", dependencies=[Depends(check_token)])
async def receive(site: str, request: Request):
    site = normalize_site(site)
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(400, "JSON inválido.")
    event_name = str(data.get("event") or data.get("nome") or "").strip()[:300]
    try:
        odd = float(str(data.get("odd", "")).replace(",", "."))
    except Exception:
        raise HTTPException(400, "Campo 'odd' inválido.")
    if not event_name or odd <= 1 or odd < MIN_ODD or odd > MAX_ODD:
        return JSONResponse({"accepted": False, "reason": "Evento vazio ou odd fora da faixa configurada."}, status_code=202)

    # Chave estável evita repetir o mesmo evento/odd dentro da janela configurada.
    raw_key = f"{site}|{event_name.casefold()}|{odd:.3f}"
    event_key = hashlib.sha256(raw_key.encode()).hexdigest()
    now = int(time.time())
    conn = db()
    previous = conn.execute("SELECT sent_at FROM dedup WHERE event_key=?", (event_key,)).fetchone()
    if previous and now - previous["sent_at"] < DEDUP_SECONDS:
        conn.close()
        return {"accepted": True, "duplicate": True, "sent": False}

    received = datetime.now(timezone.utc).isoformat()
    payload = json.dumps(data, ensure_ascii=False)
    cur = conn.execute("INSERT INTO alerts(site,event_name,odd,event_key,received_at,payload,telegram_status) VALUES(?,?,?,?,?,?,?)",
                       (site,event_name,odd,event_key,received,payload,"pending"))
    conn.execute("INSERT OR REPLACE INTO dedup(event_key,sent_at) VALUES(?,?)", (event_key, now))
    conn.commit()
    alert_id = cur.lastrowid
    conn.close()

    msg = f"🔔 SUPER ODD | {site.upper()}\n{event_name}\nOdd: {odd:.2f}\nRecebido: {received}"
    sent, err = await telegram_send(msg)
    conn = db()
    conn.execute("UPDATE alerts SET telegram_status=? WHERE id=?", ("enviado" if sent else f"falha: {err[:160]}", alert_id))
    if not sent:
        conn.execute("DELETE FROM dedup WHERE event_key=?", (event_key,))
    conn.commit()
    conn.close()
    return {"accepted": True, "id": alert_id, "telegram_sent": sent, "detail": err if not sent else "ok"}

@app.post("/api/test-telegram", dependencies=[Depends(check_token)])
async def test_telegram():
    ok, err = await telegram_send("✅ Teste do Alerta Super Odds Cloud: integração recebendo mensagens.")
    if not ok:
        raise HTTPException(502, err)
    return {"sent": True}
