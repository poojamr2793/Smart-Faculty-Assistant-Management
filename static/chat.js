document.addEventListener("DOMContentLoaded", () => {
    const form = document.querySelector("[data-chat-form]");
    const messages = document.querySelector("[data-chat-messages]");
    if (!form || !messages) {
        return;
    }

    const input = form.querySelector("[name='message']");
    const submitButton = form.querySelector("[data-chat-submit]");
    const errorMessage = document.querySelector("[data-chat-error]");
    const history = [];
    const renderAssistantContent = (container, content) => {
    container.replaceChildren();

    const lines = content.split("\n");

    lines.forEach((line) => {
        const trimmed = line.trim();

        if (!trimmed) return;

        // Horizontal line
        if (/^([-*_])\1{2,}$/.test(trimmed)) {
            container.append(document.createElement("hr"));
            return;
        }

        // Headings
        const headingMatch = trimmed.match(/^(#{1,6})\s+(.+)$/);

        if (headingMatch) {
            const heading = document.createElement(
                `h${headingMatch[1].length}`
            );
            addInlineFormatting(heading, headingMatch[2]);
            container.append(heading);
            return;
        }

        // Bullet points
        const bulletMatch = trimmed.match(/^[-*+]\s+(.+)$/);

        if (bulletMatch) {
            const item = document.createElement("div");
            item.className = "assistant-chat-bullet";
            item.textContent = "• ";
            addInlineFormatting(item, bulletMatch[1]);
            container.append(item);
            return;
        }

        // Normal paragraphs
        const paragraph = document.createElement("p");
        addInlineFormatting(paragraph, trimmed);
        container.append(paragraph);
    });
};

const addInlineFormatting = (element, text) => {
    const parts = text.split(/(\*\*[^*]+\*\*)/g);

    parts.forEach((part) => {
        if (part.startsWith("**") && part.endsWith("**")) {
            const bold = document.createElement("strong");
            bold.textContent = part.slice(2, -2);
            element.append(bold);
        } else {
            element.append(document.createTextNode(part));
        }
    });
};
    const appendMessage = (role, content) => {
        const article = document.createElement("article");
        article.className = `assistant-message assistant-message-${role === "user" ? "user" : "bot"}`;

        const label = document.createElement("span");
        label.className = "assistant-message-label";
        label.textContent = role === "user" ? "You" : "Assistant";
        const paragraph = document.createElement("p");
        if (role === "assistant") {
    renderAssistantContent(paragraph, content);
} else {
    paragraph.textContent = content;
}
        article.append(label, paragraph);
        messages.append(article);
        messages.scrollTop = messages.scrollHeight;
        return article;
    };

    const sendMessage = async (message) => {
        errorMessage.hidden = true;
        submitButton.disabled = true;
        input.disabled = true;
        appendMessage("user", message);
        const pending = appendMessage("assistant", "Thinking...");

        try {
            const response = await fetch(form.dataset.endpoint, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ message, history })
            });
            const result = await response.json();
            if (!response.ok) {
                throw new Error(result.error || "The assistant could not answer. Please try again.");
            }
            if (typeof result.answer !== "string" || !result.answer.trim()) {
                throw new Error("The assistant returned an empty answer. Please try again.");
            }

            history.push(
                { role: "user", content: message },
                { role: "assistant", content: result.answer }
            );
            if (history.length > 10) {
                history.splice(0, history.length - 10);
            }
            renderAssistantContent(
    pending.querySelector("p"),
    result.answer
);
        } catch (error) {
            pending.remove();
            errorMessage.textContent = error instanceof Error
                ? error.message
                : "The assistant could not answer. Please try again.";
            errorMessage.hidden = false;
        } finally {
            submitButton.disabled = false;
            input.disabled = false;
            input.focus();
        }
    };

    form.addEventListener("submit", (event) => {
        event.preventDefault();
        const message = input.value.trim();
        if (message && message.length <= 2000 && !submitButton.disabled) {
            input.value = "";
            sendMessage(message);
        }
    });

    input.addEventListener("keydown", (event) => {
        if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            form.requestSubmit();
        }
    });

    document.querySelectorAll("[data-chat-suggestion]").forEach((button) => {
        button.addEventListener("click", () => {
            if (!submitButton.disabled) {
                sendMessage(button.dataset.chatSuggestion);
            }
        });
    });
});
