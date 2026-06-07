"""
Bootstrap script: ingest OpenAI conversation export into Neo4j via Graphiti.

Usage:
    python scripts/bootstrap_openai.py              # ingestion live
    python scripts/bootstrap_openai.py --dry-run    # estimation coût seulement
    python scripts/bootstrap_openai.py --resume     # reprendre depuis le checkpoint
    python scripts/bootstrap_openai.py --verbose    # affiche les entités extraites par conversation
    python scripts/bootstrap_openai.py --limit 50   # snapshot des 50 premières conversations
    python scripts/bootstrap_openai.py --limit 50 --verbose  # snapshot avec détail entités
"""

import argparse
import asyncio
import json
import os
import sys
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # optional in dry-run

# ── Paths ─────────────────────────────────────────────────────────────────────

ROOT = Path(__file__).parent.parent
DATA_DIR = ROOT / "data"
ZIP_DIR = DATA_DIR / "openai-export" / "User Online Activity"
ZIP_GLOB = "Conversations__*-chatgpt-*.zip"
PROGRESS_FILE = DATA_DIR / "bootstrap_progress.json"

# ── Config ────────────────────────────────────────────────────────────────────

NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "password")

BATCH_SIZE = 50
MIN_USER_TURNS = 1        # at least one user message
MIN_EPISODE_CHARS = 400   # total chars across all messages (filters trivial one-liners)
MAX_MSG_CHARS = 3000      # per-message truncation to avoid oversized episodes

EPISODE_SLEEP_S = 60      # pause entre épisodes — overridable via --delay
RATE_LIMIT_SLEEP_S = 30   # backoff sur 429 ITPM
MAX_RETRIES = 3           # tentatives max par épisode avant abandon

# Exact title matches to skip (normalised to lowercase)
SKIP_TITLES_EXACT = {"new chat"}

# Skip if any of these substrings appear in the title (case-insensitive)
PERSONAL_KEYWORDS = [
    "famille", "achat", "perso ", "adaptat", "péritel", "hdmi",
    "mammifère", "définition de", "apple enfant",
]

# Claude Haiku pricing ($/1M tokens) — used for dry-run estimate
HAIKU_INPUT_PRICE_PER_M = 0.25
HAIKU_OUTPUT_PRICE_PER_M = 1.25
AVG_OUTPUT_TOKENS_PER_CALL = 500
LLM_CALLS_PER_EPISODE = 2   # Graphiti: extraction + dedup/resolution passes


# ── ZIP loading ───────────────────────────────────────────────────────────────

def find_zip() -> Path:
    matches = list(ZIP_DIR.glob(ZIP_GLOB))
    if not matches:
        sys.exit(f"ERROR: no conversations ZIP found in {ZIP_DIR}")
    return matches[0]


def load_all_conversations(zip_path: Path) -> list[dict]:
    """Load all conversations-00X.json from the ZIP, deduplicate, sort by create_time."""
    seen: dict[str, dict] = {}

    with zipfile.ZipFile(zip_path) as zf:
        json_files = sorted(
            n for n in zf.namelist()
            if n.startswith("conversations-") and n.endswith(".json")
        )
        print(f"ZIP: {zip_path.name}")
        print(f"Fichiers JSON trouvés : {len(json_files)}\n")

        for name in json_files:
            with zf.open(name) as f:
                batch = json.load(f)
            new = sum(1 for c in batch if c["id"] not in seen)
            for c in batch:
                seen[c["id"]] = c
            print(f"  {name}: {len(batch)} conversations ({new} nouvelles, {len(seen)} total)")

    sorted_convs = sorted(seen.values(), key=lambda c: c.get("create_time") or 0)
    print(f"\n→ {len(sorted_convs)} conversations uniques, triées chronologiquement\n")
    return sorted_convs


# ── Thread reconstruction ─────────────────────────────────────────────────────

def reconstruct_thread(conv: dict) -> list[dict]:
    """
    Walk UP from current_node through parents to reconstruct the active branch,
    collecting only user/assistant messages with non-empty text.
    Returns messages in chronological order (oldest first).
    """
    mapping = conv.get("mapping", {})
    current_node_id = conv.get("current_node")
    if not current_node_id or not mapping:
        return []

    path: list[dict] = []
    visited: set[str] = set()
    node_id: str | None = current_node_id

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
                    model = (
                        (msg.get("metadata") or {}).get("model_slug")
                        or conv.get("default_model_slug")
                        or "unknown"
                    )
                    path.append({
                        "role": role,
                        "text": text,
                        "model": model,
                        "create_time": msg.get("create_time"),
                    })

        node_id = node.get("parent")

    path.reverse()
    return path


