import logging
import os
import sys
from time import sleep
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import pandas as pd
import requests
from dotenv import load_dotenv

# Charge le .env situe a la racine du projet (un niveau au-dessus de backend/)
# override=True evite qu'une ancienne variable d'environnement locale masque la valeur du fichier.
load_dotenv(Path(__file__).parent.parent / ".env", override=True)

API_KEY = os.environ.get("ANTHROPIC_ADMIN_API_KEY", "").strip()
if not API_KEY:
    raise SystemExit(
        "ANTHROPIC_ADMIN_API_KEY n'est pas defini. "
        "Creez un fichier .env a la racine du projet avec "
        "ANTHROPIC_ADMIN_API_KEY=<votre cle_admin> "
        "ou exportez la variable d'environnement avant d'executer le script."
    )

if not API_KEY.startswith("sk-ant-admin"):
    raise SystemExit(
        "ANTHROPIC_ADMIN_API_KEY ne ressemble pas a une cle Admin Anthropic. "
        "L'API /v1/organizations/* exige une cle Admin de la forme sk-ant-admin...."
    )

COST_REPORT_URL = "https://api.anthropic.com/v1/organizations/cost_report"
USAGE_REPORT_URL = "https://api.anthropic.com/v1/organizations/usage_report/messages"
ME_URL = "https://api.anthropic.com/v1/organizations/me"
REQUEST_TIMEOUT_SECONDS = 30
MAX_REQUEST_RETRIES = 3
RETRY_DELAY_SECONDS = 2
DAILY_ALERT_THRESHOLD = 20.0
OUTPUT_DIR = Path(".")
API_KEY_PROJECT_MAP_PATH = OUTPUT_DIR / "api_key_projects.csv"

HEADERS: dict[str, str] = {
    "anthropic-version": "2023-06-01",
    "content-type": "application/json",
    "x-api-key": API_KEY,
}

DETAIL_CSV_PATH = OUTPUT_DIR / "anthropic_costs_detail.csv"
DAILY_CSV_PATH = OUTPUT_DIR / "anthropic_costs_daily.csv"
MODEL_CSV_PATH = OUTPUT_DIR / "anthropic_costs_by_model.csv"
DAILY_PLOT_PATH = OUTPUT_DIR / "anthropic_costs_daily.png"
CUMULATIVE_PLOT_PATH = OUTPUT_DIR / "anthropic_costs_cumulative.png"
MODEL_PLOT_PATH = OUTPUT_DIR / "anthropic_costs_by_model.png"
USAGE_DETAIL_CSV_PATH = OUTPUT_DIR / "anthropic_usage_by_api_key_detail.csv"
USAGE_PROJECT_DAILY_CSV_PATH = OUTPUT_DIR / "anthropic_usage_by_project_daily.csv"
USAGE_PROJECT_SUMMARY_CSV_PATH = OUTPUT_DIR / "anthropic_usage_by_project_summary.csv"
USAGE_PROJECT_PLOT_PATH = OUTPUT_DIR / "anthropic_usage_by_project.png"


logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
LOGGER = logging.getLogger("anthropic_costs")


DEFAULT_LOOKBACK_DAYS = 90


def mask_secret(value: str, visible: int = 8) -> str:
    """Masque une cle tout en gardant un prefixe lisible pour le diagnostic."""
    if len(value) <= visible:
        return "*" * len(value)
    return value[:visible] + "..." + value[-4:]


def coerce_int(value: Any) -> int:
    """Convertit defensivement une valeur numerique potentiellement absente."""
    if value in (None, ""):
        return 0
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        try:
            return int(float(value))
        except ValueError:
            return 0
    if isinstance(value, dict):
        total = 0
        for nested_value in value.values():
            total += coerce_int(nested_value)
        return total
    if isinstance(value, list):
        return sum(coerce_int(item) for item in value)
    return 0


