
import os
import smtplib
from email.message import EmailMessage
from dotenv import load_dotenv

load_dotenv()


def send_parent_email(parent_email, subject, message):

    mail_address = os.getenv("MAIL_ADDRESS")
    app_password = os.getenv("MAIL_APP_PASSWORD")

    if not mail_address or not app_password:
        return False, "Email credentials are missing"

    if not parent_email:
        return False, "Parent email is missing"

    email = EmailMessage()
    email["Subject"] = subject
    email["From"] = mail_address
    email["To"] = parent_email
    email.set_content(message)

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
            server.login(mail_address, app_password.replace(" ", ""))
            server.send_message(email)

        return True, "Email sent successfully"

    except Exception as e:
        print("Email error:", e)
        return False, str(e)
