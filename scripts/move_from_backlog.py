#!/usr/bin/env python3
"""Déplace une idée de BACKLOG.md vers un PRD comme entrée TODO."""

import argparse
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKLOG = ROOT / "BACKLOG.md"
TODO_HEADING = "## TODO depuis le backlog"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("idea_id", help="ID de l'idée, ex: B-042")
    p.add_argument("prd_path", help="chemin vers le PRD cible")
    args = p.parse_args()

    backlog = BACKLOG.read_text()
    pattern = rf"^- \[{re.escape(args.idea_id)}\] .+$"
    m = re.search(pattern, backlog, re.MULTILINE)
    if not m:
        sys.exit(f"ID {args.idea_id} introuvable dans {BACKLOG}")

    line = m.group(0)
    new_backlog = backlog.replace(line + "\n", "", 1)

    prd = Path(args.prd_path)
    if not prd.exists():
        sys.exit(f"PRD introuvable : {prd}")

    today = date.today().isoformat()
    todo_line = f"- {line[2:]} (déplacé le {today})\n"
    prd_text = prd.read_text().rstrip()

    if TODO_HEADING in prd_text:
        prd_text += "\n" + todo_line
    else:
        prd_text += f"\n\n{TODO_HEADING}\n\n{todo_line}"

    if not prd_text.endswith("\n"):
        prd_text += "\n"

    prd.write_text(prd_text)
    BACKLOG.write_text(new_backlog)
    print(f"OK : {args.idea_id} déplacé vers {prd}")


if __name__ == "__main__":
    main()
