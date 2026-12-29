"""Un passage complet : classement -> analyse -> alertes -> fichiers lus par l'application."""
import json, os, statistics as st, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sources as S, analyse as A

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(os.environ.get("DATA_DIR", ROOT / "data"))
H = 3600_000


def load(name, default):
    p = OUT / name
    return json.loads(p.read_text("utf-8")) if p.exists() else default


def save(name, obj):
    (OUT / name).write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), "utf-8")


def analyse_coin(c, ctx):
    now, sym = ctx["now"], c["symbol"]
    m = {"market": ctx["market"]}
    pair, k, where = sym + "USDT", None, None
    same = lambda p: p and abs(p / c["price"] - 1) < 0.04  # évite les homonymes de sigle
    if same(ctx["pairs"].get(pair)):
        k, where = S.safe(lambda: S.binance_klines(pair, "1h", 1000)), "Binance"
    if not k and not c["stable"]:
        k, where = S.safe(lambda: S.okx_klines(sym)), "OKX"
        if not k or not same(k[-1]["c"]):
            k = where = None
    s = m["stats"] = A.stats_marche(k) if k else None
    start = s["start"] if s else now - 24 * H
    if s and where == "Binance":
        def orders():
            mins = [x for x in S.binance_klines(pair, "1m", 1000) if s["start"] <= x["t"] <= s["end"]]
            worst = sorted(mins, key=lambda x: x["buy"] - x["vol"])[:3]
            return S.big_sells(pair, [x["t"] for x in worst])
        m["orders"] = S.safe(orders)
    if sym in {u.split("-")[0] for u in ctx["contracts"]} and s:
        oi = S.safe(lambda: S.okx_open_interest(sym), [])
        a = [v for t, v in oi if t <= s["start"]]
        b = [v for t, v in oi if t >= s["end"] - H]
        if a and b and a[-1]:
            m["oi_change"] = (b[0] / a[-1] - 1) * 100
        m["liquidations"] = S.safe(lambda: S.okx_long_liquidations(sym, ctx["contracts"][sym + "-USDT"], start))
    if c.get("eth") and not c["stable"]:
        m["deposits"] = S.safe(lambda: S.exchange_deposits(c["eth"], c["price"], ctx["cfg"]["transfert_baleine_usd"]))
    news = S.safe(lambda: S.coin_news(c["name"], sym), []) + [dict(n) for n in ctx["news"]]
    seen, keep = set(), []
    for n in sorted(news, key=lambda n: -n["t"]):
        key = n["title"].lower()[:60]
        if n["t"] > now - 48 * H and key not in seen and A.relevant(n["title"], c["name"], sym):
            seen.add(key)
            keep.append(n)
    m["news"] = keep
    m["social"] = A.social_stats(S.social(c["name"], sym), now - 24 * H)
    cs = A.causes(c, m)
    usual = A.ordinary(c, s)
    keep.sort(key=lambda n: ("cause" not in n, -n["t"]))
    return dict(
        **{x: c[x] for x in ("id", "name", "symbol", "slug", "rank", "price", "h1", "h24", "d7", "volume", "mcap", "stable")},
        t=now, causes=cs, confidence=A.confidence(cs, usual), summary=A.summary(c, cs, usual), usual=usual,
        start=start if s else None, exchange=where, rarer_than=round(s["rarer_than"]) if s else None,
        spark=[x["c"] for x in k[-49:]] if k else None, news=keep[:6],
        orders=[dict(usd=round(v), t=t) for v, t in (m.get("orders") or [])[:3]],
        deposits=(m.get("deposits") or [])[:4], social=m["social"],
        measured=dict(marché=bool(s), ordres=m.get("orders") is not None, blockchain=m.get("deposits") is not None,
                      levier=m.get("oi_change") is not None, réseaux=bool(m["social"])),
        _stats=s)


def push(title, message, priority, click, tags):
    topic = os.environ.get("NTFY_TOPIC")
    if not topic:
        print("  [alerte non envoyée, NTFY_TOPIC absent]", title)
        return False
    body = dict(topic=topic, title=title, message=message, priority=priority, tags=tags)
    if click:
        body["click"] = click
    return S.safe(lambda: bool(S.get("https://ntfy.sh/", body=body)), False)


def notify(alerts, cfg, app_url):
    """Au-delà de la limite, un message groupé : pas de rafale quand tout le marché plonge."""
    def text(e):
        when = f"{A.pct(e['h1'])} en 1 h" if e["h1"] <= -cfg["alerte_baisse_1h_pct"] else f"{A.pct(e['h24'])} en 24 h"
        return f"{e['name']} ({e['symbol']}) {when}"
    n = cfg["max_alertes_par_passage"]
    solo = alerts if len(alerts) <= n else alerts[:n - 1]
    for e in solo:
        e["sent"] = push(text(e), f"{e['summary']}\nConfiance : {e['confidence']}.", 5 if e["h1"] <= -10 or e["h24"] <= -20 else 4,
                         app_url and f"{app_url}#{e['symbol']}", ["chart_with_downwards_trend"])
    rest = alerts[len(solo):]
    if rest:
        ok = push(f"{len(rest)} autres cryptos en forte baisse", "\n".join(text(e) for e in rest[:12]), 4, app_url, ["warning"])
        for e in rest:
            e["sent"] = ok