def _extract_text(msg: dict) -> str:
    """Extract plain text from a message's content parts."""
    content = msg.get("content") or {}
    parts = content.get("parts") or []
    chunks: list[str] = []
    for part in parts:
        if isinstance(part, str):
            chunks.append(part)
        elif isinstance(part, dict):
            # tool_result, image_asset, etc. — skip non-text
            if part.get("content_type") == "text":
                chunks.append(part.get("text", ""))
    return "\n".join(chunks).strip()


# ── Filtering ─────────────────────────────────────────────────────────────────

def filter_result(conv: dict, messages: list[dict]) -> tuple[bool, str]:
    """
    Returns (should_skip, reason).
    Keep this function pure — no side effects.
    """
    title = (conv.get("title") or "").strip()
    title_lower = title.lower()

    if title_lower in SKIP_TITLES_EXACT:
        return True, "title:new_chat"

    for kw in PERSONAL_KEYWORDS:
        if kw in title_lower:
            return True, f"personal:{kw}"

    user_turns = sum(1 for m in messages if m["role"] == "user")
    if user_turns < MIN_USER_TURNS:
        return True, f"too_short:{user_turns}_user_turns"

    total_chars = sum(len(m["text"]) for m in messages)
    if total_chars < MIN_EPISODE_CHARS:
        return True, f"too_short:content_{total_chars}chars"

    return False, ""


# ── Episode formatting ────────────────────────────────────────────────────────

def format_episode(conv: dict, messages: list[dict]) -> str:
    date_str = (
        datetime.fromtimestamp(conv["create_time"], tz=timezone.utc).strftime("%Y-%m-%d")
        if conv.get("create_time")
        else "unknown"
    )
    model = conv.get("default_model_slug") or "unknown"
    lines = [
        f"Conversation: {conv.get('title', 'sans titre')}",
        f"Date: {date_str} | Modèle: {model}",
        "",
    ]
    for msg in messages:
        label = "User" if msg["role"] == "user" else "Assistant"
        text = msg["text"]
        if len(text) > MAX_MSG_CHARS:
            text = text[:MAX_MSG_CHARS] + "\n[... tronqué]"
        lines.append(f"{label}: {text}")
        lines.append("")
    return "\n".join(lines)


# ── Cost estimation ───────────────────────────────────────────────────────────

def print_cost_estimate(to_ingest: list[tuple[dict, list[dict]]]) -> None:
    total_input_tokens = 0
    total_chars = 0
    token_counts: list[int] = []

    for conv, messages in to_ingest:
        text = format_episode(conv, messages)
        # rough: 1 token ≈ 4 chars; add ~500 tokens for Graphiti's system prompt overhead
        tokens = len(text) // 4 + 500
        total_input_tokens += tokens * LLM_CALLS_PER_EPISODE
        total_chars += len(text)
        token_counts.append(tokens)

    total_output_tokens = len(to_ingest) * AVG_OUTPUT_TOKENS_PER_CALL * LLM_CALLS_PER_EPISODE
    input_cost = (total_input_tokens / 1_000_000) * HAIKU_INPUT_PRICE_PER_M
    output_cost = (total_output_tokens / 1_000_000) * HAIKU_OUTPUT_PRICE_PER_M
    total_cost = input_cost + output_cost
    avg_tokens = total_input_tokens // max(len(to_ingest), 1) // LLM_CALLS_PER_EPISODE

    print(f"\n{'═'*56}")
    print("DRY RUN — Estimation coût (Claude Haiku)")
    print(f"{'═'*56}")
    print(f"  Conversations à ingérer  : {len(to_ingest):>6}")
    print(f"  Caractères totaux        : {total_chars:>10,}")
    print(f"  Tokens input estimés     : {total_input_tokens:>10,}")
    print(f"    (~{avg_tokens:,} tokens/conv × {LLM_CALLS_PER_EPISODE} appels LLM)")
    print(f"  Tokens output estimés    : {total_output_tokens:>10,}")
    print(f"  Coût input               :  ${input_cost:>7.3f}")
    print(f"  Coût output              :  ${output_cost:>7.3f}")
    print(f"  ─────────────────────────────────────")
    print(f"  Total estimé             :  ${total_cost:>7.2f}")
    print()
    print("  ⚠  Graphiti fait parfois 3-4 passes LLM par épisode.")
    print("     Doubler le total pour une borne haute réaliste.")
    print(f"  ⚠  Borne haute             :  ${total_cost * 2:>7.2f}")
    print(f"{'═'*56}\n")


