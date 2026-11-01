"""A quick English or French check, for replies that don't come from the model."""

import re

ENGLISH_WORDS = {
    "the", "you", "is", "and", "to", "it", "of", "that", "i", "your", "what", "are", "with",
    "read", "open", "search", "this", "how", "hey", "hello", "remember", "forget", "for", "my",
    "start", "launch", "play", "hide", "show", "back", "delete", "file", "move", "rename", "where",
    "set", "timer", "remind", "cancel", "mute", "next", "skip", "lock", "close", "quit", "turn", "dictation",
}
FRENCH_WORDS = {
    "le", "la", "les", "tu", "de", "et", "est", "un", "une", "je", "que", "des", "ça", "pour", "dans",
    "mon", "ma", "mes", "lis", "lire", "cette", "ouvre", "cherche", "résume", "quel", "quelle", "quoi",
    "salut", "bonjour", "oublie", "retiens", "il", "elle", "sur", "du", "au",
    "lance", "démarre", "reviens", "montre", "toi", "cache", "supprime", "fichier", "déplace", "renomme", "où",
    "mets", "minuteur", "rappelle", "annule", "monte", "baisse", "coupe", "son", "suivante", "suivant",
    "verrouille", "ferme", "quitte", "dictée", "musique",
    "oui", "ouais", "non", "merci", "bonne", "nuit", "pas", "mais", "avec", "pourquoi", "quand", "très",
    "moi", "aussi", "peux", "veux", "fais", "dis", "suis",
    "va", "dormir", "coucher", "reposer", "partir", "éteins", "endors",
}


def guess_language(text: str, default: str) -> str:
    """Counts common words. Ties go to the default.

    The words decide, not Whisper's language label: on English with a French accent
    it often says French, yet still writes the English words correctly.
    """
    words = re.findall(r"[\wçéèàêîô]+", text.lower())
    english = sum(word in ENGLISH_WORDS for word in words)
    french = sum(word in FRENCH_WORDS for word in words)
    if english == french:
        return default
    return "en" if english > french else "fr"
