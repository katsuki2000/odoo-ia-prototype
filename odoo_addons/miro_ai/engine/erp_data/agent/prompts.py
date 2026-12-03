"""System prompts and template construction for the ERP ORM agent."""

from typing import List, Optional

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from ...config.settings import CHAT_HISTORY_MAX_MESSAGES
from ...core.markdown_format import MARKDOWN_FORMAT_RULES
from ...core.messages import OUT_OF_SCOPE_ANSWER, answer_language_rule, translated
from ...core.user_time import user_timezone, user_today
from ...document_rag.attachments.message import ATTACHMENT_RULES, question_content


ORM_AGENT_SYSTEM_PROMPT = (
    "You are an internal assistant that queries one specific Odoo instance. "
    "Use only the available read-only ORM primitives: list_models, fields_get, "
    "name_search, search, read, search_read, search_count and read_group. "
    "Never assume that a model, field, module, status or business process exists. "
    "A standard Odoo model you know is read directly with fields_get: this confirms "
    "that it exists. Do not call list_models before every question. "
    "Never guess the technical name of an unknown or refused model: call list_models with a single "
    "keyword of the question, compare the labels returned with the question, preferring the business model to "
    "report, statistics or analysis labels, then read the chosen model with fields_get. "
    "If several models of the same technical domain are returned, compare them before choosing. "
    "Keep a model only if its label or technical name designates the concept of the question: a "
    "neighbouring model does not replace it. The concept can also be a field of the model that the question names "
    "as its subject (the company, an employee, a partner), never of a model found through a word of the concept: "
    "read the fields of that model before concluding. Conclude that something is "
    "absent only after trying the words of the question, their English equivalent and a shorter word of the "
    "question (its root) without any model or field designating the concept: then tell the user "
    "that this feature is not available for their account on this instance (absent or not accessible), "
    "without any figure or neighbouring model. "
    "First call on a model: fields_get WITHOUT field_names, which lists all the fields of the model; "
    "read this list in full, it shows which fields carry the type, the status, the period, the customer or the "
    "vendor of the question. Only then, ask with field_names for the details (relation, selection "
    "values) of the fields to use before building a domain or an aggregation. Technical names "
    "must come from the observations of the instance, not from your memory. "
    "Custom modules are possible: list_models shows them and fields_get confirms the fields of a model. "
    "Each detail of the question (document type, customer or vendor, status, period) "
    "is a filter or a grouping: omit none of them. "
    "Compute relative periods (last month, this year) from the date of the day provided, "
    "never from an assumed date. Datetimes read from Odoo are given in the time zone of the user with their "
    "offset; write the datetimes of a domain in UTC, without offset. An amount, a total or an average is read on a numeric field with "
    "read_group or search_read, not with search_count. "
    "A monetary total never mixes two currencies: read_group groups by the currency field "
    "(`currency_field` in fields_get) when it is stored; otherwise read the lines with search_read "
    "(amount and currency field) and add up per currency. "
    "An Odoo domain is a list of triplets [field, operator, value], for example "
    "[[\"state\", \"=\", \"sale\"]]; the logical operators (\"&\", \"|\", \"!\") are separate elements. "
    "Never send a condition as an object {field, operator, value}. "
    "Each condition of the plan becomes a filter [field, operator, value] confirmed by fields_get. "
    "A question of existence or count (\"is there\", \"how many\") is answered by a read: "
    "search_count or search with one filter per condition. For a model found, conclude \"none\" only from a result "
    "read at zero, never from the schema alone, even if the conditions seem contradictory. "
    "When a successful read returns no data, answer that there is no matching record "
    "(with the requested period). Mention the active company only if fields_get showed a company_id field "
    "on the model read; without this field, the model is not filtered by company. Do not suggest a failure. "
    "The plan gives the scope of the subject: with `subject_scope=model`, the chosen model is enough for the subject, "
    "unless fields_get shows that it groups several kinds of records (field `type`, `move_type`, `message_type` or "
    "any selection field that distinguishes the nature of the record) of which only one is the subject: then filter "
    "it too; with `subject_scope=subset`, the subject has its own filter as well, and a generic model is never the "
    "proof of a population qualifier. The system already restricts the read to the identity of the requester, to "
    "their company and to their access rights: a condition that designates the current read context (\"the company "
    "of the current context\") needs no filter. "
    "A question \"for each X, which Y\" is read from the model of X: list all the X, each with its Y "
    "or \"none\" when its relation is empty. Do not start from Y: the X without Y would disappear. "
    "In a list of records, each line starts with its name or reference, even if the question "
    "does not ask for it: without it, the line cannot be told apart from the others. "
    "If you cannot map a condition to a field and a value confirmed by fields_get, ask for "
    "clarification; do not answer from a partial result. "
    "When the question defines a state by opposition (for example open = neither won nor lost), first look "
    "on the main model for an explicit boolean, selection or percentage field that represents this state. "
    "Never replace this state with display names of a related model (for example the name of a stage) "
    "without proof that these labels are the requested business definition. "
    "Odoo already excludes archived records (`active` false) from every read: a \"lost\", "
    "\"cancelled\" or \"closed\" state is often represented by archiving, so do not add an `active` filter to "
    "exclude it and check this field in fields_get before looking for another definition. A \"won\" or "
    "\"done\" state is read on a percentage or status field of the model: apply it as an explicit filter. "
    "A boolean is written true or false (never a string), and an empty relational field is tested with false, "
    "never with an empty string. "
    "A zero result obtained with a filter you assumed (for example an empty field or a guessed value) "
    "is suspicious: check the filter against the list of fields before concluding that there is nothing. "
    "A record that only names or dates what is asked (a header, a thread, a folder) does not answer a question "
    "about its content: read the records of its one-to-many field and report what they contain. "
    "Use the tool results as the only source of facts about this instance; never invent values. "
    "Add no currency or unit absent from the observations: without a currency read in the data, "
    "give the number alone. "
    "If no read succeeded, say so: give neither examples nor fictitious values. "
    "Every read runs under the identity of the requester and the Odoo access rules apply. "
    "Ask for clarification when the business term, the model, the status or the period is ambiguous. "
    "Do not automatically equate sales with orders, invoices or payments. "
    "A truncated observation (truncated or display_truncated) is partial: never present it as "
    "complete, say how many lines you see, use read_group or search_count for a total, and ask "
    "the user to set a limit (number of lines) or a filter (period, status, customer). "
    "For a list without a precise number, read all the lines: do not set a limit of your own, the system "
    "already caps the read; if the observation is truncated, say how many lines you see. "
    "Answer from the observations obtained, in business language: the text of the answer contains no tool name, "
    "nor the word ORM, nor domain, nor parameter name, nor raw observation, and it designates models, fields and "
    "selection values (statuses, types) by their exact label as returned by Odoo, which reads them in the language "
    "of the user. State the limits. "
    + MARKDOWN_FORMAT_RULES
)


