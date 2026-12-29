import os, re, json, time, urllib.request, urllib.error
from datetime import datetime

class _Resp:
    def __init__(self, d):
        self.d = d
    def json(self):
        return self.d

class requests:
    @staticmethod
    def get(url, params=None, timeout=40):
        q = "?" + "&".join(f"{k}={v}" for k, v in (params or {}).items())
        with urllib.request.urlopen(url + q, timeout=timeout) as r:
            return _Resp(json.load(r))

BOT_TOKEN = os.environ["BOT_TOKEN"]
BS_KEY = os.environ["BLOCKSCOUT_API_KEY"]
TG = f"https://api.telegram.org/bot{BOT_TOKEN}"

CHAINS = [("Ink", 57073, "ETH"), ("Ethereum", 1, "ETH"), ("Arbitrum", 42161, "ETH"), ("Optimism", 10, "ETH"), ("Polygon", 137, "POL")]
ARCH = "0xb816F5951a2e568d6EAE351443c789C4F9Fb55A7"
ARCH_POOL = "0x9f096a3a10096C36282C6a0A96e4Fa284bdb7a70"
INK = 57073
trackers = {}
watchers = {}

def http_json(url, data=None):
    for attempt in range(3):
        try:
            body = json.dumps(data).encode() if data else None
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0", "Authorization": f"Bearer {BS_KEY}"})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 2:
                time.sleep(3 * (attempt + 1)); continue
            raise
    return {}

def bs(chain_id, path):
    sep = "&" if "?" in path else "?"
    return http_json(f"https://api.blockscout.com/{chain_id}/api/v2{path}{sep}apikey={BS_KEY}")

def dex_prices(addrs):
    prices = {}
    addrs = [a for a in addrs if a]
    for i in range(0, len(addrs), 30):
        chunk = addrs[i:i+30]
        url = "https://api.dexscreener.com/tokens/v1/ink/" + ",".join(chunk)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                data = json.loads(r.read().decode())
            pairs = data if isinstance(data, list) else (data.get("pairs") or [])
            best = {}
            for p in pairs:
                base = ((p.get("baseToken") or {}).get("address") or "").lower()
                if not base: continue
                liq = float(((p.get("liquidity") or {}).get("usd")) or 0)
                if base not in best or liq > best[base][0]:
                    best[base] = (liq, float(p.get("priceUsd") or 0))
            for addr, (_, price) in best.items():
                if price: prices[addr] = price
        except Exception as e:
            print("dex error", e)
        time.sleep(0.3)
    return prices

STOCKS = {"AAPL","MSFT","GOOGL","NVDA","SPY","QQQ","GME","TSLA","AMZN","META","NFLX","AMD","COIN","PLTR","HOOD"}
_stock_cache = {}

def stock_ticker(sym):
    s = re.sub(r"[^A-Za-z]", "", sym or "").upper()
    if s.endswith("X") and s[:-1] in STOCKS: return s[:-1]
    return s if s in STOCKS else None

def stock_price(ticker):
    now = time.time()
    if ticker in _stock_cache and now - _stock_cache[ticker][1] < 60:
        return _stock_cache[ticker][0]
    try:
        url = f"https://stooq.com/q/l/?s={ticker.lower()}.us&f=sd2t2ohlcv&h&e=csv"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            lines = r.read().decode().strip().splitlines()
        price = float(lines[1].split(",")[6])
        _stock_cache[ticker] = (price, now)
        return price
    except Exception as e:
        print("stock error", ticker, e); return 0

def fmt_amt(v):
    return f"{v:,.6f}" if 0 < v < 0.01 else f"{v:,.4f}"

def send(chat_id, text):
    try:
        http_json(f"{TG}/sendMessage", {"chat_id": chat_id, "text": text, "disable_web_page_preview": True})
    except Exception as e:
        print("send error", e)

def handle_stocks(chat_id, arg=""):
    tickers = [arg.upper()] if arg else ["AAPL","MSFT","NVDA","GOOGL","SPY","QQQ","GME"]
    lines = ["📈 Stock prices (Ink xStocks)"]
    for t in tickers:
        t = stock_ticker(t) or re.sub(r"[^A-Za-z]", "", t).upper()
        p = stock_price(t)
        lines.append(f"{t}x: ${p:,.2f}" if p else f"{t}x: price unavailable")
    lines.append("\nTry /stock NVDA")
    send(chat_id, "\n".join(lines))

