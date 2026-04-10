# Changelog

## [1.0.0] — 2026-04-10

### Added
- Script `backend/anthropic_costs.py` : récupération paginée des coûts via l'API Admin Anthropic
- Agrégation par jour et export CSV (`anthropic_costs_detail.csv`, `anthropic_costs_daily.csv`)
- Groupement par `model` et `description`
- `requirements.txt` avec versions figées
- `.env.example` pour la configuration de la clé API
- `.gitignore` adapté (exclut `.env` et les CSV générés)
