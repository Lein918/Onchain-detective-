import os, re, json, time, urllib.request, urllib.error

BOT_TOKEN = os.environ["BOT_TOKEN"]
BS_KEY = os.environ["BLOCKSCOUT_API_KEY"]
TG = f"https://api.telegram.org/bot{BOT_TOKEN}"

CHAINS = [
    ("Ink", 57073, "ETH"),
    ("Ethereum", 1, "ETH"),
    ("Arbitrum", 42161, "ETH"),
    ("Optimism", 10, "ETH"),
    ("Polygon", 137, "POL"),
]

def http_json(url, headers=None, data=None):
    req = urllib.request.Request(url, headers=headers or {}, data=data)
    # Blockscout's firewall rejects urllib's default User-Agent with a 403
    req.add_header("User-Agent", "onchain-detective/1.0")
    if data:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode())

def send(chat_id, text):
    data = json.dumps({"chat_id": chat_id, "text": text[:4000]}).encode()
    try:
        http_json(f"{TG}/sendMessage", data=data)
    except Exception as e:
        print("send error", e, flush=True)

def bs(chain_id, path):
    url = f"https://api.blockscout.com/{chain_id}/api/v2{path}"
    return http_json(url, headers={"Authorization": f"Bearer {BS_KEY}"})

def fmt(n):
    try:
        n = float(n)
    except:
        return str(n)
    if n >= 1_000_000:
        return f"{n/1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n/1_000:.2f}K"
    return f"{n:.4f}".rstrip("0").rstrip(".")

def check_wallet(addr):
    lines = [f"Wallet Report\n{addr}\n"]
    found = False
    for name, cid, symbol in CHAINS:
        try:
            info = bs(cid, f"/addresses/{addr}")
            balance = int(info.get("coin_balance") or 0) / 1e18
            # the address endpoint has no transaction count; /counters does
            txs = bs(cid, f"/addresses/{addr}/counters").get("transactions_count") or 0
            rate = float(info.get("exchange_rate") or 0)
            if balance == 0 and int(txs) == 0:
                continue
            found = True
            usd = f" (${balance*rate:,.2f})" if rate else ""
            lines.append(f"{name}: {fmt(balance)} {symbol}{usd} | {txs} txns")
            try:
                tokens = bs(cid, f"/addresses/{addr}/token-balances")
                rows = []
                for t in tokens if isinstance(tokens, list) else []:
                    tok = t.get("token") or {}
                    if tok.get("type") != "ERC-20":
                        continue
                    dec = int(tok.get("decimals") or 18)
                    amt = int(t.get("value") or 0) / (10 ** dec)
                    if amt <= 0:
                        continue
                    price = float(tok.get("exchange_rate") or 0)
                    rows.append((amt * price, tok.get("symbol") or "?", amt))
                rows.sort(reverse=True)
                for value, sym, amt in rows[:5]:
                    v = f" (${value:,.2f})" if value else ""
                    lines.append(f"  - {sym}: {fmt(amt)}{v}")
            except Exception as e:
                print(name, "tokens error", e, flush=True)
            lines.append("")
        except urllib.error.HTTPError as e:
            reason = "needs a paid Blockscout plan" if e.code == 402 else f"API error {e.code}"
            lines.append(f"{name}: {reason}")
        except Exception as e:
            lines.append(f"{name}: error {e}")
    if not found:
        lines.append("No activity found on Ink, Ethereum, Arbitrum, Optimism, or Polygon.")
    return "\n".join(lines)

def main():
    print("Detective bot running", flush=True)
    offset = 0
    while True:
        try:
            data = http_json(f"{TG}/getUpdates?timeout=30&offset={offset}")
            for u in data.get("result", []):
                offset = u["update_id"] + 1
                msg = u.get("message") or {}
                chat = (msg.get("chat") or {}).get("id")
                text = (msg.get("text") or "").strip()
                if not chat or not text:
                    continue
                if text.startswith("/start"):
                    send(chat, "OnChain Detective ready.\nPaste any EVM wallet address (0x...) and I will scan Ink, Ethereum, Arbitrum, Optimism and Polygon.")
                    continue
                m = re.search(r"0x[a-fA-F0-9]{40}", text)
                if m:
                    send(chat, "Scanning wallet...")
                    send(chat, check_wallet(m.group(0)))
                else:
                    send(chat, "Send me a wallet address like 0x1234...")
        except Exception as e:
            print("loop error", e, flush=True)
            time.sleep(3)

if __name__ == "__main__":
    main()
