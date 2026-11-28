/** @odoo-module **/

import { _t } from "@web/core/l10n/translation";

// Kept apart on purpose: Odoo's Babel extraction fails on the regex literals of miro_ai_markdown.js and would miss _t() calls placed there.

export const systrayInitialContent = () => _t("Hello! Please ask a question");

export const cancelledContent = () => _t("Question cancelled.");

export const loadHistoryErrorLabel = () => _t("Unable to load the conversation history.");

export const loadSessionErrorLabel = () => _t("Unable to load this conversation.");

export const communicationErrorLabel = () => _t("Error communicating with the MIRO AI assistant.");

export const connectionErrorLabel = () => _t("MIRO AI connection error.");

export const senderLabel = (sender) => (sender === "user" ? _t("You") : "MIRO AI");

export const exchangeCountLabel = (count) => _t("%s exchange(s)", count);

export const verifyLinkLabel = (label) => _t("Check in Odoo: %s", label);

export const truncatedFileLabel = (name) => _t("%s is long: only its beginning is used.", name);

export const microphoneErrorLabel = () => _t("The microphone is not available.");
