"""
Ontologie du Second Brain.

Définit les 10 types d'entités extraites des conversations.
Les domaines sont chargés depuis config/domains.json pour permettre la personnalisation.

Ces classes Pydantic sont utilisées directement par instructor pour l'extraction structurée.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field

# ── Domains ───────────────────────────────────────────────────────────────────

_DOMAINS_PATH = Path(__file__).parent.parent / "config" / "domains.json"
DOMAINS: list[str] = json.loads(_DOMAINS_PATH.read_text())["domains"]
_DOMAINS_ENUM = ", ".join(DOMAINS)


# ── Extraction system prompt ──────────────────────────────────────────────────
# Injection dans un custom LLMClient wrapper si l'API Graphiti ne l'expose pas
# directement. Peut aussi être fourni via graphiti.add_episode(custom_prompt=...)
# dans les versions futures de graphiti-core.

EXTRACTION_SYSTEM_PROMPT = f"""Tu es un extracteur d'entités structurées pour un système de mémoire personnelle (Second Brain).

## Types d'entités à extraire (9 types actifs)

1. **Personne** — personne physique nommée : dirigeants, clients, partenaires, formateurs, contacts business.
2. **Organisation** — entreprise, école, institution, organisme nommé : clients, partenaires, prospects, organismes publics.
3. **Venture** — venture entrepreneuriale de l'utilisateur (ex: Acme Corp, Projet Alpha).
4. **Projet** — initiative technique ou opérationnelle délimitée dans le temps (ex: refonte site, Luna AI, campagne Meta Ads).
5. **Decision** — choix pris ou en suspens (ex: "ne pas faire de levée de fonds", "viser Qualiopi 2027").
6. **Technologie** — outil, framework, langage, plateforme, service tech (ex: Next.js, Neo4j, Kafka, Make).
7. **Probleme** — incident, blocage, dysfonctionnement (tech ou opérationnel).
8. **Solution** — résolution concrète apportée à un problème identifié.
9. **Contrainte** — règle ou limite durable (financière, opérationnelle, personnelle).

## Fallback : Unknown

Si une entité est clairement significative mais ne rentre dans aucun des 9 types :
- Créer un nœud **Unknown** avec `suggested_type` = meilleure proposition de nom de concept.
- **Ne jamais forcer** une classification incorrecte — Unknown > mauvais type.
- Unknown est un fallback automatique, jamais une cible d'extraction active.

## Règles transversales

- **Langue** : extraire les entités dans leur langue d'origine (français ou anglais), sans traduire.
- **Domaine** : tagger chaque entité avec le domaine le plus pertinent parmi : {_DOMAINS_ENUM}.
  Si plusieurs domaines s'appliquent, choisir le principal.
- **Précision** : n'extraire que les entités explicitement mentionnées, pas des inférences vagues.
- **Noms propres uniquement** pour Personne et Organisation — jamais de références génériques.
- **Format de sortie** : JSON strict uniquement, aucun texte libre autour.

## Relations à inférer

