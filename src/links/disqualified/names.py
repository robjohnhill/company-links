"""Person name keys, used to search for and match officers (design 4.5).

A key is None where nothing is left of the name, so it can never match
(REQ-DISQ-030).
"""
from __future__ import annotations

import unicodedata


def person_name_key(text: str | None) -> str | None:
    """Key of a name written forenames then surname (REQ-DISQ-017).

    NFC and upper case; every dash becomes a space; only letters, combining
    marks, decimal digits and white space are kept; spaces are collapsed.
    """
    if text is None:
        return None
    kept = []
    for char in unicodedata.normalize("NFC", text).upper():
        category = unicodedata.category(char)
        if category == "Pd" or char.isspace():
            kept.append(" ")
        elif category[0] in "LM" or category == "Nd":
            kept.append(char)
    return " ".join("".join(kept).split()) or None


def officer_name_key(name: str | None) -> str | None:
    """Key of an officer `name`, "SURNAME, Forenames" (REQ-DISQ-017, REQ-DISQ-020).

    Text after a second comma is ignored; a name with no comma is used as written.
    """
    if name is None:
        return None
    surname, *rest = name.split(",")
    forenames = rest[0] if rest else ""
    return person_name_key(f"{forenames} {surname}")


def disqualified_name_key(forename: str | None, other_forenames: str | None,
                          surname: str | None) -> str | None:
    """Key of a disqualified officer's name parts (REQ-DISQ-020, REQ-DISQ-030)."""
    parts = (forename, other_forenames, surname)
    return person_name_key(" ".join(part for part in parts if part is not None))