def debug_key_format() -> None:
    """Affiche un diagnostic local sur la cle chargee depuis l'environnement."""
    print("=== Diagnostic cle ===")
    print("Longueur lue :", len(API_KEY))
    print("Prefixe admin :", API_KEY.startswith("sk-ant-admin"))
    print("Espaces parasites :", API_KEY != API_KEY.strip())
    print("Cle masquee :", mask_secret(API_KEY, visible=14))


def prompt_mode_selection() -> str:
    """Affiche un menu interactif de selection du mode."""
    options = {
        "1": "cost",
        "2": "usage-by-api-key",
        "3": "debug-auth",
    }

    print("\n=== Choix du rapport ===")
    print("1. Monitoring cout")
    print("2. Monitoring usage par cle API / projet")
    print("3. Diagnostic auth")

    while True:
        choice = input("Votre choix [1-3] : ").strip()
        if choice in options:
            return options[choice]
        print("Choix invalide. Saisissez 1, 2 ou 3.")


def format_api_datetime(day: date) -> str:
    """Formate une date en datetime UTC compatible avec l'API."""
    return datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def format_period_label(start_date: date, end_date_exclusive: date) -> str:
    """Retourne un libelle de periode lisible en conservant une fin inclusive."""
    return f"{start_date.isoformat()} -> {(end_date_exclusive - timedelta(days=1)).isoformat()}"


def parse_iso_date(value: str) -> date:
    """Parse une date YYYY-MM-DD."""
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise SystemExit(f"Date invalide : {value}. Utilisez le format YYYY-MM-DD.") from exc


def prompt_period_selection() -> tuple[date, date]:
    """Affiche un menu de periode et retourne [start_date, end_date_exclusive]."""
    today_utc = datetime.now(timezone.utc).date()
    default_start = today_utc - timedelta(days=DEFAULT_LOOKBACK_DAYS)
    default_end = today_utc + timedelta(days=1)

    print("\n=== Choix de la periode ===")
    print(f"1. {DEFAULT_LOOKBACK_DAYS} derniers jours")
    print("2. Periode personnalisee")

    while True:
        choice = input("Votre choix [1-2] : ").strip()
        if choice == "1":
            return default_start, default_end
        if choice == "2":
            start_value = input("Date de debut (YYYY-MM-DD) : ").strip()
            end_value = input("Date de fin incluse (YYYY-MM-DD) : ").strip()
            start_date = parse_iso_date(start_value)
            end_date_inclusive = parse_iso_date(end_value)
            if end_date_inclusive < start_date:
                print("La date de fin doit etre superieure ou egale a la date de debut.")
                continue
            return start_date, end_date_inclusive + timedelta(days=1)
        print("Choix invalide. Saisissez 1 ou 2.")


def get_period() -> tuple[date, date]:
    """Retourne la periode d'execution [start_date, end_date_exclusive]."""
    start_value: str | None = None
    end_value: str | None = None
    days_value: str | None = None

    for arg in sys.argv[1:]:
        if arg.startswith("--start="):
            start_value = arg.split("=", 1)[1].strip()
        elif arg.startswith("--end="):
            end_value = arg.split("=", 1)[1].strip()
        elif arg.startswith("--days="):
            days_value = arg.split("=", 1)[1].strip()

    today_utc = datetime.now(timezone.utc).date()

    if days_value is not None:
        try:
            lookback_days = int(days_value)
        except ValueError as exc:
            raise SystemExit("--days doit etre un entier positif.") from exc
        if lookback_days <= 0:
            raise SystemExit("--days doit etre un entier positif.")
        return today_utc - timedelta(days=lookback_days), today_utc + timedelta(days=1)

    if start_value or end_value:
        if not (start_value and end_value):
            raise SystemExit("Utilisez --start et --end ensemble.")
        start_date = parse_iso_date(start_value)
        end_date_inclusive = parse_iso_date(end_value)
        if end_date_inclusive < start_date:
            raise SystemExit("La date de fin doit etre superieure ou egale a la date de debut.")
        return start_date, end_date_inclusive + timedelta(days=1)

    if len(sys.argv) > 1:
        return today_utc - timedelta(days=DEFAULT_LOOKBACK_DAYS), today_utc + timedelta(days=1)

    return prompt_period_selection()


