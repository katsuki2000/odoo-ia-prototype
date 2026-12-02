"""Comparison form of a text: case and accents removed, so that "Congés" matches "conges"."""

import unicodedata


def fold(text: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(char))