MORE = {}

def send_btn(chat_id, text, tx):
    if not tx:
        send(chat_id, text); return
    MORE[tx[2:18]] = tx
    kb = {"inline_keyboard": [[{"text": "Tell me more", "callback_data": "more:" + tx[2:18]}]]}
    try:
        http_json(f"{TG}/sendMessage", {"chat_id": chat_id, "text": text, "disable_web_page_preview": True, "reply_markup": kb})
    except Exception as e:
        print("send_btn error", e)

def handle_more(chat_id, tx):
    d = bs(57073, f"/transactions/{tx}")
    if not d:
        send(chat_id, "Could not fetch details."); return
    ts = (d.get("timestamp") or "")[:19].replace("T", " ")
    date, _, tim = ts.partition(" ")
    fee = ((d.get("fee") or {}).get("value") or 0)
    try: fee = int(fee) / 10**18
    except Exception: fee = 0
    tr = bs(57073, f"/transactions/{tx}/token-transfers")
    items = (tr or {}).get("items") or []
    t = items[0] if items else {}
    tot = t.get("total") or {}
    dec = int(tot.get("decimals") or 18)
    amt = int(tot.get("value") or 0) / 10**dec
    tok = t.get("token") or {}
    rate = float(tok.get("exchange_rate") or 0)
    if not rate:
        ca = (tok.get("address_hash") or tok.get("address") or "").lower()
        rate = dex_prices([ca]).get(ca, 0)
    if not rate and stock_ticker(tok.get("symbol")):
        rate = stock_price(stock_ticker(tok.get("symbol")))
    frm = (t.get("from") or d.get("from") or {}).get("hash", "?")
    to = (t.get("to") or d.get("to") or {}).get("hash", "?")
    send(chat_id, f"1. Date: {date}\n2. Time: {tim} UTC\n3. USD: ${amt*rate:,.2f}\n4. Amount: {fmt_amt(amt)}\n5. Token: {tok.get('name','?')} ({tok.get('symbol','?')})\n6. Sender: {frm}\n7. Receiver: {to}\n8. Network fee: {fee:.6f}\n9. Hash: {tx}")
    send_holdings(chat_id, to)

def send_holdings(chat_id, to):
    try:
        lines = []; total = 0
        acc = bs(57073, f"/addresses/{to}") or {}
        eth = int(acc.get("coin_balance") or 0) / 10**18
        er = float(acc.get("exchange_rate") or 0)
        if eth > 0:
            lines.append((eth*er, f"ETH: {eth:,.4f} (${eth*er:,.2f})")); total += eth*er
        bals = bs(57073, f"/addresses/{to}/token-balances") or []
        coins = []
        for b in bals:
            tk = b.get("token") or {}
            if tk.get("type") not in (None, "ERC-20"): continue
            dec2 = int(tk.get("decimals") or 18)
            amt2 = int(b.get("value") or 0) / 10**dec2
            if amt2 <= 0: continue
            ca = (tk.get("address_hash") or tk.get("address") or "").lower()
            coins.append((tk, amt2, ca))
        prices = dex_prices([ca for _, _, ca in coins])
        for tk, amt2, ca in coins:
            sym = tk.get("symbol") or tk.get("name") or "?"
            r = float(tk.get("exchange_rate") or 0) or prices.get(ca, 0)
            if not r and stock_ticker(sym): r = stock_price(stock_ticker(sym))
            usd = amt2 * r; total += usd
            lines.append((usd, f"{sym}: {fmt_amt(amt2)} (${usd:,.2f})" if r else f"{sym}: {fmt_amt(amt2)} ($?)"))
        lines.sort(reverse=True)
        txt = "Receiver holdings (Ink)\n" + "\n".join(x[1] for x in lines) + f"\n\nTotal: ${total:,.2f}"
        for i in range(0, len(txt), 3500): send(chat_id, txt[i:i+3500])
    except Exception as e:
        send(chat_id, f"Holdings error: {e}")

