from ai_service import generate_ai_response
import time

print("Testing Gemini connection...")

time.sleep(5)

answer = generate_ai_response(
    "Say hello in one short sentence."
)

print("\nGemini response:")
print(answer)