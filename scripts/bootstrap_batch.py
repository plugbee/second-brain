"""
Phase 1 — Préparation et soumission du batch Anthropic (Messages Batches API).

Lit les conversations filtrées, construit une requête batch par conversation,
soumet via client.messages.batches.create(), sauvegarde le batch_id.

Usage:
    python scripts/bootstrap_batch.py              # soumet le batch complet
    python scripts/bootstrap_batch.py --dry-run    # stats sans soumission
    python scripts/bootstrap_batch.py --limit 50   # batch limité à 50 convs
"""

import argparse
import json
import os
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# ── Paths / Config ────────────────────────────────────────────────────────────

ROOT     = Path(__file__).parent.parent
DATA_DIR = ROOT / "data"
ZIP_DIR  = DATA_DIR / "openai-export" / "User Online Activity"
ZIP_GLOB = "Conversations__*-chatgpt-*.zip"

BATCH_STATE_FILE = DATA_DIR / "batch_state.json"

NEO4J_URI      = os.getenv("NEO4J_URI",      "bolt://localhost:7687")
NEO4J_USER     = os.getenv("NEO4J_USER",     "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "password")

MODEL            = "claude-haiku-4-5-20251001"
MAX_TOKENS_OUT   = 2000

MIN_USER_TURNS   = 1
MIN_EPISODE_CHARS = 400
MAX_MSG_CHARS    = 3000

SKIP_TITLES_EXACT = {"new chat"}
PERSONAL_KEYWORDS = [
    "famille", "achat", "perso ", "adaptat", "péritel", "hdmi",
    "mammifère", "définition de", "apple enfant",
]

# ── Prompt d'extraction batch ─────────────────────────────────────────────────
# Auto-contenu : pas de Graphiti, le modèle doit produire du JSON pur.

BATCH_EXTRACTION_SYSTEM = """\
Tu es un extracteur d'entités structurées pour un Second Brain personnel (utilisateur : fondateur de startups, Paris, FR/EN).

Analyse la conversation fournie et retourne UNIQUEMENT un objet JSON valide. Aucun texte avant ou après.

## Format de sortie

```json
{
  "entities": [
    {
      "type": "<TypeName>",
      "name": "<nom canonique de l'entité>",
      // champs optionnels selon le type (voir ci-dessous)
    }
  ]
}
```

## Types et champs

- **Personne** : role, organisation, relation_with_user, domaine (défaut: "People")
- **Organisation** : type_org, secteur, domaine (défaut: "Partnerships")
- **Venture** : statut, domaine (défaut: "Strategy")
- **Projet** : statut, venture_parent, date_debut (YYYY-MM), date_fin (YYYY-MM), domaine (défaut: "Product")
- **Decision** : enonce, statut (prise/ouverte/abandonnée), contexte, domaine (défaut: "Strategy")
- **Technologie** : categorie, domaine (défaut: "Tech")
- **Probleme** : description, contexte, statut (résolu/ouvert/contourné), domaine (défaut: "Tech")
- **Solution** : description, probleme_resolu, technologie, domaine (défaut: "Tech")
- **Contrainte** : enonce, type_contrainte, domaine (défaut: "Strategy")
- **Unknown** : raw_text, suggested_type, domaine (défaut: "Operations") — UNIQUEMENT si aucun autre type ne convient

## Domaines valides
Strategy, Product, Sales, Marketing, Brand, Finance, Legal, Tech, Operations, People, Customer, Partnerships, Personal

## Règles
- `name` : nom propre ou formulation courte (5 mots max), jamais vide.
- Extraire uniquement les entités explicitement mentionnées.
- Personne et Organisation : noms propres uniquement (pas "un client", "un développeur").
- Si la conversation ne contient aucune entité significative : retourner `{"entities": []}`.
- Format JSON strict, aucun markdown autour, aucune explication.
"""


# ── ZIP + filtrage (même logique que bootstrap_openai.py) ────────────────────

def find_zip() -> Path:
    matches = list(ZIP_DIR.glob(ZIP_GLOB))
    if not matches:
        sys.exit(f"ERROR: aucun ZIP trouvé dans {ZIP_DIR}")
    return matches[0]


def load_all_conversations(zip_path: Path) -> list[dict]:
    seen: dict[str, dict] = {}
    with zipfile.ZipFile(zip_path) as zf:
        json_files = sorted(n for n in zf.namelist()
                            if n.startswith("conversations-") and n.endswith(".json"))
        for name in json_files:
            with zf.open(name) as f:
                for c in json.load(f):
                    seen[c["id"]] = c
    return sorted(seen.values(), key=lambda c: c.get("create_time") or 0)


def _extract_text(msg: dict) -> str:
    parts = (msg.get("content") or {}).get("parts") or []
    chunks = []
    for p in parts:
        if isinstance(p, str):
            chunks.append(p)
        elif isinstance(p, dict) and p.get("content_type") == "text":
            chunks.append(p.get("text", ""))
    return "\n".join(chunks).strip()


def reconstruct_thread(conv: dict) -> list[dict]:
    mapping = conv.get("mapping", {})
    node_id: str | None = conv.get("current_node")
    path: list[dict] = []
    visited: set[str] = set()
    while node_id and node_id not in visited:
        visited.add(node_id)
        node = mapping.get(node_id)
        if not node:
            break
        msg = node.get("message")
        if msg:
            role = (msg.get("author") or {}).get("role", "")
            if role in ("user", "assistant"):
                text = _extract_text(msg)
                if text:
                    path.append({"role": role, "text": text,
                                 "create_time": msg.get("create_time")})
        node_id = node.get("parent")
    path.reverse()
    return path


def filter_result(conv: dict, messages: list[dict]) -> tuple[bool, str]:
    title = (conv.get("title") or "").strip().lower()
    if title in SKIP_TITLES_EXACT:
        return True, "title:new_chat"
    for kw in PERSONAL_KEYWORDS:
        if kw in title:
            return True, f"personal:{kw}"
    if sum(1 for m in messages if m["role"] == "user") < MIN_USER_TURNS:
        return True, "too_short:turns"
    if sum(len(m["text"]) for m in messages) < MIN_EPISODE_CHARS:
        return True, "too_short:chars"
    return False, ""


def format_episode(conv: dict, messages: list[dict]) -> str:
    date_str = (datetime.fromtimestamp(conv["create_time"], tz=timezone.utc).strftime("%Y-%m-%d")
                if conv.get("create_time") else "unknown")
    model = conv.get("default_model_slug") or "unknown"
    lines = [f"Conversation: {conv.get('title', 'sans titre')}",
             f"Date: {date_str} | Modèle: {model}", ""]
    for msg in messages:
        label = "User" if msg["role"] == "user" else "Assistant"
        text = msg["text"]
        if len(text) > MAX_MSG_CHARS:
            text = text[:MAX_MSG_CHARS] + "\n[... tronqué]"
        lines.append(f"{label}: {text}")
        lines.append("")
    return "\n".join(lines)


# ── Batch submission ──────────────────────────────────────────────────────────

def build_requests(to_ingest: list[tuple[dict, list[dict]]]) -> list[dict]:
    """Construit la liste de requêtes au format batch Anthropic."""
    requests = []
    for conv, messages in to_ingest:
        episode_body = format_episode(conv, messages)
        requests.append({
            "custom_id": conv["id"],
            "params": {
                "model": MODEL,
                "max_tokens": MAX_TOKENS_OUT,
                "system": BATCH_EXTRACTION_SYSTEM,
                "messages": [{"role": "user", "content": episode_body}],
            },
        })
    return requests


def submit_batch(to_ingest: list[tuple[dict, list[dict]]]) -> str:
    import anthropic
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    print(f"Construction de {len(to_ingest)} requêtes…")
    requests = build_requests(to_ingest)

    print("Soumission du batch à l'API Anthropic…")
    batch = client.messages.batches.create(requests=requests)

    state = {
        "batch_id": batch.id,
        "submitted_at": datetime.now(tz=timezone.utc).isoformat(),
        "model": MODEL,
        "conversation_count": len(to_ingest),
        "conversation_ids": [conv["id"] for conv, _ in to_ingest],
    }
    BATCH_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    BATCH_STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False))

    return batch.id


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Soumet un batch Anthropic pour extraction d'entités")
    parser.add_argument("--dry-run", action="store_true",
                        help="Affiche les stats sans soumettre")
    parser.add_argument("--limit", type=int, default=0, metavar="N",
                        help="Limiter aux N premières conversations")
    parser.add_argument("--clean", action="store_true",
                        help="Vider Neo4j et supprimer les fichiers d'état avant la soumission")
    args = parser.parse_args()

    if args.clean:
        print("⚠  --clean : suppression de tous les nœuds Neo4j et des fichiers d'état…")
        confirm = input("  Confirmer ? [o/N] : ").strip().lower()
        if confirm != "o":
            print("  Annulé.")
            return
        from neo4j import GraphDatabase
        driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
        try:
            with driver.session() as session:
                session.run("MATCH (n) DETACH DELETE n")
            print("  ✓ Graphe vidé")
        finally:
            driver.close()
        for f in (BATCH_STATE_FILE, DATA_DIR / "batch_ingest_progress.json"):
            if f.exists():
                f.unlink()
                print(f"  ✓ {f.name} supprimé")
        print()

    zip_path = find_zip()
    print(f"ZIP : {zip_path.name}")
    all_convs = load_all_conversations(zip_path)
    print(f"→ {len(all_convs)} conversations chargées\n")

    print("Filtrage…")
    to_ingest: list[tuple[dict, list[dict]]] = []
    skip_reasons: dict[str, int] = {}

    for conv in all_convs:
        messages = reconstruct_thread(conv)
        skip, reason = filter_result(conv, messages)
        if skip:
            skip_reasons[reason] = skip_reasons.get(reason, 0) + 1
        else:
            to_ingest.append((conv, messages))

    print(f"\n{'─'*52}")
    print(f"  Total             : {len(all_convs):>5}")
    print(f"  Skippées          : {sum(skip_reasons.values()):>5}")
    for r, n in sorted(skip_reasons.items(), key=lambda x: -x[1]):
        print(f"    {r}: {n}")
    print(f"  À soumettre       : {len(to_ingest):>5}")
    print(f"{'─'*52}")

    if args.limit and args.limit > 0:
        to_ingest = to_ingest[:args.limit]
        print(f"\n⚠  --limit {args.limit} : batch limité à {len(to_ingest)} conversations.")

    # Estimation coût (Haiku: $0.25/M input, $1.25/M output)
    total_chars = sum(len(format_episode(c, m)) for c, m in to_ingest)
    est_input_tokens = total_chars // 4 + len(to_ingest) * 600  # +600 system prompt
    est_output_tokens = len(to_ingest) * MAX_TOKENS_OUT // 4   # ~25% remplissage moyen
    cost = est_input_tokens / 1e6 * 0.25 + est_output_tokens / 1e6 * 1.25
    print(f"\n  Tokens input estimés  : {est_input_tokens:>10,}")
    print(f"  Tokens output estimés : {est_output_tokens:>10,}")
    print(f"  Coût estimé (Haiku)   : ${cost:>8.3f}  (50% remise batch)")
    print(f"  Coût avec remise      : ${cost * 0.5:>8.3f}\n")

    if args.dry_run:
        print("DRY RUN — batch non soumis.")
        return

    if BATCH_STATE_FILE.exists():
        existing = json.loads(BATCH_STATE_FILE.read_text())
        print(f"⚠  Un batch existe déjà : {existing['batch_id']} ({existing['submitted_at'][:10]})")
        confirm = input("  Écraser et soumettre un nouveau batch ? [o/N] : ").strip().lower()
        if confirm != "o":
            print("  Annulé.")
            return

    batch_id = submit_batch(to_ingest)
    print(f"\n{'═'*52}")
    print(f"  Batch soumis — ID : {batch_id}")
    print(f"  Conversations     : {len(to_ingest)}")
    print(f"  État sauvegardé   : {BATCH_STATE_FILE}")
    print(f"  Résultats dispo   : dans 1–24h (généralement 1–3h)")
    print(f"\n  Demain : python scripts/batch_ingest.py")
    print(f"{'═'*52}\n")


if __name__ == "__main__":
    main()
