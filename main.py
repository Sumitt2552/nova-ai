#!/usr/bin/env python3
"""NOVA AI - Telegram AI assistant powered by Google Gemini.
Env: TELEGRAM_BOT_TOKEN, GEMINI_API_KEY (or Muse custom.gemini surrogate).
Features: AI chat with context, per-user memory (SQLite), image/document/voice
understanding via Gemini multimodal, web-search grounding, utility commands
(price/news/trend/weather/calc/convert), inline menu, rate limiting, admin stats.
"""
import os, json, sqlite3, base64, time, random, re, threading, struct
import urllib.request, urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0") or 0)
API = f"https://api.telegram.org/bot{TOKEN}"
IST = timezone(timedelta(hours=5, minutes=30))
DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nova.db")

db = sqlite3.connect(DB, check_same_thread=False)
db.executescript("""
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT, lang TEXT DEFAULT 'auto', msgs INTEGER DEFAULT 0, first_seen TEXT);
CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, role TEXT, text TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS memory(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, fact TEXT, ts REAL);
""")
db.commit()

SYSTEM = ("You are NOVA AI, a smart friendly personal assistant created for Sumit. "
          "Reply in the user's language: Hindi, English or Hinglish as they write. "
          "Be helpful, clear and natural. Use saved memories about the user when relevant. "
          "Never claim you searched the web unless search results are provided.")

WELCOME = ("✨ *Welcome to NOVA AI* ✨\n"
           "━━━━━━━━━━━━━━━\n"
           "🤖 Your Personal AI Assistant\n"
           "⚡ Powered by Google Gemini\n"
           "━━━━━━━━━━━━━━━\n\n"
           "🧠 Smart Chat  •  📸 Photo Samajh\n"
           "📄 Document  •  🎙️ Voice\n"
           "💻 Coding  •  🌐 Research\n"
           "💰 Crypto  •  📰 Khabar\n\n"
           "👇 Neeche button dabao ya kuch bhi likho\n"
           "Hindi • English • Hinglish — sab chalega!")
BANNER = "https://raw.githubusercontent.com/Sumitt2552/nova-ai/main/banner.jpg"

MENU = {"inline_keyboard": [
    [{"text": "💰 Crypto Price", "callback_data": "/price"}, {"text": "📰 News", "callback_data": "/news"}],
    [{"text": "🔥 Trending", "callback_data": "/trend"}, {"text": "☀️ Briefing", "callback_data": "/briefing"}],
    [{"text": "🎮 Quiz", "callback_data": "/quiz"}, {"text": "😂 Joke", "callback_data": "/joke"}],
    [{"text": "🧠 My Memory", "callback_data": "/memory"}, {"text": "❓ Help", "callback_data": "/help"}],
]}

HELP = """NOVA AI commands:
Bas kuch bhi likho, AI jawab dega. Photo, document ya voice bhi bhej sakte ho.
/new - nayi baat-cheet shuru
/clear - history saaf
/memory - yaad ki hui baatein
/forget - saari memory bhula do
/remember <baat> - kuch yaad rakho
/research <sawal> - internet search ke saath jawab
/summarize <text> - chhota summary
/price /btc /eth /fear - crypto
/news /trend /article - khabar aur trending
/weather Delhi /calc 500*12 /convert 100
/joke /shayari /quote /time /usage /about
/imagine <photo ka varnan> - AI photo banao
/say <text> - awaaz mein suno
/remind 10m <kaam> - reminder
/mode dost|teacher|coder|shayar - baat ka style
/quiz - quiz khelo
/briefing - aaj ki briefing
/story <vishay> /poem <vishay> - kahani/kavita
/translate <text> - anuvaad
/code <sawal> /study <vishay> /email <baat>
/fact /riddle /gyan /menu"""

# ---------- Telegram ----------
def call(method, **params):
    data = urllib.parse.urlencode({k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in params.items()}).encode()
    req = urllib.request.Request(f"{API}/{method}", data=data)
    with urllib.request.urlopen(req, timeout=45) as r:
        return json.loads(r.read())

def send(chat_id, text, menu=False):
    for i in range(0, max(len(text), 1), 3800):
        kw = {"chat_id": chat_id, "text": text[i:i+3800] or "…"}
        if menu and i == 0:
            kw["reply_markup"] = MENU
        call("sendMessage", **kw)