# ── Checkpoint ────────────────────────────────────────────────────────────────

def load_checkpoint() -> set[str]:
    if not PROGRESS_FILE.exists():
        return set()
    data = json.loads(PROGRESS_FILE.read_text())
    ids = set(data.get("ingested_ids", []))
    stats = data.get("stats", {})
    updated = data.get("last_updated", "?")
    print(f"Checkpoint trouvé ({updated})")
    print(f"  {len(ids)} conversations déjà ingérées")
    print(f"  Stats précédentes: {stats}\n")
    return ids


def save_checkpoint(ingested_ids: set[str], stats: dict) -> None:
    PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
    PROGRESS_FILE.write_text(json.dumps(
        {
            "last_updated": datetime.now(tz=timezone.utc).isoformat(),
            "ingested_ids": sorted(ingested_ids),
            "stats": stats,
        },
        indent=2,
        ensure_ascii=False,
    ))


# ── Verbose display ──────────────────────────────────────────────────────────

_SKIP_LABELS = {"Entity", "Node", "Episodic", "Community"}


def _format_entity_extra(type_name: str, attrs: dict) -> str:
    """Return a short contextual suffix for a given entity type."""
    if type_name == "Personne":
        org = attrs.get("organisation")
        return f"({org})" if org else (attrs.get("role") or "")
    if type_name == "Technologie":
        return attrs.get("categorie") or ""
    if type_name in ("Probleme", "Decision", "Projet", "Venture"):
        return attrs.get("statut") or ""
    if type_name == "Organisation":
        return attrs.get("type_org") or ""
    return ""


def _print_verbose(
    episode_num: int,
    total: int,
    title: str,
    date_str: str,
    nodes: list,   # list[EntityNode] from AddEpisodeResults
    edges: list,   # list[EntityEdge] from AddEpisodeResults
) -> None:
    """Display extracted entities directly from add_episode return value — no Neo4j query needed."""
    if not nodes:
        print(f"[{episode_num:03d}/{total}] \"{title[:60]}\" ({date_str})")
        print("  (aucune entité extraite)")
        return

    # Top-2 domains for the header line (stored in node.attributes)
    domains = [n.attributes.get("domaine") for n in nodes if n.attributes.get("domaine")]
    top_domains = "/".join(d for d, _ in Counter(domains).most_common(2)) if domains else "?"
    print(f"\n[{episode_num:03d}/{total}] \"{title[:60]}\" ({date_str}) — {top_domains}")

    # Group by primary type label — node.labels is e.g. ['Entity', 'Personne']
    by_type: dict[str, list] = {}
    for node in nodes:
        label = next((l for l in node.labels if l not in _SKIP_LABELS), None)
        if label:
            by_type.setdefault(label, []).append(node)

    entity_count = 0
    unknown_count = 0

    for type_name in sorted(by_type):
        members = by_type[type_name]
        if type_name == "Unknown":
            for node in members:
                attrs = node.attributes
                dom = attrs.get("domaine") or "?"
                stype = attrs.get("suggested_type") or "?"
                occ = attrs.get("occurrences") or 1
                print(f"  → Unknown: \"{node.name}\" [{dom}] → suggested: {stype} ({occ} occ.)")
                unknown_count += 1
        else:
            parts = []
            for node in members:
                attrs = node.attributes
                dom = attrs.get("domaine") or "?"
                extra = _format_entity_extra(type_name, attrs)
                parts.append(f"{node.name} [{dom}]" + (f" — {extra}" if extra else ""))
            print(f"  → {type_name}: {', '.join(parts)}")
            entity_count += len(members)

    print(f"  ✓ {entity_count} entités, {unknown_count} unknown, {len(edges)} relations")


