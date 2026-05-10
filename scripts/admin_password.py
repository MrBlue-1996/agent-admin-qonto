#!/usr/bin/env python3
"""Génère un hash scrypt pour le mot de passe admin du dashboard.

Usage :
    python scripts/admin_password.py <mot-de-passe>
    # ou en interactif (recommandé : pas de mot de passe dans l'historique shell)
    python scripts/admin_password.py

Sortie : la ligne `ADMIN_PASSWORD_HASH=...` à coller dans le `.env` du serveur.
"""

import getpass
import sys

from src.dashboard.admin_auth import hash_password


def main() -> int:
    if len(sys.argv) > 2:
        print(__doc__, file=sys.stderr)
        return 2

    if len(sys.argv) == 2:
        plaintext = sys.argv[1]
    else:
        plaintext = getpass.getpass("Mot de passe admin : ")
        confirm = getpass.getpass("Confirmer : ")
        if plaintext != confirm:
            print("Les deux saisies ne correspondent pas.", file=sys.stderr)
            return 1

    if len(plaintext) < 10:
        print(
            "Mot de passe trop court (minimum 10 caractères recommandés).",
            file=sys.stderr,
        )
        return 1

    hashed = hash_password(plaintext)
    print()
    print("Ajoute ces deux lignes dans ton .env (ou modifie celles existantes) :")
    print()
    print('ADMIN_EMAIL="<ton-email>"')
    print(f'ADMIN_PASSWORD_HASH="{hashed}"')
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