def typing(chat_id):
    try:
        call("sendChatAction", chat_id=chat_id, action="typing")
    except Exception:
        pass

def download(file_id):
    info = call("getFile", file_id=file_id)["result"]
    url = f"https://api.telegram.org/file/bot{TOKEN}/{info['file_path']}"
    with urllib.request.urlopen(url, timeout=60) as r:
        return r.read(), info["file_path"]

# ---------- Gemini ----------
def gemini(parts, system=SYSTEM, search=False):
    body = {"system_instruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": parts}]}
    if search:
        body["tools"] = [{"google_search": {}}]
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    if GEMINI_KEY:
        req.add_header("x-goog-api-key", GEMINI_KEY)
    else:
        import sys
        sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
        from dynamic_credentials import add_surrogate_to_request
        add_surrogate_to_request(req, "custom.gemini",
                                 allowed_hosts=["generativelanguage.googleapis.com"])
    with urllib.request.urlopen(req, timeout=120) as r:
        d = json.loads(r.read())
    cand = d["candidates"][0]
    text = "".join(p.get("text", "") for p in cand["content"]["parts"])
    sources = []
    for ch in cand.get("groundingMetadata", {}).get("groundingChunks", []):
        web = ch.get("web", {})
        if web.get("uri"):
            sources.append(web["uri"])
    if sources:
        text += "\n\nSources:\n" + "\n".join(dict.fromkeys(sources))
    return text.strip() or "Kuch jawab nahi mila, phir try karo."

def memories(user_id):
    rows = db.execute("SELECT fact FROM memory WHERE user_id=? ORDER BY id DESC LIMIT 20", (user_id,)).fetchall()
    return [r[0] for r in rows]

def ai_reply(user_id, text, search=False):
    hist = db.execute("SELECT role,text FROM history WHERE user_id=? ORDER BY id DESC LIMIT 16", (user_id,)).fetchall()[::-1]
    ctx = "\n".join(f"{r}: {t}" for r, t in hist)
    mem = memories(user_id)
    prompt = ""
    if mem:
        prompt += "Saved memories about this user:\n- " + "\n- ".join(mem) + "\n\n"
    if ctx:
        prompt += "Conversation so far:\n" + ctx + "\n\n"
    prompt += "User: " + text
    answer = gemini([{"text": prompt}], system=SYSTEM + " " + MODES.get(user_mode.get(user_id, "normal"), ""), search=search)
    db.execute("INSERT INTO history(user_id,role,text,ts) VALUES(?,?,?,?)", (user_id, "user", text[:2000], time.time()))
    db.execute("INSERT INTO history(user_id,role,text,ts) VALUES(?,?,?,?)", (user_id, "nova", answer[:2000], time.time()))
    db.commit()
    # auto-memory: "mera naam X hai / mujhe Y pasand hai" type facts
    m = re.search(r"(mera naam|my name is|mujhe .{2,40} pasand|i like .{2,40})", text, re.I)
    if m:
        db.execute("INSERT INTO memory(user_id,fact,ts) VALUES(?,?,?)", (user_id, text[:200], time.time()))
        db.commit()
    return answer


# ---------- Advanced: image generation, voice, reminders, modes ----------
MODES = {
    "dost": "Talk like a close desi friend, Hinglish, funny and warm.",
    "teacher": "Explain like a patient teacher with simple examples, step by step.",
    "coder": "Answer like a senior software engineer: code first, short explanation, best practices.",
    "shayar": "Reply in beautiful Hindi/Urdu shayari style where fitting.",
    "normal": "",
}
user_mode = {}

def gemini_raw(model, parts, extra_body=None):
    body = {"contents": [{"role": "user", "parts": parts}]}
    if extra_body:
        body.update(extra_body)
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    if GEMINI_KEY:
        req.add_header("x-goog-api-key", GEMINI_KEY)
    else:
        import sys
        sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
        from dynamic_credentials import add_surrogate_to_request
        add_surrogate_to_request(req, "custom.gemini",
                                 allowed_hosts=["generativelanguage.googleapis.com"])
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read())

