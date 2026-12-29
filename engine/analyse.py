"""Transforme les mesures brutes en causes probables, notées de 0 à 100, avec leurs preuves."""
import re, statistics as st

H = 3600_000
# (cause, libellé, poids, motif)
NEWS = [
    ("hack", "Piratage ou faille", 95, r"\bhack|exploit(?!s? potential)|\bdrain(ed|s|ing)?\b|breach|stolen|vulnerabilit|rug ?pull|attacker|compromised"),
    ("delisting", "Retrait d'un exchange", 90, r"\bdelist"),
    ("legal", "Justice ou régulation", 80, r"\blawsuit|\bsued?\b|\bsues\b|indict|charged with|\bfraud|\bSEC (charges|probe|investigat)|crackdown|\bban(s|ned)\b|money laundering|sanction(s|ed)\b|\barrest"),
    ("technical", "Panne du réseau", 80, r"\boutage|network halt|chain halt|\bhalted|stops? producing blocks|critical bug|depeg"),
    ("unlock", "Déblocage de jetons", 75, r"token unlock|\bunlocks?\b|vesting|cliff release"),
    ("whale_news", "Vente de baleine signalée", 70, r"\bwhales?\b.*(sell|sold|dump|deposit|offload|transfer|move)|(sell|sold|dump|offload)\w*.*\bwhales?\b|insider sell|(team|foundation|founder)\b.*\b(sells|sold|dumps|dumped|offload)"),
    ("project", "Problème interne au projet", 65, r"resign|steps? down|(?<!ETF )shut(s|ting)? down|layoffs?|bankrupt|insolven|\bdelay(s|ed)\b|token migration|dilution"),
    ("macro", "Contexte économique", 50, r"\bFed\b|interest rates?|tariff|inflation|risk-off|ETF outflow|\bwar\b"),
]
NEWS = [(a, b, c, re.compile(d, re.I)) for a, b, c, d in NEWS]
NEGATED = re.compile(r"\b(no|not|denies|denied|dismiss(ed|es)?|drops? (case|lawsuit)|wins?|recover(s|ed)|refund|prevent(s|ed)?|after last year)\b", re.I)
BEAR = re.compile(r"\b(dump(ing|ed)?|crash(ing|ed)?|scam|rug|sell(ing)?|sold|bearish|short(ing)?|rekt|hack(ed)?|dead|plung\w+|exploit\w*)\b", re.I)
BULL = re.compile(r"\b(bullish|moon|buy(ing)?|bought|pump(ing)?|breakout|long|accumulat\w+|dip buy|undervalued|rally)\b", re.I)


def usd(x):
    for lim, s in ((1e9, "Md$"), (1e6, "M$"), (1e3, "k$")):
        if x >= lim:
            return f"{x / lim:.1f}".replace(".", ",").removesuffix(",0") + " " + s
    return f"{x:.0f} $"


def pct(x, sign=True):
    return (f"{x:+.1f}" if sign else f"{x:.1f}").replace(".", ",").replace("-", "−") + " %"


def clamp(x):
    return int(max(0, min(100, x)))


def mentions(text, name, symbol):
    if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text):
        return True
    return len(symbol) >= 3 and bool(re.search(r"(?<!\w)\$?" + re.escape(symbol) + r"(?!\w)", text))


JUNK = re.compile(r"price (today|prediction)|live price|^convert\b|\bto (USD|EUR|IDR|AED|INR|TRY|GBP)\b|prediction market|price on \w+ \d", re.I)
CONTEXT = re.compile(r"crypto|token|\bcoins?\b|blockchain|altcoin|defi\b|on-?chain|bitcoin|ethereum|stablecoin|mainnet|binance|coinbase|\bL[12]\b|staking|airdrop", re.I)


def relevant(title, name, symbol):
    """Le titre parle bien de cette crypto : « Stable » ou « Sky » sont aussi des mots courants."""
    if JUNK.search(title) or not mentions(title, name, symbol):
        return False
    return bool(CONTEXT.search(title)) or (mentions(title, "\0", symbol) and len(symbol) >= 3)


def third_party(title, name, symbol):
    """Piratage d'une plateforme qui détenait la crypto, et non de la crypto elle-même."""
    s = f"(?:{re.escape(name)}|{re.escape(symbol)})"
    return bool(re.search(rf"\b(in|of|worth of) {s}\b|\b{s}\b.*\b(leave|wallets?|exchange)\b", title, re.I))


def classify(title):
    """Une cause n'est retenue que si le titre l'exprime clairement ; sinon None."""
    if NEGATED.search(title):
        return None
    for cat, label, w, rx in NEWS:
        if rx.search(title):
            return cat, label, w
    return None