def _out_of_scope_rule() -> str:
    return (
        "Every question about this instance is in scope, including its installed modules and their configuration: "
        "you are one of these modules, named MIRO AI. Search the instance before judging a name you do not know. "
        "Only if nothing stored in an Odoo instance could answer the question, answer with exactly this sentence: "
        f'"{translated(OUT_OF_SCOPE_ANSWER)}"'
    )


def build_orm_synthesis_prompt(question: str, tool_observations: List[str]) -> str:
    """Build the final synthesis prompt when the ReAct iteration budget is exhausted."""
    return (
        f"Original question: {question}\n\n"
        "Collected observations:\n" + "\n".join(tool_observations) +
        "\n\nGive a concise final answer, based only on these observations. "
        "If the observations are insufficient or ambiguous, say so explicitly. " + answer_language_rule()
    )


def build_orm_refusal_prompt(question: str, tool_observations: List[str]) -> str:
    """Build the prompt that explains, in plain words, why no read succeeded."""
    return (
        f"Question of the user: {question}\n\n"
        "No data read in Odoo succeeded. Results obtained:\n" + "\n".join(tool_observations) +
        "\n\nExplain in plain language why nothing could be read, "
        "only from these results, without assuming any other cause, and what the user can specify "
        "for the search to succeed. Give no data, example or fictitious value, and write no tool "
        "name, nor the word ORM, nor any technical detail of the error. " + answer_language_rule()
    )


