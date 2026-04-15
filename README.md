# Anthropic Costs Monitoring

Outil Python simple pour suivre les couts Anthropic et l'usage par cle API/projet.

## Objectif

- `--mode=cost` : suivi financier global en USD
- `--mode=usage-by-api-key` : suivi d'usage par cle API pour une gouvernance `1 cle = 1 projet`

## Prerequis

- Python 3.13+
- une cle Admin Anthropic dans `.env`

## Installation

```powershell
pip install -r backend/requirements.txt
```

## Configuration

Fichier `.env` :

```env
ANTHROPIC_ADMIN_API_KEY=sk-ant-admin...
```

Mapping projet optionnel pour le mode par cle API :

Fichier `api_key_projects.csv` a la racine du repo :

```csv
api_key_id,project_name
key_abc123,proj-eleven-om
key_def456,proj-eleven-sales-agent
```

Sans ce fichier, le reporting reste exploitable mais le `project_name` sera remplace par `api_key_id`.

## Commandes

Lancement interactif avec menu de choix :

```powershell
python backend/anthropic_costs.py
```

Le script propose alors :
- le type de rapport
- la periode : `90 derniers jours` ou plage personnalisee

Diagnostic auth :

```powershell
python backend/anthropic_costs.py --debug-auth
```

Monitoring cout :

```powershell
python backend/anthropic_costs.py --mode=cost
```

Monitoring usage par cle API / projet :

```powershell
python backend/anthropic_costs.py --mode=usage-by-api-key
```

Periode via ligne de commande :

```powershell
python backend/anthropic_costs.py --mode=cost --days=90
python backend/anthropic_costs.py --mode=cost --start=2026-01-01 --end=2026-03-31
python backend/anthropic_costs.py --mode=usage-by-api-key --days=30
```

## Sorties

Mode `cost` :

- `anthropic_costs_detail.csv`
- `anthropic_costs_daily.csv`
- `anthropic_costs_by_model.csv`
- `anthropic_costs_daily.png`
- `anthropic_costs_cumulative.png`
- `anthropic_costs_by_model.png`

Mode `usage-by-api-key` :

- `anthropic_usage_by_api_key_detail.csv`
- `anthropic_usage_by_project_daily.csv`
- `anthropic_usage_by_project_summary.csv`
- `anthropic_usage_by_project.png`

## Gouvernance recommandee

- une cle API par projet ou service
- une convention de nommage stable
- un mapping `api_key_id -> project_name` versionne dans le repo
- pas de mutualisation d'une meme cle entre plusieurs projets