# ── Ingestion ─────────────────────────────────────────────────────────────────

async def ingest_one(
    graphiti,
    episode_type,
    entity_types,
    custom_extraction_instructions: str | None,
    conv: dict,
    messages: list[dict],
    ingested_ids: set[str],
    stats: dict,
    *,
    verbose: bool = False,
    episode_num: int = 0,
    total: int = 0,
) -> None:
    conv_id = conv["id"]
    title = conv.get("title") or conv_id
    ref_time = (
        datetime.fromtimestamp(conv["create_time"], tz=timezone.utc)
        if conv.get("create_time")
        else datetime.now(tz=timezone.utc)
    )
    episode_name = f"chatgpt_{conv_id[:8]}"
    episode_body = format_episode(conv, messages)
    date_str = ref_time.strftime("%Y-%m-%d")

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            result = await graphiti.add_episode(
                name=episode_name,
                episode_body=episode_body,
                source=episode_type.text,
                source_description=f"ChatGPT: {title}",
                reference_time=ref_time,
                entity_types=entity_types,
                custom_extraction_instructions=custom_extraction_instructions,
            )
            ingested_ids.add(conv_id)
            stats["ingested"] += 1

            if verbose:
                _print_verbose(episode_num, total, title, date_str, result.nodes, result.edges)
            else:
                print(f"  ✓ [{date_str}] {title[:65]}")
            return

        except Exception as exc:
            exc_lower = str(exc).lower()
            is_rate_limit = any(kw in exc_lower for kw in ("rate limit", "ratelimit", "429", "too many requests", "overloaded"))
            if is_rate_limit and attempt < MAX_RETRIES:
                print(f"  ⏳ [{conv_id[:8]}] 429 ITPM — attente {RATE_LIMIT_SLEEP_S}s (tentative {attempt}/{MAX_RETRIES})")
                await asyncio.sleep(RATE_LIMIT_SLEEP_S)
                continue
            stats["errors"] += 1
            tag = "429 (abandon)" if is_rate_limit else "erreur"
            print(f"  ✗ [{conv_id[:8]}] {title[:50]} — {tag}: {exc}")