def imagine(chat_id, prompt):
    if not prompt:
        send(chat_id, "/imagine ke baad batao kaisi photo banani hai. Jaise: /imagine pahadon par sunset, ek chhota ghar")
        return
    call("sendChatAction", chat_id=chat_id, action="upload_photo")
    try:
        d = gemini_raw("gemini-3.1-flash-image", [{"text": prompt}])
    except Exception:
        send(chat_id, "Photo banana abhi free quota mein nahi ho pa raha. Gemini ka paid plan lagega iske liye. Baaki sab feature free chal rahe hain.")
        return
    for part in d["candidates"][0]["content"]["parts"]:
        inline = part.get("inlineData") or part.get("inline_data")
        if inline:
            img = base64.b64decode(inline["data"])
            boundary = "----nova" + str(int(time.time()))
            body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{chat_id}\r\n"
                    f"--{boundary}\r\nContent-Disposition: form-data; name=\"caption\"\r\n\r\n{prompt[:900]}\r\n"
                    f"--{boundary}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"nova.png\"\r\n"
                    f"Content-Type: image/png\r\n\r\n").encode() + img + f"\r\n--{boundary}--\r\n".encode()
            req = urllib.request.Request(f"{API}/sendPhoto", data=body,
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
            with urllib.request.urlopen(req, timeout=120) as r:
                r.read()
            return
    send(chat_id, "Photo nahi ban payi, dusre shabdon mein try karo.")

def say(chat_id, text):
    if not text:
        send(chat_id, "/say ke baad woh likho jo sunna hai.")
        return
    call("sendChatAction", chat_id=chat_id, action="record_voice")
    d = gemini_raw("gemini-2.5-flash-preview-tts", [{"text": text}],
                   {"generationConfig": {"responseModalities": ["AUDIO"],
                    "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": "Kore"}}}}})
    part = d["candidates"][0]["content"]["parts"][0]
    inline = part.get("inlineData") or part.get("inline_data")
    pcm = base64.b64decode(inline["data"])
    # wrap raw PCM (24kHz 16-bit mono) in WAV
    wav = b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 24000, 48000, 2, 16) + b"data" + struct.pack("<I", len(pcm)) + pcm
    boundary = "----nova" + str(int(time.time()))
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{chat_id}\r\n"
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"audio\"; filename=\"nova.wav\"\r\n"
            f"Content-Type: audio/wav\r\n\r\n").encode() + wav + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(f"{API}/sendAudio", data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=120) as r:
        r.read()

def remind(chat_id, arg):
    m = re.match(r"(\d+)\s*(m|min|h|ghante)?\s+(.+)", arg.strip(), re.I)
    if not m:
        send(chat_id, "Aise likho: /remind 10m chai peeni hai   (10m = 10 minute, 2h = 2 ghante)")
        return
    n = int(m.group(1)); unit = (m.group(2) or "m").lower(); what = m.group(3)
    secs = n * 3600 if unit.startswith(("h", "g")) else n * 60
    def fire():
        time.sleep(secs)
        try:
            send(chat_id, f"⏰ Reminder: {what}")
        except Exception:
            pass
    threading.Thread(target=fire, daemon=True).start()
    send(chat_id, f"Thik hai, {n}{' ghante' if secs >= 3600 else ' minute'} mein yaad dila dunga: {what}")

# ---------- Utilities ----------
def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()

def get_json(url):
    return json.loads(get(url))

def rss(url, n=5):
    root = ET.fromstring(get(url))
    out = []
    for item in root.iter("item"):
        t, link = item.findtext("title") or "", item.findtext("link") or ""
        if t:
            out.append(f"- {t}\n{link}")
        if len(out) >= n:
            break
    return out

def price(coins=("bitcoin", "ethereum", "solana", "binancecoin", "ripple", "dogecoin")):
    d = get_json("https://api.coingecko.com/api/v3/simple/price?ids=" + ",".join(coins) +
                 "&vs_currencies=usd,inr&include_24hr_change=true")
    lines = ["Crypto Price (live):"]
    for c in coins:
        if c in d:
            v = d[c]
            lines.append(f"{c.title()}: ${v['usd']:,.2f} | Rs {v['inr']:,.0f} | 24h {v['usd_24h_change']:+.1f}%")
    return "\n".join(lines)

JOKES = ["Pappu doctor ke paas: Doctor sahab, mujhe bhoolne ki bimari hai. Doctor: Kab se hai? Pappu: Kya kab se hai?",
         "Biwi: Doctor ne aaram ke liye Switzerland ya Paris jaane ko kaha hai. Pati: Dusre doctor ke paas chalte hain."]
