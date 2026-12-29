"""Accès aux sources publiques gratuites. Une source en panne renvoie None/[] : l'analyse continue sans elle."""
import json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

UA = "Mozilla/5.0 (compatible; crypto-drop-watch/1.0)"


def fetch(url, params=None, body=None, headers=None, retries=2, timeout=20):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    data = json.dumps(body).encode() if body is not None else None
    h = {"User-Agent": UA, "Accept": "*/*", **(headers or {})}
    if data:
        h["Content-Type"] = "application/json"
    for i in range(retries + 1):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data, h), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503) or i == retries:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if i == retries:
                raise
        time.sleep(2 * (i + 1))


def get(url, params=None, **k):
    return json.loads(fetch(url, params, **k))


def safe(fn, default=None):
    try:
        return fn()
    except Exception as e:  # une source externe peut casser de mille façons
        print(f"  source indisponible: {type(e).__name__}: {str(e)[:140]}", file=sys.stderr)
        return default


# ---------- Classement ----------
def _cmc(raw):
    out = []
    for c in raw["data"]:
        q = c["quote"]
        q = q["USD"] if isinstance(q, dict) else next(x for x in q if x.get("symbol") == "USD")
        p = c.get("platform") or {}
        out.append(dict(
            id=c["id"], name=c["name"], symbol=c["symbol"], rank=c["cmc_rank"], slug=c["slug"],
            price=q["price"], volume=q.get("volume_24h") or 0, mcap=q.get("market_cap") or 0,
            h1=q.get("percent_change_1h") or 0, h24=q.get("percent_change_24h") or 0,
            d7=q.get("percent_change_7d") or 0, stable="stablecoin" in [t if isinstance(t, str) else t.get("slug") for t in c.get("tags") or []],
            eth=p.get("token_address") if p.get("symbol") == "ETH" else None))
    return sorted(out, key=lambda c: c["rank"])[:100]


def same_name(a, b):
    """« Gram (prev. Toncoin) » et « Toncoin » : même crypto. Un mot significatif commun suffit, à sigle égal."""
    w = [set(re.findall(r"[a-z0-9]{3,}", x.lower())) - {"prev", "token", "coin", "network", "usd", "the"} for x in (a, b)]
    a, b = (re.sub(r"\W|token|coin|network", "", x.lower()) for x in (a, b))
    return bool(a and b and (a in b or b in a)) or bool(w[0] & w[1])


def top100(meta):
    """CoinMarketCap (clé gratuite si fournie, sinon accès sans clé), CoinGecko en secours."""
    key = os.environ.get("CMC_API_KEY")
    base = "https://pro-api.coinmarketcap.com" + ("" if key else "/public-api")
    coins = safe(lambda: _cmc(get(base + "/v3/cryptocurrency/listings/latest", {"limit": 100},
                                  headers={"X-CMC_PRO_API_KEY": key} if key else None, retries=1)))
    if coins and len(coins) >= 90:
        meta.clear()  # l'annuaire reflète toujours la dernière liste CoinMarketCap
        for c in coins:
            meta[c["symbol"]] = {k: c[k] for k in ("id", "name", "slug", "stable", "eth")}
        return coins, "CoinMarketCap"
    raw = get("https://api.coingecko.com/api/v3/coins/markets",
              {"vs_currency": "usd", "per_page": 250, "price_change_percentage": "1h,24h,7d"})
    out, known = [], {k.upper(): v for k, v in meta.items()}
    for c in raw:
        s = c["symbol"].upper()
        m = known.get(s, {})
        if m and not same_name(m["name"], c["name"]):
            m = {}
        price = c["current_price"] or 0
        out.append(dict(
            id=m.get("id"), name=c["name"], symbol=s, rank=c["market_cap_rank"] or 999, slug=m.get("slug"), price=price,
            volume=c["total_volume"] or 0, mcap=c["market_cap"] or 0,
            h1=c.get("price_change_percentage_1h_in_currency") or 0,
            h24=c.get("price_change_percentage_24h_in_currency") or 0,
            d7=c.get("price_change_percentage_7d_in_currency") or 0,
            stable=m.get("stable", "usd" in s.lower() and 0.9 < price < 1.1), eth=m.get("eth")))
    listed = [c for c in out if c["id"]]
    if len(listed) >= 60:
        return listed, "CoinMarketCap, prix CoinGecko"
    return out[:100], "CoinGecko (secours)"