async def run_ingestion(
    to_ingest: list[tuple[dict, list[dict]]],
    ingested_ids: set[str],
    stats: dict,
    *,
    verbose: bool = False,
    delay: int = EPISODE_SLEEP_S,
) -> None:
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).parent.parent))

    from graphiti_core import Graphiti
    from graphiti_core.llm_client.anthropic_client import AnthropicClient
    from graphiti_core.llm_client.config import LLMConfig
    from graphiti_core.nodes import EpisodeType
    from second_brain.fastembed_embedder import FastEmbedEmbedder, FastEmbedEmbedderConfig
    from second_brain.noop_reranker import NoOpReranker
    from second_brain.ontology import ENTITY_TYPES, EXTRACTION_SYSTEM_PROMPT

    llm_client = AnthropicClient(config=LLMConfig(api_key=os.environ["ANTHROPIC_API_KEY"], model="claude-haiku-4-5-20251001"))
    embedder = FastEmbedEmbedder(config=FastEmbedEmbedderConfig())
    graphiti = Graphiti(
        uri=NEO4J_URI,
        user=NEO4J_USER,
        password=NEO4J_PASSWORD,
        llm_client=llm_client,
        embedder=embedder,
        cross_encoder=NoOpReranker(),
    )

    await graphiti.build_indices_and_constraints()
    print("✓ Index Neo4j initialisé\n")

    total = len(to_ingest)
    batches = [to_ingest[i : i + BATCH_SIZE] for i in range(0, total, BATCH_SIZE)]
    total_batches = len(batches)
    episode_counter = 0

    try:
        for batch_num, batch in enumerate(batches, 1):
            if not verbose:
                start = episode_counter + 1
                end = episode_counter + len(batch)
                print(f"\n── Batch {batch_num}/{total_batches}  ({start}–{end} / {total}) ──")
            for conv, messages in batch:
                episode_counter += 1
                await ingest_one(
                    graphiti,
                    EpisodeType,
                    ENTITY_TYPES,
                    EXTRACTION_SYSTEM_PROMPT,
                    conv,
                    messages,
                    ingested_ids,
                    stats,
                    verbose=verbose,
                    episode_num=episode_counter,
                    total=total,
                )
                if episode_counter < total:
                    await asyncio.sleep(delay)
            save_checkpoint(ingested_ids, stats)
            if not verbose:
                print(f"   ✓ Checkpoint sauvegardé — {stats['ingested']} ingérées, {stats['errors']} erreurs")
            else:
                print(f"\n  ── checkpoint batch {batch_num}/{total_batches} — {stats['ingested']} ingérées ──")
    finally:
        await graphiti.close()


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Bootstrap OpenAI export into Neo4j via Graphiti",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Analyse et estimation de coût, sans ingestion",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Reprendre depuis le checkpoint (skip les IDs déjà ingérés)",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Afficher les entités et relations extraites après chaque conversation",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        metavar="N",
        help="Limiter l'ingestion aux N premières conversations (0 = pas de limite)",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Vider complètement Neo4j avant l'ingestion (MATCH (n) DETACH DELETE n)",
    )
    parser.add_argument(
        "--delay",
        type=int,
        default=EPISODE_SLEEP_S,
        metavar="N",
        help=f"Pause en secondes entre chaque épisode pour éviter les 429 ITPM (défaut: {EPISODE_SLEEP_S})",
    )
    args = parser.parse_args()

    # 0. Clean Neo4j si demandé
    if args.clean:
        print("⚠  --clean : suppression de tous les nœuds et relations Neo4j…")
        confirm = input("  Confirmer ? [o/N] : ").strip().lower()
        if confirm != "o":
            print("  Annulé.")
            return
        from neo4j import GraphDatabase
        driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
        try:
            with driver.session() as session:
                session.run("MATCH (n) DETACH DELETE n")
            print("  ✓ Graphe vidé\n")
        finally:
            driver.close()
        if PROGRESS_FILE.exists():
            PROGRESS_FILE.unlink()
            print("  ✓ Checkpoint supprimé\n")

    # 1. Charger
    zip_path = find_zip()
    all_convs = load_all_conversations(zip_path)

    # 2. Checkpoint
    ingested_ids = load_checkpoint() if args.resume else set()

    # 3. Filtrer + reconstruire les threads
    print("Reconstruction des threads et filtrage…")
    to_ingest: list[tuple[dict, list[dict]]] = []
    skip_reasons: dict[str, int] = {}
    skipped = 0

    for conv in all_convs:
        if conv["id"] in ingested_ids:
            continue
        messages = reconstruct_thread(conv)
        do_skip, reason = filter_result(conv, messages)
        if do_skip:
            skipped += 1
            skip_reasons[reason] = skip_reasons.get(reason, 0) + 1
        else:
            to_ingest.append((conv, messages))

    # 4. Résumé filtrage
    print(f"\n{'─'*56}")
    print(f"  Total conversations    : {len(all_convs):>5}")
    print(f"  Déjà ingérées          : {len(ingested_ids):>5}")
    print(f"  Skippées               : {skipped:>5}")
    for reason, count in sorted(skip_reasons.items(), key=lambda x: -x[1]):
        print(f"    {reason}: {count}")
    print(f"  À ingérer              : {len(to_ingest):>5}")
    print(f"{'─'*56}")

    if args.dry_run:
        print_cost_estimate(to_ingest)
        return

    # Apply --limit before launching
    if args.limit and args.limit > 0:
        to_ingest = to_ingest[: args.limit]
        print(f"\n⚠  --limit {args.limit} : snapshot des {len(to_ingest)} premières conversations.")

    if not to_ingest:
        print("\nRien à ingérer — tout est déjà dans le graphe.")
        return

    stats = {"ingested": len(ingested_ids), "skipped": skipped, "errors": 0}
    label = f"({len(to_ingest)} conversations" + (" — mode verbose" if args.verbose else "") + f" — délai {args.delay}s)"
    print(f"\nLancement de l'ingestion {label}…")
    asyncio.run(run_ingestion(to_ingest, ingested_ids, stats, verbose=args.verbose, delay=args.delay))

    print(f"\n{'═'*56}")
    print("Ingestion terminée")
    print(f"  ✓ Ingérées : {stats['ingested']}")
    print(f"  ✗ Erreurs  : {stats['errors']}")
    print(f"  ↷ Skippées : {stats['skipped']}")
    print(f"{'═'*56}")


if __name__ == "__main__":
    main()