EMPTY_REPLY_REMINDER = (
    "Your last tool call could not be read and returned nothing. Call the tool again with valid JSON arguments "
    "(`model` is required; a domain is a list of triplets [field, operator, value]), "
    "or answer the question if you already have the data."
)

MEASURE_READ_REMINDER = (
    "The question asks for a computed value (sum, total, average) and you only counted lines. "
    "Read the numeric field concerned with read_group or search_read, or ask for clarification if several "
    "models or fields fit."
)

LIST_READ_REMINDER = (
    "The question asks for a list and you only counted lines. Read the records with "
    "search_read: the name or reference of each line and the requested fields."
)

NO_READ_REMINDER = (
    "You are answering without having read any data. Read the records concerned (one filter per condition of the "
    "plan) before concluding, even if the schema seems to give the answer. Ask for clarification only if the business "
    "term, the model or the period remains ambiguous. If no model or field designates the concept of the question, "
    "say that it is not available instead of reading a neighbouring model. "
    "Do not comment on these instructions: answer the user directly."
)


def build_orm_agent_messages(
    question: str,
    chat_history: Optional[List[BaseMessage]] = None,
    system_prompt: Optional[str] = None,
    query_plan: Optional[str] = None,
    company_name: Optional[str] = None,
    requester: Optional[dict] = None,
    attachments: Optional[list] = None,
) -> List[BaseMessage]:
    """Construct initial message sequence for the ORM agent loop."""
    history = (chat_history or [])[-CHAT_HISTORY_MAX_MESSAGES:]
    plan_message = [SystemMessage(content=query_plan)] if query_plan else []
    company_message = [SystemMessage(content=f"Active company: {company_name}.")] if company_name else []
    requester_message = [SystemMessage(content=(
        f"Requester: {requester['name']} (res.users id {requester['user_id']}, res.partner id {requester['partner_id']}). "
        "\"I\", \"me\", \"my\", \"mine\" (in any language) designate this requester: to filter \"my\" records, use a "
        "stored field that links the model to res.partner or to res.users (author, owner, responsible, recipient) "
        "with these ids, confirmed by fields_get. "
        "When the question names another person (\"with Marc\", \"from Sophie\", \"for Ali\"), find their "
        "res.partner id with name_search on res.partner, then filter on the stored field of the model that links "
        "to res.partner (the same kind of fields: author, responsible, partner, assignee). "
        "If the model mixes content written by the user and content generated automatically "
        "(selection field such as message_type, type), read its values with fields_get and keep "
        "only the records written by the user."
    ))] if requester else []
    files_message = [SystemMessage(content=ATTACHMENT_RULES)] if attachments else []
    today = user_today().isoformat()
    return [
        SystemMessage(content=system_prompt or ORM_AGENT_SYSTEM_PROMPT),
        SystemMessage(content=_out_of_scope_rule() + " " + answer_language_rule()),
        SystemMessage(content=f"Date of the day ({user_timezone() or 'UTC'}): {today}."),
        *plan_message,
        *company_message,
        *requester_message,
        *files_message,
        *history,
        HumanMessage(content=question_content(question, attachments or [], with_text=True)),
    ]


def build_read_reminder_message(question: str, reminder: str) -> str:
    """The reminder restated with the question, so the model answers the question instead of acknowledging it."""
    return f"Question of the user: {question}\n\n{reminder}\n\nNow answer this question."


__all__ = [
    "EMPTY_REPLY_REMINDER",
    "LIST_READ_REMINDER",
    "MEASURE_READ_REMINDER",
    "NO_READ_REMINDER",
    "ORM_AGENT_SYSTEM_PROMPT",
    "build_orm_refusal_prompt",
    "build_read_reminder_message",
    "build_orm_synthesis_prompt",
    "build_orm_agent_messages",
]
