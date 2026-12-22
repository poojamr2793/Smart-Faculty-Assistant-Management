
from getpass import getpass
from werkzeug.security import generate_password_hash
from db_config import get_db_connection

name = input("Enter your full name: ").strip()
email = input("Enter your email: ").strip()
password = getpass("Create your password: ")

if not name or not email or not password:
    print("Name, email, and password are required.")
    raise SystemExit(1)

conn = None
cursor = None

try:
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        INSERT INTO users
            (full_name, email, password_hash, role)
        VALUES (%s, %s, %s, %s)
        """,
        (
            name,
            email,
            generate_password_hash(password),
            "faculty"
        )
    )

    conn.commit()
    print("Faculty account created successfully!")

except Exception as error:
    if conn is not None:
        conn.rollback()
    print("Account creation failed:", error)

finally:
    if cursor is not None:
        cursor.close()
    if conn is not None:
        conn.close()
