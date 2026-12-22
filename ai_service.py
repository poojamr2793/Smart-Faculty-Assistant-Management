
import os
from dotenv import load_dotenv
from google import genai
from google.genai import types
from database_service import get_academic_statistics
load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None


def generate_ai_response(message, history=None):
    if client is None:
        return "Gemini API key is not configured."

    conversation = []

    if history:
        for item in history[-4:]:
            role = "Faculty" if item["role"] == "user" else "Assistant"
            conversation.append(f"{role}: {item['content']}")
        # Retrieve academic statistics from MySQL
    statistics = get_academic_statistics()

    if statistics:
        conversation.append(
            "Current academic statistics from the MySQL database:\n"
            + str(statistics)
        )
    conversation.append(f"Faculty: {message}")

    import time

    for attempt in range(3):
        try:
            response = client.models.generate_content(
                model="gemini-3.8-flash",
                contents="\n".join(conversation),
                config=types.GenerateContentConfig(
                    system_instruction=(
                        "You are Smart Faculty Assistant. "
                        "Give clear and helpful academic answers. "
                        "Never invent student records or marks."
                        "Keep answers concise, well-organized, and direct unless more detail is requested."
                    ),
                    temperature=0.4,
                    max_output_tokens=400
                )
            )

            return response.text or "No response was generated."

        except Exception as e:
            error_message = str(e).upper()
            print("Gemini error:", str(e))

            # Handle daily API quota limit
            if (
                "429" in error_message
                or "RESOURCE_EXHAUSTED" in error_message
                or "QUOTA" in error_message
            ):
                return (
                    "The AI assistant has reached its daily usage limit. "
                    "Please try again after the quota resets. "
                    "You can still ask questions about student records, "
                    "attendance, marks, faculty and notifications."
                )

            # Retry temporary server errors
            if (
                attempt < 2
                and ("503" in error_message or "UNAVAILABLE" in error_message)
            ):
                time.sleep(2 * (attempt + 1))
                continue

            return (
                "Gemini is temporarily unavailable. "
                "Please try again later."
            )


def generate_notes(subject, topic, notes_format):
    if client is None:
        return "Gemini API key is not configured."

    import time

    prompt = f"""
    Create clear academic notes for MCA students.

    Subject: {subject}
    Topic: {topic}
    Notes format: {notes_format}

    Requirements:
    1. Use simple English.
    2. Start with a suitable title.
    3. Explain using clear headings.
    4. Include definitions, key points and examples.
    5. Include advantages and disadvantages if relevant.
    6. End with Points to Remember.
    """

    for attempt in range(3):
        try:
            response = client.models.generate_content(
                model="gemini-3.8-flash",
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=(
                        "You are an academic notes generator. "
                        "Create accurate, structured and student-friendly notes."
                    ),
                    temperature=0.4,
                    max_output_tokens=1500
                )
            )

            return response.text or "No notes were generated."

        except Exception as e:
            error_message = str(e).upper()
            print("Gemini notes error:", str(e))

            if any(word in error_message for word in
                   ["429", "RESOURCE_EXHAUSTED", "QUOTA"]):
                return (
                    "The AI usage limit has been reached. "
                    "Please try again after the quota resets."
                )

            if "503" in error_message or "UNAVAILABLE" in error_message:
                if attempt < 2:
                    time.sleep(3 * (attempt + 1))
                    continue

            return "Gemini is temporarily unavailable. Please try again later."

    return "Unable to generate notes. Please try again later."
