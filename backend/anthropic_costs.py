import os
from typing import Any

import pandas as pd
import requests

API_KEY: str = os.environ["ANTHROPIC_ADMIN_API_KEY"]

BASE_URL = "https://api.anthropic.com/v1/organizations/cost_report"

HEADERS: dict[str, str] = {
    "anthropic-version": "2023-06-01",
    "x-api-key": API_KEY,
}

BASE_PARAMS: list[tuple[str, str]] = [
    ("starting_at", "2026-04-01T00:00:00Z"),
    ("ending_at", "2026-04-10T00:00:00Z"),
    ("group_by[]", "model"),
    ("group_by[]", "description"),
]


def fetch_page(page: str | None = None) -> dict[str, Any]:
    """Récupère une page de données depuis l'API Anthropic.

    Args:
        page: Identifiant de la page suivante, ou None pour la première page.

    Returns:
        Réponse JSON de l'API.
    """
    params = BASE_PARAMS.copy()
    if page is not None:
        params.append(("page", page))

    response = requests.get(BASE_URL, headers=HEADERS, params=params)
    response.raise_for_status()
    return response.json()  # type: ignore[no-any-return]


def main() -> None:
    """Point d'entrée principal : récupère, agrège et exporte les coûts Anthropic."""
    all_rows: list[dict[str, Any]] = []

    data = fetch_page()

    while True:
        for day in data["data"]:
            for r in day["results"]:
                all_rows.append({
                    "date": day["starting_at"][:10],
                    "amount_usd": float(r["amount"]),
                    "model": r["model"],
                    "description": r["description"],
                })

        if not data.get("has_more"):
            break

        data = fetch_page(data["next_page"])

    df = pd.DataFrame(all_rows)
    summary = df.groupby("date")["amount_usd"].sum().reset_index()

    print("\n=== Dépenses par jour ===")
    print(summary)

    print("\n=== TOP dépenses ===")
    print(df.sort_values("amount_usd", ascending=False).head(10))

    df.to_csv("anthropic_costs_detail.csv", index=False)
    summary.to_csv("anthropic_costs_daily.csv", index=False)

    print("\nFichiers exportés :")
    print("- anthropic_costs_detail.csv")
    print("- anthropic_costs_daily.csv")


if __name__ == "__main__":
    main()
