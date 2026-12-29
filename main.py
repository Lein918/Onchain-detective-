import os, re, json, time, urllib.request, urllib.error

class _Resp:
    def __init__(self, d): self.d = d
    def json(self): return self.d

class requests:
    @staticmethod
    def get(url, params=None, timeout=40):
        q = "?" + "&".join(f"{k}={v}" for k, v in (params or {}).items())
        with urllib.request.urlopen(url + q, timeout=timeout) as r:
            return _Resp(json.load(r))

BOT_TOKEN = os.environ["BOT_TOKEN"]
BS_KEY = os.environ["BLOCKSCOUT_API_KEY"]
TG = f"https://api.telegram.org/bot{BOT_TOKEN}"
CHAINS = [("Ink",57073,"ETH"),("Ethereum",1,"ETH"),("Arbitrum",42161,"ETH"),("Optimism",10,"ETH"),("Polygon",137,"POL")]
ARCH = "0xb816F5951a2e568d6EAE351443c789C4F9Fb55A7"
ARCH_POOL = "0x9f096a3a10096C36282C6a0A96e4Fa284bdb7a70"
INK = 57073
trackers = {}; watchers = {}

def http_json(url, data=None):
    for attempt in range(3):
        try:
            body = json.dumps(data).encode() if data else None
            req = urllib.request.Request(url, data=body, headers={"Content-Type":"application/json","User-Agent":"Mozilla/5.0","Authorization":f"Bearer {BS_KEY}"})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 2:
                time.sleep(3*(attempt+1)); continue
            raise
    return {}

def bs(chain_id, path):
    sep = "&" if "?" in path else "?"
    return http_json(f"https://api.blockscout.com/{chain_id}/api/v2{path}{sep}apikey={BS_KEY}")

