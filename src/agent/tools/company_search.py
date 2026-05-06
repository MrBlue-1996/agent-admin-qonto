"""French company search via the public recherche-entreprises API."""

import httpx

API_URL = "https://recherche-entreprises.api.gouv.fr/search"


def _compute_tva(siren: str) -> str:
    """Compute French intra-community VAT number from a SIREN."""
    key = (12 + 3 * (int(siren) % 97)) % 97
    return f"FR{key:02d}{siren}"


async def search_company(query: str) -> dict:
    """Search French companies by name or SIREN/SIRET."""
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(API_URL, params={"q": query, "per_page": 5})
            resp.raise_for_status()
    except httpx.HTTPStatusError as exc:
        return {"error": f"API returned {exc.response.status_code}"}
    except httpx.RequestError as exc:
        return {"error": f"Request failed: {exc}"}

    data = resp.json()
    results = data.get("results", [])

    if not results:
        return {"results": [], "message": "Aucune entreprise trouvee."}

    companies = []
    for r in results:
        siren = r.get("siren", "")
        siege = r.get("siege", {})
        siret = siege.get("siret", "")
        adresse = siege.get("adresse", "")

        dirigeants = [
            {"nom": d.get("nom", ""), "prenoms": d.get("prenoms", ""), "qualite": d.get("qualite", "")}
            for d in r.get("dirigeants", [])
        ]

        company = {
            "nom": r.get("nom_complet", ""),
            "siren": siren,
            "siret": siret,
            "adresse": adresse,
            "tva_intracommunautaire": _compute_tva(siren) if siren else "",
            "dirigeants": dirigeants,
        }
        companies.append(company)

    return {"results": companies}