def learn(outcomes, prices, now):
    """Suit ce qui s'est passé 24 h après chaque alerte, par cause. Statistique descriptive, pas une prévision."""
    for o in outcomes:
        if o["after24"] is None and now - o["t"] >= 24 * H:
            if now - o["t"] <= 27 * H and o["symbol"] in prices:
                o["after24"] = round((prices[o["symbol"]] / o["price"] - 1) * 100, 2)
            else:
                o["after24"] = "inconnu"
    groups = {}
    for o in outcomes:
        if isinstance(o["after24"], (int, float)):
            groups.setdefault(o["cause"], []).append(o["after24"])
    return {c: dict(n=len(v), median=round(st.median(v), 1), up=round(100 * sum(x > 0 for x in v) / len(v)))
            for c, v in groups.items() if len(v) >= 10}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cfg = json.loads((ROOT / "config.json").read_text("utf-8"))
    now = int(time.time() * 1000)
    state = load("state.json", {"meta": {}, "alerted": {}, "outcomes": []})
    # Annuaire de départ (logos, contrats Ethereum), utile tant que CoinMarketCap n'a pas répondu
    if len(state["meta"]) < 90:
        state["meta"] = json.loads((ROOT / "engine/annuaire.json").read_text("utf-8"))
    coins, src = S.top100(state["meta"])
    print(f"{len(coins)} cryptos via {src}")
    vol = [c for c in coins if not c["stable"]]
    btc = next(c for c in coins if c["symbol"] == "BTC")
    market = dict(median1=st.median(c["h1"] for c in vol), median24=st.median(c["h24"] for c in vol),
                  btc1=btc["h1"], btc24=btc["h24"], down=sum(c["h24"] < 0 for c in vol), total=len(vol))
    ctx = dict(now=now, cfg=cfg, market=market, pairs=S.safe(S.binance_pairs, {}),
               contracts=S.safe(S.okx_contracts, {}), news=S.general_news())
    # On analyse les pires baisses 24 h, plus toute chute brutale sur 1 h ou perte de parité
    worst = sorted(vol, key=lambda c: c["h24"])[:cfg["nb_cryptos_analysees"]]
    sudden = [c for c in coins if c["h1"] <= -cfg["alerte_baisse_1h_pct"] or c["h24"] <= -cfg["alerte_baisse_24h_pct"]
              or (c["stable"] and min(c["h1"], c["h24"]) <= -cfg["alerte_stablecoin_pct"])]
    todo = list({c["symbol"] + c["name"]: c for c in worst + sorted(sudden, key=lambda c: c["h1"])[:20]}.values())
    todo = [c for c in todo if min(c["h1"], c["h24"]) < 0 and c["price"]]
    with ThreadPoolExecutor(8) as ex:
        events = [e for e in ex.map(lambda c: S.safe(lambda: analyse_coin(c, ctx)), todo) if e]
    if todo and not events:
        sys.exit("Aucune analyse n'a abouti")
    events.sort(key=lambda e: e["h24"])
    alerts = [e for e in events if A.should_alert(e, e.pop("_stats"), state["alerted"].get(e["symbol"]), cfg, now)]
    alerts.sort(key=lambda e: min(e["h1"] * 2, e["h24"]))
    notify(alerts, cfg, os.environ.get("APP_URL", ""))
    for e in alerts:
        # Un envoi raté sera retenté au passage suivant
        if e["sent"] or not os.environ.get("NTFY_TOPIC"):
            state["alerted"][e["symbol"]] = dict(t=now, price=e["price"])
            state["outcomes"].append(dict(symbol=e["symbol"], t=now, price=e["price"], after24=None,
                                          cause=e["causes"][0]["key"] if e["causes"] else "unknown"))
    learned = learn(state["outcomes"], {c["symbol"]: c["price"] for c in coins}, now)
    state["outcomes"] = state["outcomes"][-3000:]
    history = (alerts + load("alerts.json", []))[:150]
    save("state.json", state)
    save("alerts.json", history)
    save("latest.json", dict(
        t=now, source=src, market=market, fear=S.safe(S.fear_greed), events=events, learned=learned,
        coins=[{k: c[k] for k in ("id", "name", "symbol", "slug", "rank", "price", "h1", "h24", "d7", "stable")} for c in coins]))
    print(f"{len(events)} baisses analysées, {len(alerts)} alertes")
    for e in events:
        print(f"  {e['symbol']:8} 1h {e['h1']:+6.1f}  24h {e['h24']:+6.1f}  [{e['confidence']}] "
              + ", ".join(f"{c['label']} {c['score']}" for c in e["causes"][:3]))


if __name__ == "__main__":
    main()
