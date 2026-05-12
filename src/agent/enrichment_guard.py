"""Heuristic guards to skip Haiku enrichment calls on messages that have nothing to enrich.

Both `enrich_tenant_profile` and `enrich_client_context_from_conversation` are
fired after every user message in `run_agent`. For short acknowledgements like
"merci" or "ok", the Haiku call burns tokens to produce `{}`. These guards
short-circuit those calls.

False negatives are recoverable — the same business fact will likely appear in a
later message and get enriched then.
"""

import re

_FILLERS = frozenset(
    {
        "merci",
        "ok",
        "okay",
        "oui",
        "non",
        "parfait",
        "super",
        "top",
        "cool",
        "nickel",
        "ça marche",
        "ca marche",
        "👍",
        "👌",
        "ok merci",
        "merci !",
        "merci.",
        "non merci",
        "stp",
        "svp",
        "très bien",
        "tres bien",
        "d'accord",
        "daccord",
        "ouais",
        "ouep",
        "yes",
        "no",
        "bien",
        "génial",
        "genial",
        "compris",
        "pigé",
        "pige",
    }
)

_BUSINESS_WORDS = frozenset(
    {
        "client",
        "clients",
        "cliente",
        "secteur",
        "métier",
        "metier",
        "boîte",
        "boite",
        "société",
        "societe",
        "freelance",
        "tjm",
        "mission",
        "missions",
        "projet",
        "projets",
        "prestation",
        "prestations",
        "forfait",
        "forfaits",
        "taux",
        "urssaf",
        "comptable",
        "agence",
        "agences",
        "studio",
        "studios",
        "entreprise",
        "entreprises",
        "indépendant",
        "independant",
        "auto-entrepreneur",
        "ae",
        "eurl",
        "sasu",
        "sarl",
        "sas",
    }
)

_BUSINESS_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(w) for w in _BUSINESS_WORDS) + r")\b",
    re.IGNORECASE,
)

# Common French words that often appear capitalised at sentence-start.
# A capitalised word in this set is NOT counted as a proper-noun signal.
# Everything else is, which means we err on the side of running enrichment.
_COMMON_CAPITALISED = frozenset(
    {
        # greetings & interjections
        "bonjour",
        "salut",
        "coucou",
        "hello",
        "hi",
        "hey",
        "re",
        "yo",
        "bah",
        "ben",
        "oh",
        "ah",
        "eh",
        "hé",
        "voilà",
        "voila",
        # question words
        "comment",
        "quand",
        "pourquoi",
        "combien",
        "quel",
        "quelle",
        "quels",
        "quelles",
        "où",
        "que",
        "qui",
        "qu'est-ce",
        # pronouns
        "je",
        "tu",
        "on",
        "il",
        "elle",
        "ils",
        "elles",
        "nous",
        "vous",
        "moi",
        "toi",
        "lui",
        "soi",
        # determiners & demonstratives
        "mon",
        "ma",
        "mes",
        "ton",
        "ta",
        "tes",
        "son",
        "sa",
        "ses",
        "notre",
        "votre",
        "leur",
        "leurs",
        "le",
        "la",
        "les",
        "un",
        "une",
        "des",
        "du",
        "ce",
        "cet",
        "cette",
        "ces",
        "ça",
        # auxiliaries
        "suis",
        "es",
        "est",
        "sommes",
        "êtes",
        "sont",
        "ai",
        "as",
        "a",
        "avons",
        "avez",
        "ont",
        # modals / common verbs
        "veux",
        "peux",
        "voudrais",
        "pourrais",
        "faut",
        "faudrait",
        "dois",
        "doit",
        "vais",
        "vas",
        "va",
        # connectors
        "si",
        "mais",
        "donc",
        "alors",
        "car",
        "et",
        "ou",
        "aussi",
        # time markers
        "hier",
        "aujourd",
        "demain",
        "maintenant",
        # imperatives
        "liste",
        "donne",
        "montre",
        "affiche",
        "crée",
        "fais",
        "envoie",
        "dis",
        "mets",
        "vois",
        "regarde",
        # negation / affirmation
        "pas",
        "non",
        "oui",
        "ouais",
        # adverbs
        "bien",
        "très",
        "plutôt",
        "tellement",
        "vraiment",
    }
)

_CAPITALISED_WORD_PATTERN = re.compile(r"\b[A-Z][a-zà-ÿ]+\b")


def _is_filler(message: str) -> bool:
    cleaned = message.strip().lower()
    if not cleaned:
        return True
    if len(cleaned) < 15 and cleaned in _FILLERS:
        return True
    return False


def _contains_business_word(message: str) -> bool:
    return bool(_BUSINESS_PATTERN.search(message))


def _contains_proper_noun(message: str) -> bool:
    """True if the message contains a capitalised word that's not a common
    French sentence-starter (greetings, pronouns, determiners, common verbs).
    """
    for word in _CAPITALISED_WORD_PATTERN.findall(message):
        if word.lower() not in _COMMON_CAPITALISED:
            return True
    return False


def should_enrich_tenant(user_message: str) -> bool:
    if _is_filler(user_message):
        return False
    return _contains_business_word(user_message)


def should_enrich_client(user_message: str) -> bool:
    if _is_filler(user_message):
        return False
    return _contains_proper_noun(user_message)
