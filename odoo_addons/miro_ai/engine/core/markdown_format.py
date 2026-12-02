"""Plain-text subset rendered by the Odoo assistant panel (odoo_addons/miro_ai/static/src/js/miro_ai_markdown.js)."""

MARKDOWN_FORMAT_RULES = (
    "Write plain text, in short paragraphs. Only **bold**, *italic*, `code` "
    'and links ("[text](url)") are formatted on screen. '
    'Use no table, no heading ("#"), no numbered list, no sub-list and no HTML tag: '
    "they would be shown as they are, unreadable for the user. "
    'To enumerate, write one line per item, each starting with "- "; '
    'give a table back line by line, as "- label: value".'
)
