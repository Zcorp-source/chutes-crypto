import json, sys, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "engine"))
import analyse as A, run as R

H = 3600_000
CFG = json.loads((Path(__file__).resolve().parent.parent / "config.json").read_text("utf-8"))
CALM = dict(median1=0, median24=0.2, btc1=0, btc24=0.1)


def coin(**k):
    return {**dict(name="Solana", symbol="SOL", price=100, h1=-1, h24=-15, d7=-10, volume=1e9, mcap=1e10, stable=False), **k}


def candles(drop=True):
    k = [dict(t=i * H, o=100, c=100 + (i % 3) * .5, vol=1000, n=10, buy=500) for i in range(400)]
    if drop:
        for j, p in ((-3, 95), (-2, 88), (-1, 85)):
            k[j] = dict(t=k[j]["t"], o=100, c=p, vol=6000, n=10, buy=2400)
    return k


class Causes(unittest.TestCase):
    def test_vente_en_masse(self):
        s = A.stats_marche(candles())
        self.assertEqual(s["start"], 397 * H)
        self.assertAlmostEqual(s["sell_share"], .6)
        cs = A.causes(coin(), dict(market=CALM, stats=s))
        self.assertEqual(cs[0]["key"], "mass_sell")

    def test_baleine(self):
        s = {**A.stats_marche(candles()), "vol_ratio": 1, "sell_share": .5, "volume": 5e6}
        cs = A.causes(coin(), dict(market=CALM, stats=s, orders=[(900_000, 1)], deposits=[dict(usd=3e7)]))
        self.assertEqual(cs[0]["key"], "whale")

    def test_marche_general(self):
        cs = A.causes(coin(h24=-8), dict(market=dict(median1=-1, median24=-7, btc1=-1, btc24=-6)))
        self.assertEqual(cs[0]["key"], "market")

    def test_rien_mesure_rien_invente(self):
        cs = A.causes(coin(), dict(market=CALM))
        self.assertEqual(cs, [])
        self.assertIn("Aucune cause", A.summary(coin(), cs))
        self.assertEqual(A.confidence(cs), "faible")

    def test_actualites(self):
        for t, want in (("Solana bridge hacked for $90 million", "hack"), ("Binance to delist SOL pairs", "delisting"),
                        ("SEC charges Solana founder with fraud", "legal"), ("Solana whale sells $40M of SOL", "whale_news"),
                        ("Solana wins lawsuit against regulator", None), ("Solana partners with Visa", None)):
            c = A.classify(t)
            self.assertEqual(c and c[0], want, t)

    def test_piratage_tiers(self):
        n = [dict(title="XRP and SHIB leave Brasil Bitcoin wallets in suspected hack", source="x", t=1)]
        cs = A.causes(coin(name="XRP", symbol="XRP"), dict(market=CALM, news=n))
        self.assertEqual(cs[0]["key"], "hack_third")

    def test_homonymes(self):
        self.assertFalse(A.relevant("Buy These Stocks for a Stable Portfolio", "Stable", "STABLE"))
        self.assertFalse(A.relevant("Kaspa price prediction 2027", "Kaspa", "KAS"))
        self.assertTrue(A.relevant("Kaspa token slides after L2 shutdown", "Kaspa", "KAS"))


class Annuaire(unittest.TestCase):
    def test_noms(self):
        self.assertTrue(R.S.same_name("Gram (prev. Toncoin)", "Toncoin"))
        self.assertTrue(R.S.same_name("XDC Network", "XDC"))
        self.assertFalse(R.S.same_name("Lighter", "Litentry"))


    def test_secours_suit_la_liste_cmc(self):
        meta = {f"C{i}": dict(id=i + 1, name=f"Coin{i}", slug="s", stable=False, eth=None) for i in range(100)}
        raw = [dict(symbol=f"c{i}", name=f"Coin{i}", current_price=1, market_cap_rank=i, total_volume=1, market_cap=1) for i in range(20, 250)]
        def get(url, *a, **k):
            if "coinmarketcap" in url:
                raise RuntimeError("panne simulée")
            return raw
        with mock.patch.object(R.S, "get", get):
            coins, src = R.S.top100(meta)
        self.assertEqual(len(coins), 80)
        self.assertIn("prix CoinGecko", src)


class Alertes(unittest.TestCase):
    S = dict(sigma1=.8, sigma24=3)

    def test_seuils(self):
        f = lambda c, s=self.S, p=None, now=100 * H: A.should_alert(c, s, p, CFG, now)
        self.assertTrue(f(coin()))
        self.assertFalse(f(coin(h24=-5)))
        self.assertFalse(f(coin(h24=-12), dict(sigma1=3, sigma24=6)), "crypto très volatile")
        self.assertTrue(f(coin(h24=-25), dict(sigma1=9, sigma24=20)), "énorme baisse")
        self.assertTrue(f(coin(stable=True, h1=-10.5, h24=-10.5), None), "perte de parité")
        self.assertTrue(f(coin(h1=-10, h24=-2)), "10 % en 1 h")
        self.assertFalse(f(coin(h1=-9.9, h24=-9.9)), "sous 10 %")

    def test_pas_de_repetition(self):
        f = lambda price, h: A.should_alert(coin(price=price), self.S, dict(t=0, price=100), CFG, h * H)
        self.assertFalse(f(99, 1))
        self.assertTrue(f(94, 1))
        self.assertFalse(f(100, 10))
        self.assertTrue(f(100, 25))

    def test_krach_groupe(self):
        ev = [dict(symbol=f"C{i}", name="N", h1=0, h24=-15, summary="s", confidence="faible") for i in range(10)]
        with mock.patch.object(R, "push", return_value=True) as p:
            R.notify(ev, CFG, "https://x/")
        self.assertEqual(p.call_count, 4)
        self.assertTrue(all(e["sent"] for e in ev))

    def test_apprentissage(self):
        o = [dict(symbol="SOL", t=0, price=100, after24=None, cause="whale") for _ in range(10)]
        r = R.learn(o, {"SOL": 110}, 24 * H)
        self.assertEqual(r["whale"], dict(n=10, median=10, up=100))
        self.assertEqual(R.learn([dict(symbol="SOL", t=0, price=100, after24=None, cause="x")], {"SOL": 1}, 90 * H), {})


if __name__ == "__main__":
    unittest.main()