def dex_pairs(addr):
    try:
        req = urllib.request.Request(f"https://api.dexscreener.com/tokens/v1/ink/{addr}", headers={"User-Agent":"Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as r: data = json.loads(r.read().decode())
        pairs = data if isinstance(data, list) else (data.get("pairs") or [])
        return [p for p in pairs if ((p.get("baseToken") or {}).get("address") or "").lower() == addr.lower()]
    except Exception as e:
        print("dex error", e, flush=True); return []

def dex_info(addr):
    pairs = dex_pairs(addr)
    if not pairs: return {}
    p = max(pairs, key=lambda x: float(((x.get("liquidity") or {}).get("usd")) or 0))
    return {"price":float(p.get("priceUsd") or 0),"native":float(p.get("priceNative") or 0),
            "mcap":float(p.get("marketCap") or p.get("fdv") or 0),
            "liq":float(((p.get("liquidity") or {}).get("usd")) or 0),
            "chg":float(((p.get("priceChange") or {}).get("h24")) or 0),
            "dex":p.get("dexId") or "DEX","pair":p.get("pairAddress") or "",
            "symbol":((p.get("baseToken") or {}).get("symbol") or "TOKEN"),
            "quote":((p.get("quoteToken") or {}).get("symbol") or "WETH")}

STOCKS = {"AAPL","MSFT","GOOGL","NVDA","SPY","QQQ","GME","TSLA","AMZN","META","NFLX","AMD","COIN","PLTR","HOOD"}
_stock_cache = {}

def stock_ticker(sym):
    s = re.sub(r"[^A-Za-z]", "", sym or "").upper()
    if s.endswith("X") and s[:-1] in STOCKS: return s[:-1]
    return s if s in STOCKS else None

def stock_quote(ticker):
    now = time.time()
    if ticker in _stock_cache and now - _stock_cache[ticker][2] < 60:
        return _stock_cache[ticker][0], _stock_cache[ticker][1]
    try:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?interval=1d&range=1d"
        req = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            meta = json.loads(r.read().decode())["chart"]["result"][0]["meta"]
        price = float(meta.get("regularMarketPrice") or 0)
        prev = float(meta.get("chartPreviousClose") or meta.get("previousClose") or 0)
        pct = (price/prev - 1) * 100 if price and prev else 0
        _stock_cache[ticker] = (price, pct, now)
        return price, pct
    except Exception as e:
        print("stock error", ticker, repr(e), flush=True); return 0, 0

def stock_price(ticker): return stock_quote(ticker)[0]
def fmt_amt(v): return f"{v:,.6f}" if 0 < v < 0.01 else f"{v:,.4f}"
def fmt_usd(v):
    if v >= 1_000_000: return f"${v/1_000_000:.2f}M"
    if v >= 1_000: return f"${v/1_000:.1f}K"
    return f"${v:,.0f}"
def fmt_price(v): return f"${v:,.4f}" if v >= 0.01 else f"${v:.8f}".rstrip("0")

def send(chat_id, text):
    try: http_json(f"{TG}/sendMessage", {"chat_id":chat_id,"text":text,"disable_web_page_preview":True})
    except Exception as e: print("send error", e)

def set_commands():
    cmds = [
        {"command":"start","description":"Start the bot"},
        {"command":"about","description":"Get some about info"},
        {"command":"arch","description":"Track Arch buys live"},
        {"command":"add","description":"Track buys of a token live"},
        {"command":"top","description":"Top 15 Ink memecoins by market cap"},
        {"command":"gainers","description":"Top 15 Ink memecoin gainers 24h"},
        {"command":"stocks","description":"Ink xStock prices"},
        {"command":"stock","description":"Check a stock, e.g. /stock NVDA"},
        {"command":"stop","description":"Stop tracking"},
    ]
    try:
        http_json(f"{TG}/setMyCommands", {"commands":cmds}); print("commands set", flush=True)
    except Exception as e: print("setMyCommands error", e, flush=True)

def handle_stocks(chat_id, arg=""):
    tickers = [arg.upper()] if arg else ["AAPL","MSFT","NVDA","GOOGL","SPY","QQQ","GME"]
    lines = ["📈 Stock prices (Ink xStocks)"]
    for t in tickers:
        t = stock_ticker(t) or re.sub(r"[^A-Za-z]","",t).upper()
        p, pct = stock_quote(t)
        dot = "🟢" if pct >= 0 else "🔴"
        lines.append(f"{t}x: ${p:,.2f} ({pct:+.2f}%) {dot}" if p else f"{t}x: price unavailable")
    lines.append("\nTry /stock NVDA")
    send(chat_id, "\n".join(lines))

SKIP = {"USDC","USDT","USDT0","USDG","RLUSD","PYUSD","GHO","EURC","WETH","ETH","WBTC","KBTC","CBBTC",
"LINK","WEETH","RSETH","PRIME","SOLVBTC","WYLDS","REUSD","XAUTO","FRXUSD","USDE","SUSDE",
"DAI","FRAX","LUSD","CRVUSD","TBTC","LBTC","RENBTC","WSTETH","CBETH","RETH","EZETH","PUFETH"}
_ink_cache = {"time":0,"coins":[]}

def ink_coins():
    if _ink_cache["coins"] and time.time() - _ink_cache["time"] < 300:
        return _ink_cache["coins"]
    coins = []
    path = "/tokens?type=ERC-20&sort=circulating_market_cap&order=desc"
    try:
        for page in range(6):
            data = bs(INK, path)
            items = data.get("items", []) if isinstance(data, dict) else []
            print("blockscout page", page, len(items), flush=True)
            for t in items:
                sym = (t.get("symbol") or "").upper()
                if not sym or sym in SKIP or stock_ticker(sym): continue
                if t.get("reputation") == "scam": continue
                mcap = float(t.get("circulating_market_cap") or 0)
                price = float(t.get("exchange_rate") or 0)
                if mcap < 10000 or mcap > 50_000_000: continue
                if price <= 0 or price > 20: continue
                addr = t.get("address_hash") or t.get("address") or ""
                if not addr: continue
                info = dex_info(addr)
                if not info or info.get("liq", 0) < 5000: continue
                coins.append({"sym":sym,"addr":addr,"price":info.get("price") or price,
                              "mcap":info.get("mcap") or mcap,
                              "vol":float(t.get("volume_24h") or 0),
                              "liq":info.get("liq",0),"chg":info.get("chg",0)})
                if len(coins) >= 30: break
                time.sleep(0.2)
            if len(coins) >= 30: break
            nxt = data.get("next_page_params") if isinstance(data, dict) else None
            if not nxt: break
            query = "&".join(f"{k}={v}" for k, v in nxt.items() if v is not None)
            path = f"/tokens?type=ERC-20&sort=circulating_market_cap&order=desc&{query}"
    except Exception as e:
        print("ink coins error", repr(e), flush=True)
    if not any(c["addr"].lower() == ARCH.lower() for c in coins):
        info = dex_info(ARCH)
        if info:
            coins.append({"sym":"ARCH","addr":ARCH,"price":info.get("price",0),
                          "mcap":info.get("mcap",0),"vol":0,
                          "liq":info.get("liq",0),"chg":info.get("chg",0)})
    coins.sort(key=lambda c: c["mcap"], reverse=True)
    print("ink memecoins found", len(coins), [c["sym"] for c in coins[:15]], flush=True)
    if coins:
        _ink_cache["time"] = time.time(); _ink_cache["coins"] = coins
    return coins

def handle_top(chat_id, gainers=False):
    coins = ink_coins()
    if not coins: send(chat_id, "Could not fetch Ink coins right now."); return
    coins = sorted(coins, key=lambda c: c["chg"] if gainers else c["mcap"], reverse=True)
    top = coins[:15]
    lines = ["🚀 Top 15 Ink Memecoin Gainers (24h)" if gainers else "🏆 Top 15 Ink Memecoins by Market Cap", ""]
    for i, c in enumerate(top, 1):
        dot = "🟢" if c["chg"] >= 0 else "🔴"
        lines.append(f"{i}. {c['sym']} {fmt_price(c['price'])} ({c['chg']:+.2f}%) {dot}\n   MC {fmt_usd(c['mcap'])} | Vol {fmt_usd(c['vol'])} | Liq {fmt_usd(c['liq'])}")
    if not any(c["addr"].lower() == ARCH.lower() for c in top):
        arch = next((c for c in coins if c["addr"].lower() == ARCH.lower()), None)
        if not arch:
            info = dex_info(ARCH)
            arch = {"sym":"ARCH","addr":ARCH,"price":info.get("price",0),
                    "mcap":info.get("mcap",0),"vol":0,
                    "liq":info.get("liq",0),"chg":info.get("chg",0)}
        dot = "🟢" if arch["chg"] >= 0 else "🔴"
        lines.append(f"\n🖋 Dev coin: ARCH {fmt_price(arch['price'])} ({arch['chg']:+.2f}%) {dot}\n   MC {fmt_usd(arch['mcap'])} | Liq {fmt_usd(arch['liq'])}")
    send(chat_id, "\n".join(lines))

MORE = {}
def send_btn(chat_id, text, tx):
    if not tx: send(chat_id, text); return
    MORE[tx[2:18]] = tx
    kb = {"inline_keyboard":[[{"text":"🔗 Tx","url":f"https://explorer.inkonchain.com/tx/{tx}"},
                               {"text":"Tell me more","callback_data":"more:"+tx[2:18]}]]}
    try: http_json(f"{TG}/sendMessage", {"chat_id":chat_id,"text":text,"disable_web_page_preview":True,"reply_markup":kb})
    except Exception as e: print("send_btn error", e)

def handle_more(chat_id, tx):
    d = bs(57073, f"/transactions/{tx}")
    if not d: send(chat_id, "Could not fetch details."); return
    ts = (d.get("timestamp") or "")[:19].replace("T"," ")
    date, _, tim = ts.partition(" ")
    try: fee = int(((d.get("fee") or {}).get("value") or 0)) / 10**18
    except Exception: fee = 0
    tr = bs(57073, f"/transactions/{tx}/token-transfers")
    items = (tr or {}).get("items") or []
    t = items[0] if items else {}
    tot = t.get("total") or {}
    amt = int(tot.get("value") or 0) / 10**int(tot.get("decimals") or 18)
    tok = t.get("token") or {}
    rate = float(tok.get("exchange_rate") or 0)
    if not rate and stock_ticker(tok.get("symbol")): rate = stock_price(stock_ticker(tok.get("symbol")))
    if not rate:
        ca = (tok.get("address_hash") or tok.get("address") or "").lower()
        rate = dex_info(ca).get("price", 0)
    frm = (t.get("from") or d.get("from") or {}).get("hash","?")
    to = (t.get("to") or d.get("to") or {}).get("hash","?")
    send(chat_id, f"1. Date: {date}\n2. Time: {tim} UTC\n3. USD: ${amt*rate:,.2f}\n4. Amount: {fmt_amt(amt)}\n5. Token: {tok.get('name','?')} ({tok.get('symbol','?')})\n6. Sender: {frm}\n7. Receiver: {to}\n8. Network fee: {fee:.6f}\n9. Hash: {tx}")
    send_holdings(chat_id, to)

def send_holdings(chat_id, to):
    try:
        lines = []; total = 0
        acc = bs(57073, f"/addresses/{to}") or {}
        eth = int(acc.get("coin_balance") or 0) / 10**18
        er = float(acc.get("exchange_rate") or 0)
        if eth > 0: lines.append((eth*er, f"ETH: {eth:,.4f} (${eth*er:,.2f})")); total += eth*er
        coins = []
        for b in bs(57073, f"/addresses/{to}/token-balances") or []:
            tk = b.get("token") or {}
            if tk.get("type") not in (None,"ERC-20"): continue
            amt2 = int(b.get("value") or 0) / 10**int(tk.get("decimals") or 18)
            if amt2 > 0: coins.append((tk, amt2, (tk.get("address_hash") or tk.get("address") or "").lower()))
        for tk, amt2, ca in coins:
            sym = tk.get("symbol") or tk.get("name") or "?"
            r = float(tk.get("exchange_rate") or 0)
            if not r and stock_ticker(sym): r = stock_price(stock_ticker(sym))
            if not r: r = dex_info(ca).get("price", 0)
            usd = amt2*r; total += usd
            lines.append((usd, f"{sym}: {fmt_amt(amt2)} (${usd:,.2f})" if r else f"{sym}: {fmt_amt(amt2)} ($?)"))
        lines.sort(reverse=True)
        txt = "Receiver holdings (Ink)\n" + "\n".join(x[1] for x in lines) + f"\n\nTotal: ${total:,.2f}"
        for i in range(0, len(txt), 3500): send(chat_id, txt[i:i+3500])
    except Exception as e: send(chat_id, f"Holdings error: {e}")

def handle_cb(upd):
    cb = upd.get("callback_query")
    if not cb: return False
    try: http_json(f"{TG}/answerCallbackQuery", {"callback_query_id":cb["id"]})
    except Exception: pass
    data = cb.get("data") or ""; chat_id = cb["message"]["chat"]["id"]
    if data.startswith("more:"):
        tx = MORE.get(data[5:])
        if tx: handle_more(chat_id, tx)
        else: send(chat_id, "That button expired. Wait for a new alert.")
    return True

def short(a): return f"{a[:6]}...{a[-4:]}" if a and len(a)>12 else (a or "?")
def fmt_amount(raw, decimals):
    try: v = int(raw) / (10**int(decimals or 18))
    except Exception: return "?"
    if v >= 1000: return f"{v:,.0f}"
    if v >= 1: return f"{v:,.2f}"
    return f"{v:.6f}".rstrip("0").rstrip(".")
def clean_symbol(s): return re.sub(r"[^A-Za-z0-9 ]","",s or "")[:12].strip() or "TOKEN"
def token_transfers(addr, limit=10): return bs(INK, f"/tokens/{addr}/transfers").get("items",[])[:limit]
def transfer_key(t): return f"{t.get('transaction_hash')}-{t.get('from',{}).get('hash')}-{t.get('to',{}).get('hash')}-{t.get('total',{}).get('value')}"

def format_transfer(t, symbol="ARCH", pool=ARCH_POOL, info=None):
    frm = (t.get("from") or {}).get("hash",""); to = (t.get("to") or {}).get("hash","")
    total = t.get("total") or {}
    amt = int(total.get("value") or 0) / 10**int(total.get("decimals") or 18)
    info = info or {}
    if frm.lower() == pool.lower(): kind, wallet, verb = "BUY", to, "Spent"
    elif to.lower() == pool.lower(): kind, wallet, verb = "SELL", frm, "Received"
    else: kind, wallet, verb = "TRANSFER", frm, "Value"
    usd = amt * info.get("price", 0); eth = amt * info.get("native", 0)
    lines = [f"🖋 {symbol} {kind}", "", f"📜 {amt:,.4f} {symbol}"]
    if eth: lines.append(f"💰 {verb}: {eth:.8f} ETH")
    if usd: lines.append(f"💵 Value: ≈ ${usd:,.2f} / {eth:.4f} ETH")
    if info.get("mcap"): lines.append(f"📊 Market cap: ≈ ${info['mcap']:,.2f}")
    lines.append(f"👛 Wallet: {wallet[:8]}...{wallet[-6:]}")
    if info.get("dex"): lines.append(f"🏊 Pool: {info['dex']} {symbol}/{info.get('quote','WETH')}")
    return "\n".join(lines)

def handle_arch(chat_id):
    try: items = token_transfers(ARCH, 20)
    except Exception as e: send(chat_id, f"Arch lookup failed: {e}"); return
    trackers[chat_id] = {transfer_key(t) for t in items}
    info = dex_info(ARCH)
    send(chat_id, f"✅ Arch tracking ON\nPrice: {fmt_price(info.get('price',0))} ({info.get('chg',0):+.2f}% 24h)\nMarket cap: {fmt_usd(info.get('mcap',0))}\n\nI go alert only new BUY/SELL. Send /stop to turn off.")

def handle_add(chat_id, addr):
    if not (addr.startswith("0x") and len(addr) == 42):
        send(chat_id, "Use like: /add 0xTokenContractAddress"); return
    info = dex_info(addr)
    if not info.get("pair"): send(chat_id, "No Ink pool found for that token on DexScreener."); return
    try: items = token_transfers(addr, 20)
    except Exception as e: send(chat_id, f"Lookup failed: {e}"); return
    watchers.setdefault(chat_id, {})[addr.lower()] = {"addr":addr,"symbol":info["symbol"],"pool":info["pair"],"seen":{transfer_key(t) for t in items}}
    send(chat_id, f"✅ Now tracking {info['symbol']} buys/sells live\nPrice: {fmt_price(info['price'])} ({info['chg']:+.2f}% 24h)\nMarket cap: {fmt_usd(info['mcap'])}\nPool: {info['dex']} {info['symbol']}/{info['quote']}\n\nSend /stop to turn off.")

def check_trackers():
    if trackers:
        try:
            items = token_transfers(ARCH, 20); info = dex_info(ARCH)
            for chat_id, seen in list(trackers.items()):
                for t in [x for x in reversed(items) if transfer_key(x) not in seen]:
                    frm = (t.get("from") or {}).get("hash",""); to = (t.get("to") or {}).get("hash","")
                    if frm.lower() == ARCH_POOL.lower() or to.lower() == ARCH_POOL.lower():
                        send_btn(chat_id, format_transfer(t, "ARCH", ARCH_POOL, info), t.get("transaction_hash"))
                    seen.add(transfer_key(t))
                if len(seen) > 200: trackers[chat_id] = {transfer_key(t) for t in items}
        except Exception as e: print("tracker error", e, flush=True)
    for chat_id, tokens in list(watchers.items()):
        for key, w in list(tokens.items()):
            try:
                items = token_transfers(w["addr"], 20); info = dex_info(w["addr"])
                if info.get("pair"): w["pool"] = info["pair"]
                for t in [x for x in reversed(items) if transfer_key(x) not in w["seen"]]:
                    frm = (t.get("from") or {}).get("hash",""); to = (t.get("to") or {}).get("hash","")
                    if frm.lower() == w["pool"].lower() or to.lower() == w["pool"].lower():
                        send_btn(chat_id, format_transfer(t, w["symbol"], w["pool"], info), t.get("transaction_hash"))
                    w["seen"].add(transfer_key(t))
                if len(w["seen"]) > 200: w["seen"] = {transfer_key(t) for t in items}
            except Exception as e: print("watcher error", w["symbol"], e, flush=True)

def handle_tx(chat_id, tx_hash):
    for name, chain_id, symbol in CHAINS:
        try: t = bs(chain_id, f"/transactions/{tx_hash}")
        except Exception: time.sleep(0.6); continue
        if not t or not t.get("hash"): time.sleep(0.6); continue
        send(chat_id, f"🧾 Transaction on {name}\nStatus: {t.get('status') or t.get('result') or 'confirmed'}\nFrom: {short((t.get('from') or {}).get('hash',''))}\nTo: {short((t.get('to') or {}).get('hash',''))}\nValue: {fmt_amount(t.get('value','0'),18)} {symbol}\nFee: {fmt_amount((t.get('fee') or {}).get('value','0'),18)} {symbol}\nTime: {(t.get('timestamp') or '')[:16].replace('T',' ')} UTC\nHash: {tx_hash}")
        return
    send(chat_id, "Transaction not found on Ink, Ethereum, Arbitrum, Optimism or Polygon.")

def handle_wallet(chat_id, addr):
    lines = [f"👛 {short(addr)}\n"]
    try:
        info = bs(INK, f"/addresses/{addr}")
        bal = int(info.get("coin_balance") or 0)/1e18; rate = float(info.get("exchange_rate") or 0)
        lines.append(f"Ink: {bal:.6f} ETH (${bal*rate:,.2f})")
        coins = []; tokens = bs(INK, f"/addresses/{addr}/token-balances")
        for tok in tokens if isinstance(tokens, list) else []:
            meta = tok.get("token") or {}
            amount = int(tok.get("value") or 0) / 10**int(meta.get("decimals") or 18)
            if amount > 0: coins.append((meta, amount, (meta.get("address_hash") or meta.get("address") or "").lower()))
        shown = []; total = bal*rate
        for meta, amount, ca in coins:
            price = float(meta.get("exchange_rate") or 0)
            if not price and stock_ticker(meta.get("symbol")): price = stock_price(stock_ticker(meta.get("symbol")))
            if not price: price = dex_info(ca).get("price", 0)
            usd = amount*price; total += usd; sym = clean_symbol(meta.get("symbol"))
            shown.append((usd, f"  {sym}: {fmt_amt(amount)} (${usd:,.2f})" if price else f"  {sym}: {fmt_amt(amount)} ($?)"))
        shown.sort(reverse=True); lines.append(f"  Ink coins: {len(shown)}")
        for _, txt in shown: lines.append(txt)
        lines.append(f"\nInk total: ${total:,.2f}")
    except Exception as e: lines.append(f"Ink error: {e}")
    for name, chain_id, symbol in CHAINS:
        if chain_id == INK: continue
        try:
            info = bs(chain_id, f"/addresses/{addr}")
            bal = int(info.get("coin_balance") or 0)/1e18; rate = float(info.get("exchange_rate") or 0)
            lines.append(f"{name}: {bal:.6f} {symbol} (${bal*rate:,.2f})")
        except Exception: pass
        time.sleep(0.6)
    txt = "\n".join(lines)
    for i in range(0, len(txt), 3500): send(chat_id, txt[i:i+3500])

def main():
    offset = None; last_check = 0
    print("Bot started", flush=True); set_commands()
    while True:
        try:
            if time.time() - last_check > 60: last_check = time.time(); check_trackers()
            params = {"timeout":30}
            if offset is not None: params["offset"] = offset
            data = requests.get(TG+"/getUpdates", params=params, timeout=40).json()
            for upd in data.get("result", []):
                offset = upd["update_id"]+1
                if handle_cb(upd): continue
                msg = upd.get("message") or {}; chat_id = (msg.get("chat") or {}).get("id")
                text = (msg.get("text") or "").strip()
                if not chat_id or not text: continue
                low = text.lower(); parts = text.split()
                if low.startswith("/start"):
                    send(chat_id, "🖋 Ink Bot\n\n/arch - Track Arch buys live\n/add 0x... - Track any Ink token\n/top - Top 15 Ink memecoins by MC\n/gainers - Top 15 Ink memecoin gainers\n/stocks - xStock prices\n/stock NVDA - Check a stock\n\nOr send a wallet / tx hash")
                elif low.startswith("/about"):
                    send(chat_id, "🖋 Ink buy tracker bot. Track Arch and any Ink token, check wallets, top Ink memecoins and xStocks.")
                elif low.startswith("/add"): handle_add(chat_id, parts[1] if len(parts) > 1 else "")
                elif low.startswith("/top"): handle_top(chat_id)
                elif low.startswith("/gainers"): handle_top(chat_id, gainers=True)
                elif low.startswith("/stocks"): handle_stocks(chat_id)
                elif low.startswith("/stock"): handle_stocks(chat_id, parts[1] if len(parts) > 1 else "")
                elif low.startswith("/arch"): handle_arch(chat_id)
                elif low.startswith("/stop"):
                    trackers.pop(chat_id, None); watchers.pop(chat_id, None); send(chat_id, "🛑 Tracking OFF")
                elif text.startswith("0x") and len(text) == 66: handle_tx(chat_id, text)
                elif text.startswith("0x") and len(text) == 42: handle_wallet(chat_id, text)
                else: send(chat_id, "Send /start to see commands, or send a wallet / tx hash")
        except Exception as e: print("Error:", e, flush=True); time.sleep(5)

if __name__ == "__main__": main()
