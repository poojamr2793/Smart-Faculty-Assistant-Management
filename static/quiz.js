
document.addEventListener("DOMContentLoaded", () => {
    const form = document.querySelector("[data-quiz-form]");
    if (!form) return;

    const generateButton = form.querySelector('button[type="submit"]');
    const errorMessage = document.querySelector("[data-quiz-error]");
    const results = document.querySelector("[data-quiz-results]");
    const questionsContainer = document.querySelector("[data-quiz-questions]");
    const answerForm = document.querySelector("[data-quiz-answer-form]");
    const score = document.querySelector("[data-quiz-score]");
    const submitButton = answerForm.querySelector("[data-quiz-submit]");
    const printButton = document.querySelector("[data-quiz-print]");

    let questions = [];
    let submitted = false;

    const appendText = (parent, tag, className, text) => {
        const element = document.createElement(tag);
        if (className) element.className = className;
        element.textContent = text;
        parent.append(element);
        return element;
    };

    const renderQuestions = () => {
        questionsContainer.replaceChildren();
        score.replaceChildren();
        score.hidden = true;
        submitted = false;

        submitButton.disabled = false;
        submitButton.textContent = "Check answers";

        questions.forEach((question, questionIndex) => {
            const fieldset = document.createElement("fieldset");
            fieldset.className = "quiz-question";

            appendText(
                fieldset,
                "legend",
                "quiz-question-title",
                `${questionIndex + 1}. ${question.question || question.prompt}`
            );

            question.options.forEach((option, optionIndex) => {
                const label = document.createElement("label");
                label.className = "quiz-option";

                const input = document.createElement("input");
                input.type = "radio";
                input.name = `question-${questionIndex}`;
                input.value = String(optionIndex);
                input.required = true;

                label.append(input, document.createTextNode(` ${option}`));
                fieldset.append(label);
            });

            const feedback = appendText(
                fieldset,
                "p",
                "quiz-explanation",
                ""
            );

            feedback.dataset.feedbackFor = String(questionIndex);
            feedback.hidden = true;

            questionsContainer.append(fieldset);
        });
    };

    // Generate quiz
    form.addEventListener("submit", async (event) => {
        event.preventDefault();

        errorMessage.hidden = true;
        results.hidden = true;
        generateButton.disabled = true;
        generateButton.textContent = "Generating...";

        const formData = new FormData(form);

        const requestBody = {
            subject_id: Number(formData.get("subject_id")),
            topic: formData.get("topic"),
            difficulty: formData.get("difficulty"),
            question_count: Number(formData.get("question_count"))
        };

        try {
            const response = await fetch(form.dataset.endpoint, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(requestBody)
            });

            const data = await response.json();

            if (!response.ok) {
                throw new Error(data.error || "Quiz generation failed.");
            }

            if (!Array.isArray(data.questions) || data.questions.length < 1) {
                throw new Error("No questions were returned.");
            }

            questions = data.questions;

            document.querySelector("[data-quiz-subject]").textContent =
                data.subject;

            document.querySelector("[data-quiz-description]").textContent =
                `${requestBody.difficulty.toUpperCase()} difficulty · ` +
                `${questions.length} questions`;

            renderQuestions();
            results.hidden = false;
            results.scrollIntoView({ behavior: "smooth", block: "start" });

        } catch (error) {
            errorMessage.textContent = error instanceof Error
                ? error.message
                : "Quiz generation failed. Please try again.";

            errorMessage.hidden = false;

        } finally {
            generateButton.disabled = false;
            generateButton.textContent = "Generate quiz";
        }
    });

    // Check answers and display results
    answerForm.addEventListener("submit", (event) => {
        event.preventDefault();

        if (submitted || !answerForm.reportValidity()) return;

        let correctCount = 0;

        questions.forEach((question, questionIndex) => {
            const selected = answerForm.querySelector(
                `input[name="question-${questionIndex}"]:checked`
            );

            if (!selected) return;

            const selectedIndex = Number(selected.value);
            const correctIndex = Number(question.correct_answer);
            const isCorrect = selectedIndex === correctIndex;

            if (isCorrect) correctCount++;

            const fieldset = selected.closest("fieldset");
            const feedback = fieldset.querySelector(
                `[data-feedback-for="${questionIndex}"]`
            );

            const labels = fieldset.querySelectorAll(".quiz-option");

            labels.forEach((label, index) => {
                label.classList.remove("is-correct", "is-incorrect");

                const input = label.querySelector("input");
                input.disabled = true;

                if (index === correctIndex) {
                    label.classList.add("is-correct");
                }

                if (index === selectedIndex && !isCorrect) {
                    label.classList.add("is-incorrect");
                }
            });

            feedback.replaceChildren();
            feedback.className = "quiz-explanation";
            feedback.classList.add(isCorrect ? "is-correct" : "is-incorrect");

            appendText(
                feedback,
                "strong",
                "quiz-feedback-status",
                isCorrect ? "Correct answer" : "Incorrect answer"
            );

            if (!isCorrect) {
                appendText(
                    feedback,
                    "span",
                    "quiz-correct-answer",
                    ` Correct option: ${question.options[correctIndex]}`
                );
            }

            if (question.explanation) {
                appendText(
                    feedback,
                    "p",
                    "quiz-feedback-detail",
                    question.explanation
                );
            }

            feedback.hidden = false;
        });

        const total = questions.length;
        const wrongCount = total - correctCount;
        const percentage = Math.round((correctCount / total) * 100);

        let message;
        let resultClass;

        if (percentage >= 80) {
            message = "Excellent work! You have a strong understanding.";
            resultClass = "excellent";
        } else if (percentage >= 60) {
            message = "Good effort! Keep practising to improve further.";
            resultClass = "good";
        } else if (percentage >= 40) {
            message = "Keep learning. Review the explanations below.";
            resultClass = "practice";
        } else {
            message = "Keep practising. Every attempt is a chance to improve.";
            resultClass = "practice";
        }

        // Build a professional result summary
        score.replaceChildren();
        score.className = "quiz-score";

        const header = document.createElement("div");
        header.className = "quiz-result-header";

        appendText(header, "p", "quiz-result-eyebrow", "QUIZ COMPLETED");
        appendText(header, "h3", "quiz-result-title", "Your Results");
        appendText(header, "p", "quiz-result-message", message);
        score.append(header);

        const stats = document.createElement("div");
        stats.className = "quiz-result-stats";

        const addStat = (label, value, className) => {
            const card = document.createElement("div");
            card.className = `quiz-result-stat ${className}`;

            appendText(card, "span", "quiz-stat-label", label);
            appendText(card, "strong", "quiz-stat-value", value);

            stats.append(card);
        };

        addStat("Your score", `${correctCount} / ${total}`, "stat-score");
        addStat("Correct", String(correctCount), "stat-correct");
        addStat("Incorrect", String(wrongCount), "stat-incorrect");

        score.append(stats);

        const progressSection = document.createElement("div");
        progressSection.className = "quiz-result-progress";

        const progressHeader = document.createElement("div");
        progressHeader.className = "quiz-progress-header";

        appendText(progressHeader, "span", "", "Overall percentage");
        appendText(
            progressHeader,
            "strong",
            "quiz-percentage",
            `${percentage}%`
        );

        const progressTrack = document.createElement("div");
        progressTrack.className = "quiz-progress-track";
        progressTrack.setAttribute("role", "progressbar");
        progressTrack.setAttribute("aria-label", "Quiz percentage");
        progressTrack.setAttribute("aria-valuemin", "0");
        progressTrack.setAttribute("aria-valuemax", "100");
        progressTrack.setAttribute("aria-valuenow", String(percentage));

        const progressFill = document.createElement("div");
        progressFill.className = "quiz-progress-fill";
        progressFill.style.width = `${percentage}%`;

        progressTrack.append(progressFill);
        progressSection.append(progressHeader, progressTrack);
        score.append(progressSection);

        const actions = document.createElement("div");
        actions.className = "quiz-result-actions";

        const retakeButton = document.createElement("button");
        retakeButton.type = "button";
        retakeButton.className = "quiz-submit-button";
        retakeButton.textContent = "Retake quiz";

        retakeButton.addEventListener("click", () => {
            renderQuestions();
            results.scrollIntoView({
                behavior: "smooth",
                block: "start"
            });
        });

        actions.append(retakeButton);
        score.append(actions);

        score.classList.add(`result-${resultClass}`);
        score.hidden = false;

        submitted = true;
        submitButton.disabled = true;
        submitButton.textContent = "Quiz submitted";

        score.scrollIntoView({
            behavior: "smooth",
            block: "nearest"
        });
    });

    // Print quiz results
    if (printButton) {
        printButton.addEventListener("click", () => {
            window.print();
        });
    }
});