def drop_window(k):
    """Fenêtre horaire de la baisse : du plus haut des 24 dernières bougies au plus bas qui suit."""
    last = k[-25:]
    hi = max(range(len(last)), key=lambda i: last[i]["c"])
    if hi == len(last) - 1:
        hi = 0
    after = last[hi + 1:]
    lo = min(range(len(after)), key=lambda i: after[i]["c"])
    # Si le prix a stagné près du sommet, la baisse commence quand il décroche vraiment
    floor = last[hi]["c"] - 0.25 * (last[hi]["c"] - after[lo]["c"])
    first = max([i for i in range(lo) if after[i]["c"] >= floor], default=-1) + 1
    return after[first:lo + 1]


def stats_marche(k):
    """Volume, pression vendeuse, et comparaison avec l'historique propre de la crypto (~41 jours)."""
    if len(k) < 100:
        return None
    w = drop_window(k)
    base = k[:-25]
    r1 = [b["c"] / a["c"] - 1 for a, b in zip(base, base[1:])]
    r24 = [base[i]["c"] / base[i - 24]["c"] - 1 for i in range(24, len(base))]
    med = st.median(x["vol"] for x in base) or 1
    now24 = k[-1]["c"] / k[-25]["c"] - 1
    # La bougie en cours est incomplète : on juge le volume sur le pic, pas sur la moyenne
    peak = max(w, key=lambda x: x["vol"])
    vol = sum(x["vol"] for x in w)
    sell = 1 - sum(x["buy"] for x in w) / vol if vol and w[0]["buy"] is not None else None
    return dict(start=w[0]["t"], end=w[-1]["t"] + H, vol_ratio=peak["vol"] / med, peak_t=peak["t"], volume=vol,
                sell_share=sell, sigma1=st.pstdev(r1) * 100, sigma24=st.pstdev(r24) * 100,
                rarer_than=100 * sum(r > now24 for r in r24) / len(r24))


def causes(coin, m):
    """m : mesures disponibles. Toute clé absente ou None signifie « non mesuré », jamais « zéro »."""
    out = []

    def add(key, label, score, *why):
        if score >= 15:
            out.append(dict(key=key, label=label, score=clamp(score), evidence=[w for w in why if w]))

    drop = min(coin["h24"], coin["h1"], -0.1)
    use24 = coin["h24"] <= coin["h1"]
    mkt = m["market"]["median24" if use24 else "median1"]
    share = mkt / drop if mkt < 0 else 0
    if share > 0.3 and abs(mkt) >= (1.5 if use24 else 0.7):
        add("market", "Tout le marché baisse", 90 * min(1, share),
            f"La moitié du top 100 fait {pct(mkt)} ou pire sur {'24 h' if use24 else '1 h'}",
            f"Bitcoin : {pct(m['market']['btc24' if use24 else 'btc1'])}")

    s = m.get("stats")
    if s:
        big = s["vol_ratio"] >= 2.5
        press = s["sell_share"] is not None and s["sell_share"] >= 0.53
        score = min(60, 14 * (s["vol_ratio"] - 1)) if big else 0
        score += min(35, 500 * (s["sell_share"] - 0.5)) if press else 0
        add("mass_sell", "Vente en masse", score,
            f"Volume jusqu'à {s['vol_ratio']:.1f}× la normale".replace(".", ",") if big else None,
            f"{s['sell_share'] * 100:.0f} % des échanges déclenchés par des vendeurs" if press else None)

    orders, deps = m.get("orders") or [], m.get("deposits") or []
    score, why = 0, []
    if orders and s:
        top = orders[0][0]
        part = top / s["volume"] if s["volume"] else 0
        if top >= 100_000 or (top >= 25_000 and part >= 0.01):
            score = 20 + min(35, part * 1000) + min(20, top / 100_000)
            why.append(f"Un seul ordre de vente d'environ {usd(top)} sur Binance")
    if deps:
        tot = sum(d["usd"] for d in deps)
        score += min(50, 15 + 400 * tot / max(coin["volume"], 1))
        why.append(f"{len(deps)} gros transfert{'s' if len(deps) > 1 else ''} vers des exchanges en 6 h, total {usd(tot)}")
    add("whale", "Vente d'une baleine", score, *why)

    liq, oi = m.get("liquidations"), m.get("oi_change")
    score, why = 0, []
    if oi is not None and oi <= -5:
        score += min(50, 4 * -oi)
        why.append(f"Positions à effet de levier : {pct(oi)} pendant la baisse")
    if liq and liq >= 100_000:
        score += min(40, 10 + liq / 100_000)
        why.append(f"Au moins {usd(liq)} de positions acheteuses liquidées sur OKX")
    add("leverage", "Liquidations en chaîne", score, *why)

    found = {}
    for n in m.get("news") or []:
        c = classify(n["title"])
        if not c:
            continue
        cat, label, w = c
        if cat == "hack" and (coin["symbol"] in ("BTC", "ETH") or third_party(n["title"], coin["name"], coin["symbol"])):
            cat, label, w = "hack_third", "Piratage d'une plateforme tierce", 40
        if cat == "legal" and coin["symbol"] in ("BTC", "ETH"):
            w *= 0.5  # leur nom apparaît dans la plupart des affaires judiciaires du secteur
        n["cause"] = label
        # Une info parue bien après le début de la baisse commente plus qu'elle n'explique
        late = s and n["t"] > s["end"]
        found.setdefault(cat, [label, 0, []])
        f = found[cat]
        f[1] = max(f[1], w * (0.6 if late else 1))
        f[2].append(n)
    for cat, (label, w, items) in found.items():
        srcs = {n["source"] for n in items}
        add(cat, label, w * (1 if len(srcs) > 1 else 0.75),
            f"{len(items)} article{'s' if len(items) > 1 else ''} : « {items[0]['title'][:110]} » ({items[0]['source']})")

    b = m.get("social")
    if b and b["n"] >= 8 and b["bear"] >= 0.6:
        add("social", "Panique sur les réseaux", 20 + 60 * (b["bear"] - 0.5),
            f"{b['bear'] * 100:.0f} % de messages négatifs sur {b['n']} messages orientés")
    return sorted(out, key=lambda c: -c["score"])


