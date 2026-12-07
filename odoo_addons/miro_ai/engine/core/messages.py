"""Fixed user-facing texts, in English; Odoo translates them into the language of the requester.

_lt marks a text for the translation export of Odoo, which looks for this keyword in every Python file of the
addon. The Odoo layer binds the translation of a question with bound_translator; outside Odoo the text is kept.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar


def _lt(text: str) -> str:
    return text


NO_SOURCE_ANSWER = _lt("I have no reliable source to answer this question.")
NOT_IN_DOCUMENTS_ANSWER = _lt(
    "I did not find this information in the internal knowledge base. Contact your manager for more details.")
OUT_OF_SCOPE_ANSWER = _lt(
    "This question is outside my scope. I specialize in internal assistance and procedures.")
NO_DATA_ANSWER = _lt("I have no data available to answer this question.")
NO_READ_ANSWER = _lt(
    "I could not read the data needed to answer: access was denied or failed. "
    "Specify the subject, status or period, or rephrase the question.")
INCOMPLETE_ANSWER = _lt("I could not produce a complete answer from the available observations.")
GENERATION_ERROR_ANSWER = _lt("An error occurred while generating the answer. Please try again.")
LLM_UNAVAILABLE_ANSWER = _lt(
    "The language model is temporarily unreachable, so I cannot answer right now. "
    "Try again in a moment; if the problem persists, contact the administrator.")
RETIREMENT_NOTICE = _lt("Removed for lack of evidence in the data read for this answer:")
SOURCES_LABEL = _lt("Sources:")

_translator: ContextVar[Callable[[str], str] | None] = ContextVar('translator', default=None)
_language: ContextVar[str | None] = ContextVar('language', default=None)


@contextmanager
def bound_translator(translate: Callable[[str], str]) -> Iterator[None]:
    token = _translator.set(translate)
    try:
        yield
    finally:
        _translator.reset(token)


def translated(text: str) -> str:
    translate = _translator.get()
    return translate(text) if translate else text


@contextmanager
def bound_language(language: str | None) -> Iterator[None]:
    """Bind the Odoo locale of the requester (fr_FR, en_US...) for the duration of a question."""
    token = _language.set(language)
    try:
        yield
    finally:
        _language.reset(token)


def user_language() -> str | None:
    return _language.get()


def answer_language_rule() -> str:
    """The language of every answer: the one of the requester's Odoo account, never guessed from the question."""
    language = _language.get()
    if language:
        return (f"Write the whole answer in the language of the Odoo locale {language}, the language of the user, "
                "whatever the language of the question, of the documents or of the data read.")
    return "Write the whole answer in the language of the question."
