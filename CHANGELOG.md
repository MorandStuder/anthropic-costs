# Changelog

## [1.1.0] - 2026-04-15

### Added
- Mode `--mode=usage-by-api-key` dans `backend/anthropic_costs.py`
- Exports `anthropic_usage_by_api_key_detail.csv`, `anthropic_usage_by_project_daily.csv` et `anthropic_usage_by_project_summary.csv`
- Graphique `anthropic_usage_by_project.png`
- Support d'un mapping local `api_key_projects.csv` pour traduire `api_key_id -> project_name`
- `README.md` avec les commandes d'installation et d'execution
- `api_key_projects.example.csv` comme exemple de gouvernance projet

### Changed
- Chargement du `.env` avec `override=True` pour eviter les conflits de session
- Structuration du script en deux modes : suivi des couts et suivi d'usage par cle API
- `.gitignore` etendu pour exclure les PNG et le mapping local non versionne

## [1.0.0] - 2026-04-10

### Added
- Script `backend/anthropic_costs.py` pour recuperer les couts Anthropic via l'Admin API
- Aggregation journaliere et exports CSV des couts
- Visualisations matplotlib pour les depenses
- Mode `--debug-auth` pour isoler les problemes de cle ou d'organisation
