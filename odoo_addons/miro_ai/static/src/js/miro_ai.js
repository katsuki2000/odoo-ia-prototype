/** @odoo-module **/

import { registry } from "@web/core/registry";
import { Component, useState, useRef, onPatched, onMounted, markup } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { ConnectionAbortedError } from "@web/core/network/rpc_service";
import {
    cancelledContent,
    communicationErrorLabel,
    connectionErrorLabel,
    exchangeCountLabel,
    loadHistoryErrorLabel,
    loadSessionErrorLabel,
    microphoneErrorLabel,
    senderLabel,
    systrayInitialContent,
    truncatedFileLabel,
    verifyLinkLabel,
} from "@miro_ai/js/miro_ai_labels";
import { formatMarkdown } from "@miro_ai/js/miro_ai_markdown";

const POLL_INTERVAL_MS = 2000;

/** True when the rpc was aborted by cancelRequest() rather than by a network or server failure. */
function isRequestCancelled(error) {
    return error instanceof ConnectionAbortedError;
}

/** Chat message with defaults; callers override only what differs. */
function createMessage(id, sender, content, extra = {}) {
    return Object.assign({
        id,
        sender,
        content,
        formattedContent: markup(formatMarkdown(content)),
        cancelled: false,
    }, extra);
}

function newSessionId() {
    return "systray_session_" + Date.now();
}

/** Rebuilds the message list of a stored conversation so it can be resumed. */
function buildMessagesFromHistory(history) {
    const messages = [];
    let nextId = 1;
    for (const turn of history || []) {
        messages.push(createMessage(nextId++, "user", turn.question || ""));
        messages.push(createMessage(nextId++, "bot", turn.answer || "", {
            verifyLink: turn.verify_link || null,
        }));
    }
    return { messages, nextId };
}

/** Base64 content of a file or recording, without the data-URL prefix. */
function readAsBase64(blob) {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result.split(",")[1]);
        reader.onerror = () => reject(reader.error);
        reader.readAsDataURL(blob);
    });
}

/** Displays an Odoo UTC date (naive ISO string) in the user's local time. */
function formatSessionDate(isoString) {
    if (!isoString) return "";
    try {
        const date = new Date(isoString.endsWith("Z") ? isoString : isoString + "Z");
        return date.toLocaleString();
    } catch (e) {
        return isoString;
    }
}

/** Exposes the navbar background as --miro-brand-color so the send button and bubbles follow the theme (read once at mount). */
function applyBrandColorFromHeader() {
    const navbar = document.querySelector(".o_main_navbar");
    if (!navbar) {
        return;
    }
    const bg = window.getComputedStyle(navbar).backgroundColor;
    if (bg) {
        document.documentElement.style.setProperty("--miro-brand-color", bg);
    }
}


/** Navbar item that toggles the chat drawer. */
export class MiroAiSystray extends Component {
    static template = "miro_ai.SystrayItem";

    setup() {
        this.rpc = useService("rpc");
        this.notification = useService("notification");
        this.action = useService("action");
        this.company = useService("company");
        this.pendingRequest = null;

        this.state = useState({
            isOpen: false,
            loading: false,
            inputQuestion: "",
            sessionId: newSessionId(),
            messages: [createMessage(1, "bot", systrayInitialContent())],
            nextMsgId: 2,
            source: "system",
            showHistory: false,
            loadingSessions: false,
            sessions: [],
            attachments: [],
            uploading: false,
            recording: false,
            transcribing: false,
        });

        this.drawerMessages = useRef("drawerMessages");
        this.drawerInput = useRef("drawerInput");
        this.fileInput = useRef("fileInput");

        onPatched(() => {
            if (this.drawerMessages.el) {
                this.drawerMessages.el.scrollTop = this.drawerMessages.el.scrollHeight;
            }
            this.fitInput();
        });

        onMounted(() => applyBrandColorFromHeader());
    }

    formatSessionDate(isoString) {
        return formatSessionDate(isoString);
    }

    getSenderLabel(msg) {
        return senderLabel(msg.sender);
    }

