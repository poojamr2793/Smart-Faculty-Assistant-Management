
from notification_service import send_parent_email

recipient = input("Enter your own Gmail address: ")

success, result = send_parent_email(
    recipient,
    "Smart Faculty Assistant - Test Email",
    "Hello! This is a test email from my MCA project."
)

print(result)