- TRAVAILLE_AVEC : Personne ↔ Venture / Projet
- UTILISE : Projet / Venture → Technologie
- A_RÉSOLU : Probleme → Solution
- CONCERNE : Decision → Venture / Projet
- EST_LIÉ_À : Unknown → [tout type]
"""


# ── Entity types ──────────────────────────────────────────────────────────────

class Personne(BaseModel):
    """
    Personne physique nommée dans une conversation.
    Extraire : dirigeants, clients, partenaires, formateurs, contacts business.
    Ne pas extraire : références génériques sans nom propre ("un client", "un développeur").
    Domaine par défaut : People (peut être Sales, Customer, Partnerships selon contexte).
    """

    name: str = Field(..., description="Nom complet de la personne tel qu'écrit dans le texte")
    role: str | None = Field(
        None,
        description="Rôle ou titre professionnel (ex: CTO, formateur, DRH, responsable formation)",
    )
    organisation: str | None = Field(
        None,
        description="Organisation ou entreprise d'appartenance",
    )
    relation_with_user: str | None = Field(
        None,
        description="Nature de la relation avec l'utilisateur (client, partenaire, collaborateur, prospect, prestataire...)",
    )
    domaine: str = Field(
        "People",
        description=f"Domaine principal. Valeurs autorisées : {_DOMAINS_ENUM}",
    )


class Organisation(BaseModel):
    """
    Entreprise, école, institution ou organisme nommé.
    Extraire : clients actuels et historiques, partenaires, prospects, organismes publics.
    Ne pas extraire : entités sans nom propre ou trop génériques ("une école", "un grand compte").
    Domaine par défaut : Partnerships (peut être Customer, Sales, Legal selon contexte).
    """

    name: str = Field(..., description="Nom de l'organisation tel qu'écrit dans le texte")
    type_org: str | None = Field(
        None,
        description="Type : client, partenaire, employeur, prospect, organisme public, école...",
    )
    secteur: str | None = Field(
        None,
        description="Secteur d'activité (EdTech, finance, industrie, collectivité, santé...)",
    )
    domaine: str = Field(
        "Partnerships",
        description=f"Domaine principal. Valeurs autorisées : {_DOMAINS_ENUM}",
    )


class Venture(BaseModel):
    """
    Venture entrepreneuriale appartenant à l'utilisateur.
    Exemples : Acme Corp, Projet Alpha, My Startup.
    Extraire uniquement les ventures de l'utilisateur, pas celles de tiers.
    Domaine par défaut : Strategy.
    """

    name: str = Field(..., description="Nom de la venture tel qu'écrit dans le texte")
    summary: str | None = Field(None, description="Description courte de la venture")
    statut: str | None = Field(
        None,
        description="Statut actuel : actif, pause, pivot, abandonné, exploration",
    )
    domaine: str = Field(
        "Strategy",
        description=f"Domaine principal. Valeurs autorisées : {_DOMAINS_ENUM}",
    )


class Projet(BaseModel):
    """
    Projet technique ou opérationnel avec un objectif délimité dans le temps.
    Exemples : refonte site Acme, Luna AI, campagne ads rentrée 2026.
    Distinct d'une Venture : un Projet est une initiative dans le cadre d'une Venture.
    Domaine par défaut : Product (peut être Tech, Marketing, Sales selon contexte).
    """

    name: str = Field(..., description="Nom du projet tel qu'écrit dans le texte")
    summary: str | None = Field(None, description="Description courte du projet")
    statut: str | None = Field(
        None,
        description="Statut : en cours, terminé, suspendu, planifié, annulé, expiré",
    )
    venture_parent: str | None = Field(
        None,
        description="Nom de la Venture parente (ex: Acme Corp, My Startup)",
    )
    date_debut: str | None = Field(
        None,
        description="Date de début estimée ou réelle au format YYYY-MM",
    )
    date_fin: str | None = Field(
        None,
        description="Date de fin estimée ou réelle au format YYYY-MM",
    )
    domaine: str = Field(
        "Product",
        description=f"Domaine principal. Valeurs autorisées : {_DOMAINS_ENUM}",
    )


class Decision(BaseModel):
    """
    Décision prise ou en suspens par l'utilisateur.
    Exemples : "ne pas faire de levée de fonds", "viser Qualiopi 2027", "abandonner le marché UK".
    Extraire aussi les décisions ouvertes (questions non encore tranchées).
    Domaine par défaut : Strategy (peut être Finance, Legal, Product selon contexte).
    """

    name: str = Field(..., description="Titre court de la décision (5-10 mots)")
    enonce: str | None = Field(
        None,
        description="Formulation courte et précise de la décision",
    )
    statut: str | None = Field(
        None,
        description="Statut : prise, ouverte, abandonnée, reconsidérée, expirée",
    )
    contexte: str | None = Field(
        None,
        description="Contexte ou raison principale de la décision",
    )
    domaine: str = Field(
        "Strategy",
        description=f"Domaine principal. Valeurs autorisées : {_DOMAINS_ENUM}",
    )


class Technologie(BaseModel):
    """
    Outil, framework, langage, plateforme ou service technique.
    Exemples : Next.js, Neo4j, Kafka, Flink, AWS, Vercel, Make, Google Sheets, Mistral.
    Extraire même si mentionné brièvement comme choix ou comparaison technologique.
    Domaine par défaut : Tech.
    """

    name: str = Field(..., description="Nom exact de la technologie tel qu'écrit dans le texte")
    categorie: str | None = Field(
        None,
        description="Catégorie : frontend, backend, infra, messaging, streaming, database, AI, automation, CRM, analytics...",
    )
    domaine: str = Field(
        "Tech",
        description=f"Domaine principal. Valeurs autorisées : {_DOMAINS_ENUM}",
    )


class Probleme(BaseModel):
    """
    Problème, incident, blocage ou dysfonctionnement rencontré.
    Exemples : "erreur Docker Desktop", "problème connexion GAR", "plafond virement insuffisant".
    Extraire les problèmes techniques et opérationnels substantiels.
    Ignorer les problèmes triviaux résolus en une ligne sans intérêt mémoriel.
    Domaine par défaut : Tech (peut être Operations, Finance, Legal selon contexte).
    """

    name: str = Field(..., description="Titre court du problème (5-10 mots)")
    description: str | None = Field(
        None,
        description="Description du problème en une phrase",
    )
    contexte: str | None = Field(
        None,
        description="Contexte : quelle Venture ou Projet est impactée",
    )
    statut: str | None = Field(
        None,
        description="Statut : résolu, ouvert, contourné",
    )
    domaine: str = Field(
        "Tech",
        description=f"Domaine principal. Valeurs autorisées : {_DOMAINS_ENUM}",
    )


class Solution(BaseModel):
    """
    Résolution concrète apportée à un problème identifié.
    Extraire uniquement quand la solution est clairement formulée et actionnable.
    Lier au Problème résolu et à la Technologie utilisée si applicable.
    Domaine par défaut : Tech (suit le domaine du Problème résolu).
    """

    name: str = Field(..., description="Titre court de la solution (5-10 mots)")
    description: str | None = Field(
        None,
        description="Description de la solution en une à deux phrases",
    )
    probleme_resolu: str | None = Field(
        None,
        description="Nom ou description courte du problème résolu",
    )
    technologie: str | None = Field(
        None,
        description="Technologie centrale utilisée dans la solution (si applicable)",
    )
    domaine: str = Field(
        "Tech",
        description=f"Domaine principal. Valeurs autorisées : {_DOMAINS_ENUM}",
    )


class Contrainte(BaseModel):
    """
    Contrainte ou règle durable que l'utilisateur s'impose.
    Exemples : "bootstrap only — pas de VC", "maximum 2 ventures actives", "lean first — preuve avant scale".
    Extraire les contraintes structurelles et durables, pas les limitations ponctuelles.
    Domaine par défaut : Strategy (peut être Finance, Personal, Legal selon contexte).
    """

    name: str = Field(..., description="Titre court de la contrainte (5-10 mots)")
    enonce: str | None = Field(
        None,
        description="Formulation courte et précise de la contrainte",
    )
    type_contrainte: str | None = Field(
        None,
        description="Type : financière, opérationnelle, personnelle, légale, stratégique",
    )
    domaine: str = Field(
        "Strategy",
        description=f"Domaine principal. Valeurs autorisées : {_DOMAINS_ENUM}",
    )


class Unknown(BaseModel):
    """
    FALLBACK — entité significative qui ne rentre dans aucun des 9 types définis.
    Ne jamais utiliser si un autre type convient. Préférer Unknown à un mauvais type.
    Cas d'usage typiques : concepts métier récurrents, événements, KPIs, partenariats formels,
    programmes institutionnels (ex: Qualiopi, GAR, Edu-Up) non couverts par les types existants.
    """

    name: str = Field(..., description="Nom de l'entité tel qu'écrit dans le texte")
    raw_text: str | None = Field(
        None,
        description="Texte brut de l'entité telle que mentionnée dans la conversation",
    )
    suggested_type: str | None = Field(
        None,
        description="Meilleure proposition de nom de concept (ex: Programme, KPI, Partenariat, Événement, Dispositif...)",
    )
    occurrences: int = Field(
        1,
        description="Nombre de fois mentionné dans cette conversation",
    )
    conversation_ids: list[str] = Field(
        default_factory=list,
        description="IDs des conversations sources",
    )
    domaine: str = Field(
        "Operations",
        description=f"Domaine principal. Valeurs autorisées : {_DOMAINS_ENUM}",
    )


# ── Public API ────────────────────────────────────────────────────────────────

ENTITY_TYPES: dict[str, type[BaseModel]] = {
    "Personne": Personne,
    "Organisation": Organisation,
    "Venture": Venture,
    "Projet": Projet,
    "Decision": Decision,
    "Technologie": Technologie,
    "Probleme": Probleme,
    "Solution": Solution,
    "Contrainte": Contrainte,
    "Unknown": Unknown,
}