    getExchangeCountLabel(count) {
        return exchangeCountLabel(count);
    }

    getVerifyLinkLabel(msg) {
        return verifyLinkLabel(msg.verifyLink.label);
    }

    /** Opens in Odoo the list the agent read, under the user's rights; model and domain come from the backend evidence, not the answer text. */
    openVerifyLink(link) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name: link.label,
            res_model: link.model,
            domain: link.domain,
            views: [[false, "list"], [false, "form"]],
            target: "current",
        });
    }

    /** Grows the question box with its content; the CSS max-height makes it scroll beyond. */
    fitInput() {
        const input = this.drawerInput.el;
        if (input) {
            input.style.height = "auto";
            input.style.height = `${input.scrollHeight + input.offsetHeight - input.clientHeight}px`;
        }
    }

    resetConversation() {
        this.state.messages = [createMessage(1, "bot", systrayInitialContent())];
        this.state.nextMsgId = 2;
        this.state.sessionId = newSessionId();
        this.state.attachments = [];
    }

    startNewConversation() {
        this.resetConversation();
        this.state.showHistory = false;
    }

    toggleHistory() {
        this.state.showHistory = !this.state.showHistory;
        if (this.state.showHistory) {
            this.loadSessions();
        }
    }

    async loadSessions() {
        this.state.loadingSessions = true;
        try {
            const sessions = await this.rpc("/miro_ai/sessions", {});
            this.state.sessions = sessions || [];
        } catch (error) {
            console.error("MIRO AI Systray: loading the history failed:", error);
            this.notification.add(loadHistoryErrorLabel(), { type: "danger" });
        } finally {
            this.state.loadingSessions = false;
        }
    }

    async loadSession(sessionId) {
        if (!sessionId || this.state.loading) {
            return;
        }
        this.state.loading = true;
        try {
            const history = await this.rpc("/miro_ai/history", { session_id: sessionId });
            const { messages, nextId } = buildMessagesFromHistory(history);
            if (messages.length) {
                this.state.messages = messages;
                this.state.nextMsgId = nextId;
            }
            this.state.sessionId = sessionId;
            this.state.attachments = [];
            this.state.showHistory = false;
        } catch (error) {
            console.error("MIRO AI Systray: loading the session failed:", error);
            this.notification.add(loadSessionErrorLabel(), { type: "danger" });
        } finally {
            this.state.loading = false;
        }
    }

    toggleDrawer() {
        this.state.isOpen = !this.state.isOpen;
    }

    closeDrawer() {
        this.state.isOpen = false;
    }

    onKeyDown(ev) {
        if (ev.key === "Enter" && !ev.shiftKey) {
            ev.preventDefault();
            this.sendMessage();
        }
    }

    /** Stops waiting for the answer; the backend keeps computing, so this is not a kill switch. */
    cancelRequest() {
        this.cancelled = true;
        if (this.pendingRequest && typeof this.pendingRequest.abort === "function") {
            this.pendingRequest.abort();
        }
    }

    /** Submits the question, then polls /miro_ai/ask_result until the answer is ready. */
    async askAndWait(rpcPayload) {
        this.cancelled = false;
        this.pendingRequest = this.rpc("/miro_ai/ask", rpcPayload);
        const submitted = await this.pendingRequest;
        if (!submitted.job_id) {
            return submitted;
        }
        for (;;) {
            await new Promise((resolve) => setTimeout(resolve, POLL_INTERVAL_MS));
            if (this.cancelled) {
                throw new ConnectionAbortedError("Request cancelled by the user.");
            }
            this.pendingRequest = this.rpc("/miro_ai/ask_result", {
                job_id: submitted.job_id,
                session_id: submitted.session_id,
            });
            const result = await this.pendingRequest;
            if (result.status !== "pending") {
                return { session_id: submitted.session_id, ...result };
            }
        }
    }

    selectSource(name) {
        this.state.source = name;
    }

    /** Calls a MIRO AI route and shows its error; the answer, or null when the call failed. */
    async callRoute(route, payload) {
        try {
            const result = await this.rpc(route, payload);
            if (!result.error) {
                return result;
            }
            this.notification.add(result.error, { type: "danger" });
        } catch (error) {
            console.error("MIRO AI Systray: call failed:", route, error);
            this.notification.add(connectionErrorLabel(), { type: "danger" });
        }
        return null;
    }

    get canRecord() {
        return Boolean(navigator.mediaDevices && window.MediaRecorder);
    }

    pickFile() {
        this.fileInput.el.click();
    }

    async onFilePicked(ev) {
        const file = ev.target.files[0];
        ev.target.value = "";
        if (!file) {
            return;
        }
        this.state.uploading = true;
        let attached = null;
        try {
            attached = await this.callRoute("/miro_ai/attach", {
                session_id: this.state.sessionId,
                filename: file.name,
                content_base64: await readAsBase64(file),
            });
        } finally {
            this.state.uploading = false;
        }
        if (attached) {
            this.state.attachments = [...this.state.attachments.filter((a) => a.name !== attached.name), attached];
            if (attached.truncated) {
                this.notification.add(truncatedFileLabel(attached.name), { type: "warning" });
            }
        }
    }

    async removeAttachment(name) {
        if (await this.callRoute("/miro_ai/detach", { session_id: this.state.sessionId, name })) {
            this.state.attachments = this.state.attachments.filter((a) => a.name !== name);
        }
    }

    /** Starts or stops the recording; the transcription lands in the question box for the user to review. */
    async toggleRecording() {
        if (this.state.recording) {
            this.recorder.stop();
            return;
        }
        try {
            const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
            const parts = [];
            this.recorder = new MediaRecorder(stream);
            this.recorder.ondataavailable = (ev) => parts.push(ev.data);
            this.recorder.onstop = () => {
                stream.getTracks().forEach((track) => track.stop());
                this.transcribe(new Blob(parts, { type: this.recorder.mimeType }));
            };
            this.recorder.start();
            this.state.recording = true;
        } catch (error) {
            console.error("MIRO AI Systray: microphone unavailable:", error);
            this.notification.add(microphoneErrorLabel(), { type: "danger" });
        }
    }

    async transcribe(recording) {
        this.state.recording = false;
        this.state.transcribing = true;
        let result = null;
        try {
            result = await this.callRoute("/miro_ai/transcribe", { audio_base64: await readAsBase64(recording) });
        } finally {
            this.state.transcribing = false;
        }
        if (result && result.text) {
            this.state.inputQuestion = `${this.state.inputQuestion} ${result.text}`.trim();
        }
    }

    async sendMessage() {
        const question = this.state.inputQuestion.trim();
        if (!question || this.state.loading) {
            return;
        }

        this.state.messages.push(createMessage(this.state.nextMsgId++, "user", question));
        this.state.inputQuestion = "";
        this.state.loading = true;

        const rpcPayload = {
            question: question,
            session_id: this.state.sessionId,
            source_mode: this.state.source,
            company_id: this.company.currentCompany.id,
        };

        try {
            const response = await this.askAndWait(rpcPayload);

            if (response && response.answer) {
                this.state.messages.push(createMessage(this.state.nextMsgId++, "bot", response.answer, {
                    verifyLink: response.verify_link || null,
                }));
                if (response.session_id) {
                    this.state.sessionId = response.session_id;
                }
            } else {
                throw new Error("Empty answer from the assistant.");
            }
        } catch (error) {
            if (isRequestCancelled(error)) {
                this.state.messages.push(createMessage(this.state.nextMsgId++, "bot", cancelledContent(), {
                    cancelled: true,
                }));
            } else {
                console.error("MIRO AI Systray error:", error);
                const errMsg = communicationErrorLabel();
                this.state.messages.push(createMessage(this.state.nextMsgId++, "bot", errMsg));
                this.notification.add(connectionErrorLabel(), { type: "danger" });
            }
        } finally {
            this.pendingRequest = null;
            this.state.loading = false;
        }
    }
}

export const miroAiSystrayItem = {
    Component: MiroAiSystray,
};

registry.category("systray").add("miro_ai.SystrayItem", miroAiSystrayItem, { sequence: 40 });