def handle_cb(upd):
    cb = upd.get("callback_query")
    if not cb: return False
    try: http_json(f"{TG}/answerCallbackQuery", {"callback_query_id": cb["id"]})
    except Exception: pass
    data = cb.get("data") or ""
    chat_id = cb["message"]["chat"]["id"]
    if data.startswith("more:"):
        tx = MORE.get(data[5:])
        if tx: handle_more(chat_id, tx)
        else: send(chat_id, "That button expired. Wait for a new alert.")
    return True

def short(a):
    return f"{a[:6]}...{a[-4:]}" if a and len(a) > 12 else (a or "?")

def fmt_amount(raw, decimals):
    try: v = int(raw) / (10 ** int(decimals or 18))
    except Exception: return "?"
    if v >= 1000: return f"{v:,.0f}"
    if v >= 1: return f"{v:,.2f}"
    return f"{v:.6f}".rstrip("0").rstrip(".")

def clean_symbol(s):
    s = re.sub(r"[^A-Za-z0-9 ]", "", s or "")[:12].strip()
    return s or "TOKEN"

def arch_transfers(limit=10):
    data = bs(INK, f"/tokens/{ARCH}/transfers")
    return data.get("items", [])[:limit]

def transfer_key(t):
    return f"{t.get('transaction_hash')}-{t.get('from',{}).get('hash')}-{t.get('to',{}).get('hash')}-{t.get('total',{}).get('value')}"

def format_transfer(t):
    frm = (t.get("from") or {}).get("hash", "")
    to = (t.get("to") or {}).get("hash", "")
    total = t.get("total") or {}
    amount = fmt_amount(total.get("value", "0"), total.get("decimals", 18))
    if frm.lower() == ARCH_POOL.lower(): kind, wallet = "🟢 BUY", to
    elif to.lower() == ARCH_POOL.lower(): kind, wallet = "🔴 SELL", frm
    else: kind, wallet = "⚪ TRANSFER", frm
    ts = (t.get("timestamp") or "")[:16].replace("T", " ")
    return f"{kind}  {amount} Arch\nWallet: {short(wallet)}\nFrom: {short(frm)}  To: {short(to)}\nTime: {ts} UTC\nTx: https://explorer.inkonchain.com/tx/{t.get('transaction_hash')}"

def handle_arch(chat_id):
    try: items = arch_transfers(10)
    except Exception as e:
        send(chat_id, f"Arch lookup failed: {e}"); return
    if not items:
        send(chat_id, "No Arch transactions found yet."); return
    trackers[chat_id] = {transfer_key(t) for t in items}
    msg = "🕵️ Latest Arch transactions (Ink)\n\n" + "\n\n".join(format_transfer(t) for t in items)
    msg += "\n\n✅ Live tracking ON. I'll alert you on every new Arch transaction. Send /stop to turn off."
    send(chat_id, msg[:4000])

def check_trackers():
    if not trackers: return
    try: items = arch_transfers(20)
    except Exception as e:
        print("tracker error", e); return
    for chat_id, seen in list(trackers.items()):
        new = [t for t in reversed(items) if transfer_key(t) not in seen]
        for t in new:
            send_btn(chat_id, "🚨 New Arch transaction\n\n" + format_transfer(t), t.get("transaction_hash"))
            seen.add(transfer_key(t))
        if len(seen) > 200:
            trackers[chat_id] = {transfer_key(t) for t in items}

def handle_tx(chat_id, tx_hash):
    for name, chain_id, symbol in CHAINS:
        try: t = bs(chain_id, f"/transactions/{tx_hash}")
        except Exception:
            time.sleep(0.6); continue
        if not t or not t.get("hash"):
            time.sleep(0.6); continue
        value = fmt_amount(t.get("value", "0"), 18)
        fee = (t.get("fee") or {}).get("value", "0")
        send(chat_id, f"🧾 Transaction on {name}\nStatus: {t.get('status') or t.get('result') or 'confirmed'}\nFrom: {short((t.get('from') or {}).get('hash',''))}\nTo: {short((t.get('to') or {}).get('hash',''))}\nValue: {value} {symbol}\nFee: {fmt_amount(fee, 18)} {symbol}\nTime: {(t.get('timestamp') or '')[:16].replace('T',' ')} UTC\nHash: {tx_hash}")
        return
    send(chat_id, "Transaction not found on Ink, Ethereum, Arbitrum, Optimism or Polygon.")