SHAYARI = ["Hazaaron khwahishen aisi ki har khwahish pe dam nikle,\nBahut nikle mere armaan lekin phir bhi kam nikle."]
QUOTES = ["Sapne woh nahi jo neend mein aayein, sapne woh hain jo neend na aane dein. - Dr. APJ Abdul Kalam"]

last_msg = {}

def handle(msg):
    chat_id = msg["chat"]["id"]
    user = msg.get("from", {})
    uid = user.get("id", chat_id)
    now = time.time()
    if now - last_msg.get(uid, 0) < 1.0:
        return
    last_msg[uid] = now
    db.execute("INSERT OR IGNORE INTO users(id,name,first_seen) VALUES(?,?,?)",
               (uid, user.get("first_name", ""), datetime.now(IST).isoformat()))
    db.execute("UPDATE users SET msgs=msgs+1 WHERE id=?", (uid,))
    db.commit()
    text = (msg.get("text") or msg.get("caption") or "").strip()
    cmd, _, arg = text.partition(" ")
    cmd = cmd.lower().split("@")[0]
    try:
        # media: photo / document / voice / video -> Gemini multimodal
        media = None
        if msg.get("photo"):
            media = (msg["photo"][-1]["file_id"], "image/jpeg")
        elif msg.get("voice"):
            media = (msg["voice"]["file_id"], "audio/ogg")
        elif msg.get("audio"):
            media = (msg["audio"]["file_id"], msg["audio"].get("mime_type", "audio/mpeg"))
        elif msg.get("video"):
            media = (msg["video"]["file_id"], "video/mp4")
        elif msg.get("document"):
            doc = msg["document"]
            media = (doc["file_id"], doc.get("mime_type", "application/octet-stream"))
        if media:
            typing(chat_id)
            data, _ = download(media[0])
            if len(data) > 18 * 1024 * 1024:
                send(chat_id, "File bahut badi hai (18MB se chhoti bhejo).")
                return
            prompt = text or "Is file/photo ko samjhao, khaas baatein batao. User ki language mein jawab do."
            parts = [{"inline_data": {"mime_type": media[1], "data": base64.b64encode(data).decode()}},
                     {"text": prompt}]
            send(chat_id, gemini(parts))
            return
        if cmd in ("/start",):
            try:
                call("sendPhoto", chat_id=chat_id, photo=BANNER, caption=WELCOME,
                     parse_mode="Markdown", reply_markup=MENU)
            except Exception:
                send(chat_id, WELCOME, menu=True)
        elif cmd == "/help":
            send(chat_id, HELP, menu=True)
        elif cmd == "/about":
            send(chat_id, "NOVA AI - Sumit ka personal AI assistant, Google Gemini se chalta hai. Photo, document, voice, coding, research, sab hota hai.")
        elif cmd in ("/new", "/clear"):
            db.execute("DELETE FROM history WHERE user_id=?", (uid,)); db.commit()
            send(chat_id, "Nayi baat-cheet shuru. Puchho jo puchhna hai.")
        elif cmd == "/memory":
            mem = memories(uid)
            send(chat_id, "Mujhe tumhare baare mein ye yaad hai:\n- " + "\n- ".join(mem) if mem else "Abhi kuch yaad nahi hai. /remember se kuch batao.")
        elif cmd == "/remember":
            if arg.strip():
                db.execute("INSERT INTO memory(user_id,fact,ts) VALUES(?,?,?)", (uid, arg.strip()[:300], time.time())); db.commit()
                send(chat_id, "Yaad kar liya ✅")
            else:
                send(chat_id, "/remember ke baad woh baat likho.")
        elif cmd == "/forget":
            db.execute("DELETE FROM memory WHERE user_id=?", (uid,)); db.commit()
            send(chat_id, "Saari memory bhula di.")
        elif cmd == "/usage":
            n = db.execute("SELECT msgs FROM users WHERE id=?", (uid,)).fetchone()[0]
            send(chat_id, f"Tumne ab tak {n} message bheje hain.")
        elif cmd == "/admin":
            if ADMIN_ID and uid != ADMIN_ID:
                send(chat_id, "Ye sirf admin ke liye hai.")
            else:
                users = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
                msgs = db.execute("SELECT COALESCE(SUM(msgs),0) FROM users").fetchone()[0]
                send(chat_id, f"NOVA AI Admin\nTotal users: {users}\nTotal messages: {msgs}\nModel: {MODEL}")

        elif cmd == "/imagine":
            imagine(chat_id, arg.strip())
        elif cmd == "/say":
            say(chat_id, arg.strip())
        elif cmd == "/remind":
            remind(chat_id, arg.strip())
        elif cmd == "/mode":
            mode = arg.strip().lower()
            if mode in MODES:
                user_mode[uid] = mode
                send(chat_id, f"Mode badal gaya: {mode}. Ab aise hi baat karunga.")
            else:
                send(chat_id, "Mode chuno: /mode dost | teacher | coder | shayar | normal")
        elif cmd == "/quiz":
            typing(chat_id)
            send(chat_id, ai_reply(uid, "Ek mazedaar general knowledge quiz sawal puchho 4 options ke saath. Jawab mat batao, mera jawab wait karo."))
        elif cmd == "/briefing":
            typing(chat_id)
            send(chat_id, ai_reply(uid, "Aaj ki subah ki briefing do: crypto market, badi khabrein aur ek motivational line. Search karke taaza jaankari do.", search=True))

        elif cmd == "/story":
            typing(chat_id); send(chat_id, ai_reply(uid, "Ek chhoti si mazedaar kahani sunao is vishay par: " + (arg.strip() or "dosti aur safalta")))
        elif cmd == "/poem":
            typing(chat_id); send(chat_id, ai_reply(uid, "Is vishay par ek sundar Hindi kavita likho: " + (arg.strip() or "zindagi")))
        elif cmd == "/translate":
            typing(chat_id); send(chat_id, ai_reply(uid, "Iska anuvaad karo (Hindi hai to English, English hai to Hindi): " + arg.strip()))
        elif cmd == "/code":
            typing(chat_id); send(chat_id, ai_reply(uid, "Coding madad karo, code ke saath samjhao: " + arg.strip()))
        elif cmd == "/study":
            typing(chat_id); send(chat_id, ai_reply(uid, "Teacher ki tarah aasaan bhasha mein samjhao: " + arg.strip()))
        elif cmd == "/email":
            typing(chat_id); send(chat_id, ai_reply(uid, "Ek professional email draft likho is baare mein: " + arg.strip()))
        elif cmd == "/fact":
            typing(chat_id); send(chat_id, ai_reply(uid, "Ek hairaan kar dene wala mazedaar fact batao jo kam log jaante hon."))
        elif cmd == "/riddle":
            typing(chat_id); send(chat_id, ai_reply(uid, "Ek paheli puchho, jawab mat batao, mera jawab wait karo."))
        elif cmd == "/gyan":
            typing(chat_id); send(chat_id, ai_reply(uid, "Aaj ka gyaan: ek gehri motivational baat aur use zindagi mein kaise apnayein, 4-5 line mein."))
        elif cmd == "/menu":
            send(chat_id, "NOVA AI Menu 👇", menu=True)
        elif cmd == "/research":
            typing(chat_id); send(chat_id, ai_reply(uid, arg.strip() or text, search=True))
        elif cmd == "/summarize":
            typing(chat_id); send(chat_id, ai_reply(uid, "Iska chhota sa summary do:\n" + arg.strip()))
        elif cmd == "/price":
            send(chat_id, price())
        elif cmd == "/btc":
            send(chat_id, price(("bitcoin",)))
        elif cmd == "/eth":
            send(chat_id, price(("ethereum",)))
        elif cmd == "/fear":
            v = get_json("https://api.alternative.me/fng/?limit=1")["data"][0]
            send(chat_id, f"Fear & Greed Index: {v['value']}/100 ({v['value_classification']})")
        elif cmd == "/news":
            send(chat_id, "Taaza Crypto Khabar:\n\n" + "\n\n".join(rss("https://cointelegraph.com/rss")))
        elif cmd == "/trend":
            items = [i.split("\n")[0] for i in rss("https://trends.google.com/trending/rss?geo=IN", 8)]
            send(chat_id, "India mein Google par trend:\n" + "\n".join(items))
        elif cmd == "/article":
            send(chat_id, "TheNewz25 ke taaza article:\n\n" + "\n\n".join(rss("https://www.thenewz25.online/feeds/posts/default?alt=rss", 3)))
        elif cmd == "/weather":
            city = arg.strip() or "Delhi"
            send(chat_id, get(f"https://wttr.in/{urllib.parse.quote(city)}?format=%l:+%C,+%t,+hawa+%w,+nami+%h").decode().strip())
        elif cmd == "/calc":
            expr = arg.strip()
            send(chat_id, f"{expr} = {eval(expr, {'__builtins__': {}}, {})}" if re.fullmatch(r"[0-9+\-*/(). %]+", expr) else "Sirf number aur + - * / use karo.")
        elif cmd == "/convert":
            usd = float(arg.strip())
            rate = get_json("https://api.exchangerate-api.com/v4/latest/USD")["rates"]["INR"]
            send(chat_id, f"${usd:,.2f} = Rs {usd*rate:,.2f} (1 dollar = Rs {rate:.2f})")
        elif cmd == "/joke":
            send(chat_id, random.choice(JOKES))
        elif cmd == "/shayari":
            send(chat_id, random.choice(SHAYARI))
        elif cmd == "/quote":
            send(chat_id, random.choice(QUOTES))
        elif cmd == "/time":
            send(chat_id, "Abhi India mein: " + datetime.now(IST).strftime("%d %b %Y, %I:%M %p"))
        elif text:
            typing(chat_id)
            send(chat_id, ai_reply(uid, text))
    except Exception as e:
        send(chat_id, f"Abhi ye nahi ho paya, thodi der mein try karo. ({type(e).__name__})")