def build_cost_params(start_date: date, end_date_exclusive: date) -> list[tuple[str, str]]:
    """Construit les parametres de l'API de cout."""
    return [
        ("starting_at", format_api_datetime(start_date)),
        ("ending_at", format_api_datetime(end_date_exclusive)),
        ("bucket_width", "1d"),
        ("group_by[]", "description"),
    ]


def build_usage_params(start_date: date, end_date_exclusive: date) -> list[tuple[str, str]]:
    """Construit les parametres de l'API d'usage."""
    return [
        ("starting_at", format_api_datetime(start_date)),
        ("ending_at", format_api_datetime(end_date_exclusive)),
        ("bucket_width", "1d"),
        ("group_by[]", "api_key_id"),
        ("group_by[]", "model"),
    ]


def get_mode() -> str:
    """Retourne le mode d'execution souhaite."""
    for arg in sys.argv[1:]:
        if arg.startswith("--mode="):
            return arg.split("=", 1)[1].strip().lower()
        if arg == "--debug-auth":
            return "debug-auth"
    return prompt_mode_selection()


def validate_admin_access() -> None:
    """Valide l'acces a l'Admin API avant de lancer la collecte."""
    try:
        response = requests.get(ME_URL, headers=HEADERS, timeout=REQUEST_TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise SystemExit(
            "Impossible de joindre l'API Anthropic. Verifiez l'acces reseau, le proxy "
            "et les eventuels blocages firewall avant de relancer."
        ) from exc

    if response.ok:
        payload = response.json()
        LOGGER.info("Organisation Anthropic validee : %s", payload.get("name", "<inconnue>"))
        return

    LOGGER.error("Erreur d'authentification Admin %s : %s", response.status_code, response.text)

    if response.status_code == 401:
        raise SystemExit(
            "La cle Admin est rejetee. Verifiez qu'elle est active, copiee sans espace "
            "et qu'elle provient du bon compte Anthropic."
        )

    if response.status_code == 403:
        raise SystemExit(
            "Le compte n'a pas acces a l'Admin API. Cette API n'est pas disponible "
            "pour un compte individuel sans organisation configuree."
        )

    response.raise_for_status()


def run_auth_diagnostic() -> None:
    """Execute un diagnostic simple du flux d'authentification."""
    start_date, end_date_exclusive = get_period()
    debug_key_format()
    print("\n=== Test organisation ===")
    validate_admin_access()
    print("\n=== Test cost_report ===")
    fetch_paginated_data(
        COST_REPORT_URL,
        build_cost_params(start_date, end_date_exclusive),
        "cost_report",
    )
    print("Acces cost_report valide.")
    print("\n=== Test usage_report/messages ===")
    fetch_paginated_data(
        USAGE_REPORT_URL,
        build_usage_params(start_date, end_date_exclusive),
        "usage_report/messages",
    )
    print("Acces usage_report/messages valide.")


def fetch_paginated_data(
    url: str,
    base_params: list[tuple[str, str]],
    endpoint_name: str,
) -> list[dict[str, Any]]:
    """Recupere toutes les pages d'un endpoint pagine de l'Admin API."""
    page: str | None = None
    page_count = 0
    payloads: list[dict[str, Any]] = []

    while True:
        params = base_params.copy()
        if page is not None:
            params.append(("page", page))

        response: requests.Response | None = None
        last_exception: requests.RequestException | None = None
        for attempt in range(1, MAX_REQUEST_RETRIES + 1):
            try:
                response = requests.get(
                    url,
                    headers=HEADERS,
                    params=params,
                    timeout=REQUEST_TIMEOUT_SECONDS,
                )
                last_exception = None
                break
            except requests.RequestException as exc:
                last_exception = exc
                LOGGER.warning(
                    "%s - tentative %s/%s en echec : %s",
                    endpoint_name,
                    attempt,
                    MAX_REQUEST_RETRIES,
                    exc,
                )
                if attempt < MAX_REQUEST_RETRIES:
                    sleep(RETRY_DELAY_SECONDS)

        if response is None:
            raise SystemExit(
                f"La collecte {endpoint_name} a echoue a cause d'un probleme reseau. "
                "Verifiez l'acces a api.anthropic.com puis relancez le script."
            ) from last_exception

        if not response.ok:
            LOGGER.error(
                "Erreur HTTP %s sur %s : %s",
                response.status_code,
                endpoint_name,
                response.text,
            )
            response.raise_for_status()

        payload = response.json()
        payloads.append(payload)
        page_count += 1
        LOGGER.info("%s - page %s recuperee", endpoint_name, page_count)

        if not payload.get("has_more"):
            break

        page = payload.get("next_page")
        if not page:
            LOGGER.warning("%s: has_more=true mais next_page absent. Arret defensif.", endpoint_name)
            break

    return payloads


def fetch_cost_data(start_date: date, end_date_exclusive: date) -> pd.DataFrame:
    """Recupere toutes les pages de couts et retourne un DataFrame detaille."""
    LOGGER.info(
        "Debut de la collecte des couts Anthropic sur la periode %s",
        format_period_label(start_date, end_date_exclusive),
    )
    all_rows: list[dict[str, Any]] = []

    for payload in fetch_paginated_data(
        COST_REPORT_URL,
        build_cost_params(start_date, end_date_exclusive),
        "cost_report",
    ):
        for bucket in payload.get("data", []):
            for result in bucket.get("results", []):
                amount_usd = float(result.get("amount", 0.0)) / 100.0
                all_rows.append(
                    {
                        "date": bucket["starting_at"][:10],
                        "amount_usd": amount_usd,
                        "model": result.get("model", "unknown"),
                        "token_type": result.get("token_type", "unknown"),
                        "description": result.get("description", ""),
                    }
                )

    if not all_rows:
        raise SystemExit("Aucune donnee retournee pour la periode.")

    df = pd.DataFrame(all_rows)
    df["date"] = pd.to_datetime(df["date"])
    df["amount_usd"] = pd.to_numeric(df["amount_usd"], errors="coerce").fillna(0.0)
    df["model"] = df["model"].fillna("unknown")
    df["token_type"] = df["token_type"].fillna("unknown")
    df["description"] = df["description"].fillna("")
    df = df.sort_values(["date", "amount_usd"], ascending=[True, False]).reset_index(drop=True)

    LOGGER.info("%s lignes detaillees de couts collectees", len(df))
    return df


def process_cost_data(df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Construit les agregats de monitoring a partir du detail de cout."""
    daily = df.groupby("date", as_index=False)["amount_usd"].sum().sort_values("date")
    daily["amount_usd"] = daily["amount_usd"].round(4)
    daily["cumulative_amount_usd"] = daily["amount_usd"].cumsum().round(4)

    by_model = (
        df.groupby("model", as_index=False)["amount_usd"]
        .sum()
        .sort_values("amount_usd", ascending=False)
    )
    by_model["amount_usd"] = by_model["amount_usd"].round(4)

    by_token_type = (
        df.groupby("token_type", as_index=False)["amount_usd"]
        .sum()
        .sort_values("amount_usd", ascending=False)
    )
    by_token_type["amount_usd"] = by_token_type["amount_usd"].round(4)

    top_lines = df.sort_values("amount_usd", ascending=False).head(10).copy()
    top_lines["date"] = top_lines["date"].dt.strftime("%Y-%m-%d")
    top_lines["amount_usd"] = top_lines["amount_usd"].round(4)

    most_expensive_day = daily.sort_values("amount_usd", ascending=False).head(1).copy()
    most_expensive_day["date"] = most_expensive_day["date"].dt.strftime("%Y-%m-%d")

    alerts = daily[daily["amount_usd"] > DAILY_ALERT_THRESHOLD].copy()
    alerts["date"] = alerts["date"].dt.strftime("%Y-%m-%d")

    return {
        "detail": df.copy(),
        "daily": daily,
        "by_model": by_model,
        "by_token_type": by_token_type,
        "top_lines": top_lines,
        "most_expensive_day": most_expensive_day,
        "alerts": alerts,
    }


def export_cost_data(outputs: dict[str, pd.DataFrame]) -> None:
    """Exporte les CSV de monitoring cout."""
    detail = outputs["detail"].copy()
    daily = outputs["daily"].copy()
    by_model = outputs["by_model"].copy()

    detail["date"] = detail["date"].dt.strftime("%Y-%m-%d")
    daily["date"] = daily["date"].dt.strftime("%Y-%m-%d")

    detail.to_csv(DETAIL_CSV_PATH, index=False)
    daily.to_csv(DAILY_CSV_PATH, index=False)
    by_model.to_csv(MODEL_CSV_PATH, index=False)

    LOGGER.info("CSV exportes : %s, %s, %s", DETAIL_CSV_PATH, DAILY_CSV_PATH, MODEL_CSV_PATH)


def plot_cost_data(outputs: dict[str, pd.DataFrame]) -> None:
    """Genere les graphiques de monitoring cout."""
    daily = outputs["daily"]
    by_model = outputs["by_model"]

    plt.style.use("default")

    daily_dates = pd.to_datetime(daily["date"])

    fig, ax = plt.subplots(figsize=(10, 5))
    ax.plot(daily_dates, daily["amount_usd"], marker="o", linewidth=2)
    ax.set_title("Depenses Anthropic par jour")
    ax.set_xlabel("Date")
    ax.set_ylabel("USD")
    ax.grid(alpha=0.3)
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(DAILY_PLOT_PATH, dpi=160)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(10, 5))
    ax.plot(daily_dates, daily["cumulative_amount_usd"], marker="o", linewidth=2, color="darkgreen")
    ax.set_title("Cumul des depenses Anthropic")
    ax.set_xlabel("Date")
    ax.set_ylabel("USD")
    ax.grid(alpha=0.3)
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(CUMULATIVE_PLOT_PATH, dpi=160)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(12, 6))
    ax.bar(by_model["model"], by_model["amount_usd"], color="steelblue")
    ax.set_title("Repartition des depenses par modele")
    ax.set_xlabel("Modele")
    ax.set_ylabel("USD")
    ax.tick_params(axis="x", rotation=45)
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(MODEL_PLOT_PATH, dpi=160)
    plt.close(fig)

    LOGGER.info(
        "Graphiques exportes : %s, %s, %s",
        DAILY_PLOT_PATH,
        CUMULATIVE_PLOT_PATH,
        MODEL_PLOT_PATH,
    )


def print_cost_summary(outputs: dict[str, pd.DataFrame]) -> None:
    """Affiche un resume console exploitable pour les couts."""
    detail = outputs["detail"]
    daily = outputs["daily"]
    by_model = outputs["by_model"]
    by_token_type = outputs["by_token_type"]
    top_lines = outputs["top_lines"]
    most_expensive_day = outputs["most_expensive_day"]
    alerts = outputs["alerts"]

    total_spend = float(detail["amount_usd"].sum())
    average_daily_spend = float(daily["amount_usd"].mean())
    top_model = by_model.iloc[0] if not by_model.empty else None
    most_expensive = most_expensive_day.iloc[0] if not most_expensive_day.empty else None

    print("\n=== Resume monitoring Anthropic ===")
    print(f"Total depense : ${total_spend:.4f}")
    print(f"Moyenne par jour : ${average_daily_spend:.4f}")
    if top_model is not None:
        print(f"Top modele : {top_model['model']} (${top_model['amount_usd']:.4f})")
    if most_expensive is not None:
        print(f"Jour le plus couteux : {most_expensive['date']} (${most_expensive['amount_usd']:.4f})")

    print("\n=== Depenses par jour (USD) ===")
    display_daily = daily.copy()
    display_daily["date"] = pd.to_datetime(display_daily["date"]).dt.strftime("%Y-%m-%d")
    print(display_daily.to_string(index=False))

    print("\n=== Depenses par modele (USD) ===")
    print(by_model.to_string(index=False))

    print("\n=== Depenses par type de token (USD) ===")
    print(by_token_type.to_string(index=False))

    print("\n=== Top 10 lignes de depense ===")
    print(top_lines.to_string(index=False))

    if alerts.empty:
        print(f"\nAucune alerte journaliere au-dessus de ${DAILY_ALERT_THRESHOLD:.2f}.")
    else:
        print(f"\nWARNING: seuil journalier depasse (${DAILY_ALERT_THRESHOLD:.2f})")
        print(alerts[["date", "amount_usd"]].to_string(index=False))


def load_project_mapping() -> pd.DataFrame:
    """Charge un mapping optionnel api_key_id -> project_name."""
    if not API_KEY_PROJECT_MAP_PATH.exists():
        LOGGER.info(
            "Aucun mapping projet detecte (%s). Les exports resteront relies a api_key_id.",
            API_KEY_PROJECT_MAP_PATH,
        )
        return pd.DataFrame(columns=["api_key_id", "project_name"])

    mapping = pd.read_csv(API_KEY_PROJECT_MAP_PATH)
    required_columns = {"api_key_id", "project_name"}
    if not required_columns.issubset(mapping.columns):
        raise SystemExit(
            "Le fichier api_key_projects.csv doit contenir les colonnes api_key_id et project_name."
        )

    mapping = mapping[["api_key_id", "project_name"]].copy()
    mapping["api_key_id"] = mapping["api_key_id"].astype(str).str.strip()
    mapping["project_name"] = mapping["project_name"].astype(str).str.strip()
    mapping = mapping[mapping["api_key_id"] != ""].drop_duplicates(subset=["api_key_id"], keep="last")
    LOGGER.info("%s correspondances api_key_id -> projet chargees", len(mapping))
    return mapping


def fetch_usage_by_api_key_data(start_date: date, end_date_exclusive: date) -> pd.DataFrame:
    """Recupere l'usage des messages groupe par api_key_id et modele."""
    LOGGER.info(
        "Debut de la collecte usage_report/messages par api_key_id sur la periode %s",
        format_period_label(start_date, end_date_exclusive),
    )
    all_rows: list[dict[str, Any]] = []

    for payload in fetch_paginated_data(
        USAGE_REPORT_URL,
        build_usage_params(start_date, end_date_exclusive),
        "usage_report/messages",
    ):
        for bucket in payload.get("data", []):
            for result in bucket.get("results", []):
                uncached_input_tokens = coerce_int(result.get("uncached_input_tokens", 0))
                cached_input_tokens = coerce_int(result.get("cached_input_tokens", 0))
                cache_creation_input_tokens = coerce_int(result.get("cache_creation_input_tokens", 0))
                output_tokens = coerce_int(result.get("output_tokens", 0))
                server_tool_use = coerce_int(result.get("server_tool_use", 0))
                all_rows.append(
                    {
                        "date": bucket["starting_at"][:10],
                        "api_key_id": result.get("api_key_id", "unknown"),
                        "model": result.get("model", "unknown"),
                        "workspace_id": result.get("workspace_id", ""),
                        "uncached_input_tokens": uncached_input_tokens,
                        "cached_input_tokens": cached_input_tokens,
                        "cache_creation_input_tokens": cache_creation_input_tokens,
                        "output_tokens": output_tokens,
                        "server_tool_use": server_tool_use,
                        "total_tokens": (
                            uncached_input_tokens
                            + cached_input_tokens
                            + cache_creation_input_tokens
                            + output_tokens
                        ),
                    }
                )

    if not all_rows:
        raise SystemExit("Aucune donnee d'usage retournee pour la periode.")

    df = pd.DataFrame(all_rows)
    df["date"] = pd.to_datetime(df["date"])

    numeric_columns = [
        "uncached_input_tokens",
        "cached_input_tokens",
        "cache_creation_input_tokens",
        "output_tokens",
        "server_tool_use",
        "total_tokens",
    ]
    for column in numeric_columns:
        df[column] = pd.to_numeric(df[column], errors="coerce").fillna(0).astype(int)

    df["api_key_id"] = df["api_key_id"].fillna("unknown").astype(str)
    df["model"] = df["model"].fillna("unknown").astype(str)
    df["workspace_id"] = df["workspace_id"].fillna("").astype(str)

    mapping = load_project_mapping()
    df = df.merge(mapping, on="api_key_id", how="left")
    df["project_name"] = df["project_name"].fillna(df["api_key_id"])

    df = df.sort_values(["date", "project_name", "model"], ascending=[True, True, True]).reset_index(drop=True)
    LOGGER.info("%s lignes detaillees d'usage collectees", len(df))
    return df


def process_usage_by_api_key_data(df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Construit les agregats d'usage par projet/cle API."""
    project_daily = (
        df.groupby(["date", "project_name"], as_index=False)[
            [
                "uncached_input_tokens",
                "cached_input_tokens",
                "cache_creation_input_tokens",
                "output_tokens",
                "server_tool_use",
                "total_tokens",
            ]
        ]
        .sum()
        .sort_values(["date", "total_tokens"], ascending=[True, False])
    )

    project_summary = (
        df.groupby(["project_name", "api_key_id"], as_index=False)[
            [
                "uncached_input_tokens",
                "cached_input_tokens",
                "cache_creation_input_tokens",
                "output_tokens",
                "server_tool_use",
                "total_tokens",
            ]
        ]
        .sum()
        .sort_values("total_tokens", ascending=False)
    )

    top_projects = project_summary.head(10).copy()

    busiest_day = (
        project_daily.groupby("date", as_index=False)["total_tokens"]
        .sum()
        .sort_values("total_tokens", ascending=False)
        .head(1)
        .copy()
    )
    busiest_day["date"] = busiest_day["date"].dt.strftime("%Y-%m-%d")

    return {
        "detail": df.copy(),
        "project_daily": project_daily,
        "project_summary": project_summary,
        "top_projects": top_projects,
        "busiest_day": busiest_day,
    }


def export_usage_by_api_key_data(outputs: dict[str, pd.DataFrame]) -> None:
    """Exporte les CSV de monitoring par cle API/projet."""
    detail = outputs["detail"].copy()
    project_daily = outputs["project_daily"].copy()
    project_summary = outputs["project_summary"].copy()

    detail["date"] = detail["date"].dt.strftime("%Y-%m-%d")
    project_daily["date"] = project_daily["date"].dt.strftime("%Y-%m-%d")

    detail.to_csv(USAGE_DETAIL_CSV_PATH, index=False)
    project_daily.to_csv(USAGE_PROJECT_DAILY_CSV_PATH, index=False)
    project_summary.to_csv(USAGE_PROJECT_SUMMARY_CSV_PATH, index=False)

    LOGGER.info(
        "CSV exportes : %s, %s, %s",
        USAGE_DETAIL_CSV_PATH,
        USAGE_PROJECT_DAILY_CSV_PATH,
        USAGE_PROJECT_SUMMARY_CSV_PATH,
    )


def plot_usage_by_api_key_data(outputs: dict[str, pd.DataFrame]) -> None:
    """Genere un graphique de synthese par projet."""
    project_summary = outputs["project_summary"].head(10)

    fig, ax = plt.subplots(figsize=(12, 6))
    ax.bar(project_summary["project_name"], project_summary["total_tokens"], color="darkorange")
    ax.set_title("Usage Anthropic par projet / cle API")
    ax.set_xlabel("Projet")
    ax.set_ylabel("Total tokens")
    ax.tick_params(axis="x", rotation=45)
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(USAGE_PROJECT_PLOT_PATH, dpi=160)
    plt.close(fig)

    LOGGER.info("Graphique exporte : %s", USAGE_PROJECT_PLOT_PATH)


def print_usage_by_api_key_summary(outputs: dict[str, pd.DataFrame]) -> None:
    """Affiche un resume console exploitable pour le mode par cle API."""
    detail = outputs["detail"]
    project_daily = outputs["project_daily"]
    project_summary = outputs["project_summary"]
    top_projects = outputs["top_projects"]
    busiest_day = outputs["busiest_day"]

    total_tokens = int(detail["total_tokens"].sum())
    total_output_tokens = int(detail["output_tokens"].sum())
    top_project = project_summary.iloc[0] if not project_summary.empty else None
    busiest = busiest_day.iloc[0] if not busiest_day.empty else None

    print("\n=== Resume usage par cle API / projet ===")
    print(f"Total tokens : {total_tokens}")
    print(f"Total output tokens : {total_output_tokens}")
    if top_project is not None:
        print(
            f"Top projet : {top_project['project_name']} "
            f"({top_project['total_tokens']} tokens, cle {top_project['api_key_id']})"
        )
    if busiest is not None:
        print(f"Jour le plus charge : {busiest['date']} ({int(busiest['total_tokens'])} tokens)")

    print("\n=== Usage par projet / cle API ===")
    print(project_summary.to_string(index=False))

    print("\n=== Usage quotidien par projet ===")
    display_daily = project_daily.copy()
    display_daily["date"] = pd.to_datetime(display_daily["date"]).dt.strftime("%Y-%m-%d")
    print(display_daily.to_string(index=False))

    print("\n=== Top projets ===")
    print(top_projects.to_string(index=False))


def run_cost_mode(start_date: date, end_date_exclusive: date) -> None:
    """Execute le pipeline historique de monitoring cout."""
    detail_df = fetch_cost_data(start_date, end_date_exclusive)
    outputs = process_cost_data(detail_df)
    export_cost_data(outputs)
    plot_cost_data(outputs)
    print_cost_summary(outputs)


def run_usage_by_api_key_mode(start_date: date, end_date_exclusive: date) -> None:
    """Execute le pipeline de monitoring usage par cle API/projet."""
    usage_df = fetch_usage_by_api_key_data(start_date, end_date_exclusive)
    outputs = process_usage_by_api_key_data(usage_df)
    export_usage_by_api_key_data(outputs)
    plot_usage_by_api_key_data(outputs)
    print_usage_by_api_key_summary(outputs)


def main() -> None:
    """Point d'entree principal : collecte, analyse, exporte et trace les rapports."""
    mode = get_mode()

    if mode == "debug-auth":
        run_auth_diagnostic()
        return

    start_date, end_date_exclusive = get_period()
    LOGGER.info("Cle Admin chargee : %s", mask_secret(API_KEY, visible=16))
    validate_admin_access()

    if mode == "cost":
        run_cost_mode(start_date, end_date_exclusive)
        return

    if mode == "usage-by-api-key":
        run_usage_by_api_key_mode(start_date, end_date_exclusive)
        return

    raise SystemExit(
        "Mode invalide. Utilisez --mode=cost ou --mode=usage-by-api-key."
    )


if __name__ == "__main__":
    main()
