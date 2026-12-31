"""The terms and the privacy policy, as text files in data/legal.

Both games show these before the menu. A file is read each time it
is asked for, so an edit shows up without a restart. Each line of it
is a line on screen, and <b> tags work.
"""
from .paths import DATA

FOLDER = DATA / "legal"
TERMS = "terms"
PRIVACY = "privacy"
FALLBACK = "This is a private server."


def document(name: str) -> str:
    """One document, ready for the game to draw."""
    try:
        text = (FOLDER / f"{name}.txt").read_text(encoding="utf-8")
    except OSError as error:
        print(f"  LEGAL TEXT NOT READ: {error}", flush=True)
        return FALLBACK
    return "<br>".join(text.strip().splitlines())


def for_path(path: str):
    """The document a /legalapp/ address wants, or None for one
    that is neither, such as EA Play's."""
    key = path.partition("/legalapp/")[2].upper()
    if key.startswith("WEBPRIVACY"):
        return document(PRIVACY)
    if key.startswith("WEBTERMS"):
        return document(TERMS)
    return None