# ---------- Marché ----------
BN = "https://data-api.binance.vision/api/v3/"


def binance_klines(symbol, interval, limit):
    rows = get(BN + "klines", {"symbol": symbol, "interval": interval, "limit": limit}, retries=1)
    return [dict(t=r[0], o=float(r[1]), c=float(r[4]), vol=float(r[7]), n=r[8], buy=float(r[10])) for r in rows]


def binance_pairs():
    d = get(BN + "ticker/price")
    return {x["symbol"]: float(x["price"]) for x in d if x["symbol"].endswith("USDT")}


def okx_klines(symbol):
    out = []
    after = {}
    for _ in range(3):
        rows = get("https://www.okx.com/api/v5/market/candles",
                   {"instId": symbol + "-USDT", "bar": "1H", "limit": 300, **after}, retries=1)["data"]
        if not rows:
            break
        out += rows
        after = {"after": rows[-1][0]}
    return [dict(t=int(r[0]), o=float(r[1]), c=float(r[4]), vol=float(r[7]), n=None, buy=None) for r in reversed(out)]


def big_sells(symbol, minutes):
    """Ordres vendeurs au marché, reconstitués : même milliseconde + même sens = même ordre (approximation)."""
    orders = {}
    for t in minutes:
        frm = {"startTime": t, "endTime": t + 59999}
        for _ in range(4):
            rows = get(BN + "aggTrades", {"symbol": symbol, "limit": 1000, **frm}, retries=1)
            rows = [r for r in rows if r["T"] < t + 60000]
            for r in rows:
                if r["m"]:
                    orders[r["T"]] = orders.get(r["T"], 0) + float(r["p"]) * float(r["q"])
            if len(rows) < 1000:
                break
            frm = {"fromId": rows[-1]["a"] + 1}
    return sorted(((v, t) for t, v in orders.items()), reverse=True)[:5]


def okx_contracts():
    d = get("https://www.okx.com/api/v5/public/instruments", {"instType": "SWAP"})["data"]
    return {x["uly"]: float(x["ctVal"]) for x in d if x["instId"].endswith("-USDT-SWAP")}


def okx_open_interest(symbol):
    d = get("https://www.okx.com/api/v5/rubik/stat/contracts/open-interest-volume",
            {"ccy": symbol, "period": "1H"}, retries=1)["data"]
    return [(int(r[0]), float(r[1])) for r in reversed(d)]


def okx_long_liquidations(symbol, ct_val, since):
    """Montant minimal de positions acheteuses liquidées (échantillon OKX seulement)."""
    total, after = 0, {}
    for _ in range(5):
        d = get("https://www.okx.com/api/v5/public/liquidation-orders",
                {"instType": "SWAP", "uly": symbol + "-USDT", "state": "filled", "limit": 100, **after}, retries=1)["data"]
        rows = [x for g in d for x in g["details"]]
        for x in rows:
            if int(x["ts"]) >= since and x["posSide"] == "long":
                total += float(x["sz"]) * ct_val * float(x["bkPx"])
        if len(rows) < 100 or int(rows[-1]["ts"]) < since:
            break
        after = {"after": rows[-1]["ts"]}
    return total


# ---------- Blockchain Ethereum ----------
EXCHANGES = {
    "0x28c6c06298d514db089934071355e5743bf21d60": "Binance", "0x21a31ee1afc51d94c2efccaa2092ad1028285549": "Binance",
    "0xdfd5293d8e347dfe59e90efd55b2956a1343963d": "Binance", "0xf977814e90da44bfa03b6295a0616a897441acec": "Binance",
    "0xa9d1e08c7793af67e9d92fe308d5697fb81d3e43": "Coinbase", "0x71660c4005ba85c37ccec55d0c4493e66fe775d3": "Coinbase",
    "0x2910543af39aba0cd09dbb2d50200b3e800a63d2": "Kraken", "0x6cc5f688a315f3dc28a7781717a9a798a59fda7b": "OKX",
    "0xf89d7b9c864f589bbf53a82105107622b35eaa40": "Bybit", "0x0d0707963952f2fba59dd06f2b425ace40b492fe": "Gate",
    "0x2b5634c42055806a59e9107ed44d43c426e58258": "KuCoin", "0x6262998ced04146fa42253a5c0af90ca02dfd2a3": "Crypto.com",
}
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"