def handle_wallet(chat_id, addr):
    lines = [f"👛 {short(addr)}\n"]
    try:
        info = bs(INK, f"/addresses/{addr}")
        bal = int(info.get("coin_balance") or 0) / 1e18
        rate = float(info.get("exchange_rate") or 0)
        lines.append(f"Ink: {bal:.6f} ETH (${bal*rate:,.2f})")
        tokens = bs(INK, f"/addresses/{addr}/token-balances")
        coins = []
        for tok in tokens if isinstance(tokens, list) else []:
            meta = tok.get("token") or {}
            amount = int(tok.get("value") or 0) / (10 ** int(meta.get("decimals") or 18))
            if amount <= 0: continue
            ca = (meta.get("address_hash") or meta.get("address") or "").lower()
            coins.append((meta, amount, ca))
        prices = dex_prices([ca for _, _, ca in coins])
        shown = []; total = bal * rate
        for meta, amount, ca in coins:
            price = float(meta.get("exchange_rate") or 0) or prices.get(ca, 0)
            if not price and stock_ticker(meta.get("symbol")):
                price = stock_price(stock_ticker(meta.get("symbol")))
            usd = amount * price; total += usd
            sym = clean_symbol(meta.get("symbol"))
            txt = f"  {sym}: {fmt_amt(amount)} (${usd:,.2f})" if price else f"  {sym}: {fmt_amt(amount)} ($?)"
            shown.append((usd, txt))
        shown.sort(reverse=True)
        lines.append(f"  Ink coins: {len(shown)}")
        for _, txt in shown: lines.append(txt)
        lines.append(f"\nInk total: ${total:,.2f}")
    except Exception as e:
        lines.append(f"Ink error: {e}")
    for name, chain_id, symbol in CHAINS:
        if chain_id == INK: continue
        try:
            info = bs(chain_id, f"/addresses/{addr}")
            bal = int(info.get("coin_balance") or 0) / 1e18
            rate = float(info.get("exchange_rate") or 0)
            lines.append(f"{name}: {bal:.6f} {symbol} (${bal*rate:,.2f})")
        except Exception: pass
        time.sleep(0.6)
    txt = "\n".join(lines)
    for i in range(0, len(txt), 3500): send(chat_id, txt[i:i+3500])

def main():
    offset = None; last_check = 0
    print("Bot started", flush=True)
    while True:
        try:
            if time.time() - last_check > 60:
                last_check = time.time(); check_trackers()
            params = {"timeout": 30}
            if offset is not None: params["offset"] = offset
            data = requests.get(TG + "/getUpdates", params=params, timeout=40).json()
            for upd in data.get("result", []):
                offset = upd["update_id"] + 1
                if handle_cb(upd): continue
                msg = upd.get("message") or {}
                chat_id = (msg.get("chat") or {}).get("id")
                text = (msg.get("text") or "").strip()
                if not chat_id or not text: continue
                low = text.lower()
                if low.startswith("/start"):
                    send(chat_id, "Send a wallet address, a tx hash, /arch, /stocks, or /stock NVDA")
                elif low.startswith("/stocks"):
                    handle_stocks(chat_id)
                elif low.startswith("/stock"):
                    parts = text.split()
                    handle_stocks(chat_id, parts[1] if len(parts) > 1 else "")
                elif low.startswith("/arch"):
                    handle_arch(chat_id)
                elif low.startswith("/stop"):
                    trackers.pop(chat_id, None); send(chat_id, "🛑 Arch tracking OFF")
                elif text.startswith("0x") and len(text) == 66:
                    handle_tx(chat_id, text)
                elif text.startswith("0x") and len(text) == 42:
                    handle_wallet(chat_id, text)
                else:
                    send(chat_id, "Send a wallet, tx hash, /arch, /stocks, or /stock NVDA")
        except Exception as e:
            print("Error:", e, flush=True); time.sleep(5)

if __name__ == "__main__":
    main()
