# Chutes crypto

Surveille le top 100 CoinMarketCap, estime la cause des fortes baisses et alerte sur iPhone.

- `engine/` : collecte, analyse, alertes (Python, sans dépendance). `python engine/run.py`
- `app/` : application de consultation, à ajouter à l'écran d'accueil
- `config.json` : seuils d'alerte
- `.github/workflows/` : passage automatique toutes les 15 minutes environ, et mise en ligne de l'application
- `tests/` : `python tests/test_engine.py`

Secrets GitHub : `NTFY_TOPIC` (canal privé des alertes), `CMC_API_KEY` (facultatif, clé gratuite CoinMarketCap).

Les causes sont des estimations. Ceci n'est pas un conseil en investissement.
