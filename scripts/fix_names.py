"""
Fix post-ingestion : remplace les nœuds dont name est NULL
par le champ sémantique équivalent du type.

Usage:
    python scripts/fix_names.py           # affiche le plan + demande confirmation
    python scripts/fix_names.py --dry-run # compte sans modifier
    python scripts/fix_names.py --yes     # applique sans demander
"""

import argparse
import os

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

NEO4J_URI      = os.getenv("NEO4J_URI",      "bolt://localhost:7687")
NEO4J_USER     = os.getenv("NEO4J_USER",     "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "password")

# (label, champ_source) — utilisé quand name IS NULL
FIXES = [
    ("Decision",   "enonce"),
    ("Contrainte", "enonce"),
    ("Probleme",   "description"),
    ("Solution",   "description"),
]


def run(dry_run: bool = False, yes: bool = False) -> None:
    from neo4j import GraphDatabase

    driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
    try:
        with driver.session() as session:
            # ── Compter avant ────────────────────────────────────────────────
            print("Nœuds avec name NULL ou vide :")
            counts: dict[str, int] = {}
            for label, field in FIXES:
                result = session.run(
                    f"MATCH (n:{label}) WHERE n.name IS NULL OR n.name = '' RETURN count(n) AS c"
                )
                n = result.single()["c"]
                counts[label] = n
                print(f"  :{label:<12} → {n:>4} nœuds  (sera comblé par n.{field})")

            total = sum(counts.values())
            print(f"\n  Total : {total} nœuds à corriger")

            if dry_run:
                print("\nDRY RUN — aucune modification.")
                return

            if total == 0:
                print("\nRien à corriger.")
                return

            if not yes:
                confirm = input("\nAppliquer les corrections ? [o/N] : ").strip().lower()
                if confirm != "o":
                    print("Annulé.")
                    return

            # ── Appliquer ────────────────────────────────────────────────────
            print()
            for label, field in FIXES:
                result = session.run(f"""
                    MATCH (n:{label})
                    WHERE (n.name IS NULL OR n.name = '') AND n.{field} IS NOT NULL
                    SET n.name = n.{field}
                    RETURN count(n) AS fixed
                """)
                fixed = result.single()["fixed"]
                print(f"  ✓ :{label:<12} → {fixed} nœuds corrigés (name ← {field})")

            # Nœuds encore NULL ou vides après correction (champ source aussi vide)
            remaining = 0
            for label, _ in FIXES:
                r = session.run(
                    f"MATCH (n:{label}) WHERE n.name IS NULL OR n.name = '' RETURN count(n) AS c"
                )
                remaining += r.single()["c"]

            print(f"\n  Nœuds encore NULL : {remaining}"
                  + (" (champ source aussi vide)" if remaining else " ✓"))
    finally:
        driver.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Fix nœuds Neo4j avec name NULL")
    parser.add_argument("--dry-run", action="store_true",
                        help="Compte les nœuds concernés sans modifier")
    parser.add_argument("--yes", action="store_true",
                        help="Applique sans demander confirmation")
    args = parser.parse_args()
    run(dry_run=args.dry_run, yes=args.yes)


if __name__ == "__main__":
    main()