def rpc(method, *params):
    r = get("https://ethereum-rpc.publicnode.com", body={"jsonrpc": "2.0", "id": 1, "method": method, "params": list(params)}, retries=1)
    if "error" in r:
        raise RuntimeError(r["error"].get("message"))
    return r["result"]


def exchange_deposits(token, price, min_usd, hours=6):
    """Gros transferts du jeton vers des portefeuilles d'exchange connus (hors mouvements entre exchanges)."""
    decimals = int(rpc("eth_call", {"to": token, "data": "0x313ce567"}, "latest"), 16)
    head = int(rpc("eth_blockNumber"), 16)
    pad = ["0x" + "0" * 24 + a[2:] for a in EXCHANGES]
    out, step = [], 450
    for start in range(head - hours * 300, head, step):
        for g in rpc("eth_getLogs", {"address": token, "fromBlock": hex(start), "toBlock": hex(min(start + step - 1, head)),
                                     "topics": [TRANSFER, None, pad]}):
            if len(g["topics"]) < 3 or g["data"] in ("0x", ""):
                continue
            frm, to = "0x" + g["topics"][1][26:], "0x" + g["topics"][2][26:]
            usd = int(g["data"][:66], 16) / 10 ** decimals * price
            if usd >= min_usd and frm not in EXCHANGES:
                ago = (head - int(g["blockNumber"], 16)) * 12
                out.append(dict(usd=round(usd), exchange=EXCHANGES[to], t=int(time.time() - ago) * 1000,
                                url="https://etherscan.io/tx/" + g["transactionHash"]))
    return sorted(out, key=lambda x: -x["usd"])


# ---------- Actualités et réseaux ----------
def _rss(raw):
    items = []
    for it in ET.fromstring(raw).iter("item"):
        try:
            t = int(parsedate_to_datetime(it.findtext("pubDate")).timestamp() * 1000)
        except (TypeError, ValueError):
            continue
        title, src = (it.findtext("title") or "").strip(), it.findtext("source")
        if src and title.endswith(" - " + src):
            title = title[:-len(src) - 3]
        items.append(dict(title=title, url=it.findtext("link") or "", source=src or "", t=t))
    return items


def general_news():
    out = []
    for name, url in (("Cointelegraph", "https://cointelegraph.com/rss"), ("Decrypt", "https://decrypt.co/feed")):
        for n in safe(lambda: _rss(fetch(url)), []):
            out.append({**n, "source": name})
    return out


def coin_news(name, symbol):
    return _rss(fetch("https://news.google.com/rss/search",
                      {"q": f'"{name}" {symbol} crypto when:2d', "hl": "en-US", "gl": "US", "ceid": "US:en"}))


def social(name, symbol):
    posts = []
    d = safe(lambda: get(f"https://api.stocktwits.com/api/2/streams/symbol/{urllib.parse.quote(symbol)}.X.json", retries=0), {})
    # Même sigle qu'une autre crypto : on ignore le flux si le nom ne correspond pas
    if name.split()[0].lower() in str((d.get("symbol") or {}).get("title", "")).lower():
        for m in d.get("messages", []):
            s = ((m.get("entities") or {}).get("sentiment") or {}).get("basic")
            t = datetime.fromisoformat(m["created_at"].replace("Z", "+00:00"))
            posts.append(dict(text=m["body"], t=int(t.timestamp() * 1000), label=s))
    d = safe(lambda: get("https://api.bsky.app/xrpc/app.bsky.feed.searchPosts",
                         {"q": f'"{name}" crypto', "limit": 50, "sort": "latest"}, retries=0), {})
    for p in d.get("posts", []):
        t = safe(lambda: datetime.fromisoformat(p["record"]["createdAt"].replace("Z", "+00:00")))
        if t:
            if t.tzinfo is None:
                t = t.replace(tzinfo=timezone.utc)
            posts.append(dict(text=p["record"].get("text", ""), t=int(t.timestamp() * 1000), label=None))
    return posts


def fear_greed():
    d = get("https://api.alternative.me/fng/", {"limit": 1})["data"][0]
    return int(d["value"])