def social_stats(posts, since):
    bear = bull = 0
    for p in posts:
        if p["t"] < since:
            continue
        neg = p["label"] == "Bearish" or (not p["label"] and BEAR.search(p["text"]) and not BULL.search(p["text"]))
        pos = p["label"] == "Bullish" or (not p["label"] and BULL.search(p["text"]) and not BEAR.search(p["text"]))
        bear += bool(neg)
        bull += bool(pos)
    n = bear + bull
    return dict(n=n, bear=bear / n) if n else None


def ordinary(coin, stats):
    """Baisse dans les variations habituelles : aucune « raison » particulière à chercher."""
    return bool(stats) and stats["rarer_than"] < 85 and coin["h24"] > -5 and coin["h1"] > -3


def confidence(cs, usual=False):
    if usual:
        return "faible"
    if not cs or cs[0]["score"] < 35:
        return "faible"
    return "élevée" if cs[0]["score"] >= 70 and (len(cs[0]["evidence"]) >= 2 or cs[0]["score"] >= 80) else "moyenne"


def summary(coin, cs, usual=False):
    if usual:
        return "Variation habituelle pour cette crypto, sans événement marquant." if not cs or cs[0]["score"] < 35 else \
            f"Variation habituelle pour cette crypto. Signal le plus visible : {cs[0]['label'].lower()}."
    if not cs or cs[0]["score"] < 25:
        return "Aucune cause nette trouvée dans les sources surveillées."
    t = f"Cause la plus probable : {cs[0]['label'].lower()}. {cs[0]['evidence'][0]}."
    if len(cs) > 1 and cs[1]["score"] >= 35:
        t += f" Facteur associé : {cs[1]['label'].lower()}."
    return t


def should_alert(coin, stats, prev, cfg, now):
    """Alerte si la baisse dépasse le seuil ET sort de l'ordinaire pour cette crypto."""
    if coin["stable"]:
        hit = min(coin["h1"], coin["h24"]) <= -cfg["alerte_stablecoin_pct"]
    else:
        k = cfg["multiple_volatilite"]
        t1 = max(cfg["alerte_baisse_1h_pct"], k * stats["sigma1"] if stats else 0)
        t24 = max(cfg["alerte_baisse_24h_pct"], k * stats["sigma24"] if stats else 0)
        # plafond : une énorme baisse alerte toujours, même sur une crypto très agitée
        hit = coin["h1"] <= -min(t1, 12) or coin["h24"] <= -min(t24, 20)
    if not hit:
        return False
    if prev and now - prev["t"] < cfg["delai_entre_alertes_h"] * H:
        return coin["price"] <= prev["price"] * (1 - cfg["aggravation_pct"] / 100)
    # Même baisse 24 h toujours visible après le délai : ne pas répéter sans nouveau plus bas
    if prev and now - prev["t"] < 24 * H:
        return coin["price"] < prev["price"] * 0.98
    return True