def main():
    if not TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN set karo")
    offset = 0
    while True:
        try:
            updates = call("getUpdates", offset=offset, timeout=25)
        except Exception:
            time.sleep(2)
            continue
        for u in updates.get("result", []):
            offset = u["update_id"] + 1
            if "message" in u:
                handle(u["message"])
            elif "callback_query" in u:
                cq = u["callback_query"]
                try:
                    call("answerCallbackQuery", callback_query_id=cq["id"])
                except Exception:
                    pass
                fake = {"chat": cq["message"]["chat"], "from": cq["from"], "text": cq.get("data", "")}
                handle(fake)



# ---------- Cloud Run webhook mode ----------
def webhook_main():
    """PORT env ho to HTTP webhook server chalao (Cloud Run), warna polling."""
    from http.server import BaseHTTPRequestHandler, HTTPServer
    port = int(os.environ.get("PORT", "8080"))
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.end_headers(); self.wfile.write(b"NOVA AI running")
        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length)
            self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
            try:
                u = json.loads(raw)
                if "message" in u:
                    threading.Thread(target=handle, args=(u["message"],), daemon=True).start()
                elif "callback_query" in u:
                    cq = u["callback_query"]
                    fake = {"chat": cq["message"]["chat"], "from": cq["from"], "text": cq.get("data", "")}
                    threading.Thread(target=handle, args=(fake,), daemon=True).start()
            except Exception:
                pass
        def log_message(self, *a):
            pass
    try:
        cmds = [{"command": c, "description": d} for c, d in [
            ("start", "🚀 Bot shuru karo"), ("menu", "📋 Menu kholo"),
            ("price", "💰 Crypto price"), ("news", "📰 Taaza khabar"),
            ("trend", "🔥 Trending topic"), ("briefing", "☀️ Aaj ki briefing"),
            ("research", "🌐 Search karke jawab"), ("quiz", "🎮 Quiz khelo"),
            ("joke", "😂 Joke sunao"), ("memory", "🧠 Meri memory"),
            ("new", "🆕 Nayi baat-cheet"), ("help", "❓ Saari madad")]]
        call("setMyCommands", commands=cmds)
        call("setMyDescription", description="✨ NOVA AI — Your Personal AI Assistant, powered by Google Gemini. Hindi, English, Hinglish mein baat karo, photo/document/voice bhejo, crypto price aur khabar pao.")
        call("setMyShortDescription", short_description="🤖 NOVA AI | Personal AI Assistant by Sumit")
    except Exception as e:
        print("profile setup:", e)
    ext = os.environ.get("RENDER_EXTERNAL_URL", "")
    if ext and TOKEN:
        try:
            data = urllib.parse.urlencode({"url": ext.rstrip("/") + "/webhook"}).encode()
            req = urllib.request.Request(f"{API}/setWebhook", data=data)
            with urllib.request.urlopen(req, timeout=30) as r:
                print("webhook set:", r.read().decode()[:120])
        except Exception as e:
            print("webhook error:", e)
    print(f"NOVA AI webhook port {port} par")
    HTTPServer(("0.0.0.0", port), H).serve_forever()

if __name__ == "__main__":
    webhook_main() if os.environ.get("PORT") else main()
