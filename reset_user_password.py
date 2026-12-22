from getpass import getpass

from werkzeug.security import generate_password_hash

from db_config import get_db_connection


def main() -> int:
    email = input("Account email: ").strip()
    password = getpass("New password (input hidden): ")
    confirmation = getpass("Confirm new password: ")

    if not email:
        print("Email is required.")
        return 1

    if len(password) < 8:
        print("Password must contain at least 8 characters.")
        return 1

    if password != confirmation:
        print("Passwords do not match.")
        return 1

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        cursor.execute(
            "SELECT COUNT(*) FROM users WHERE email = %s",
            (email,)
        )

        if cursor.fetchone()[0] != 1:
            print("Expected exactly one login account for that email.")
            return 1

        cursor.execute(
            "UPDATE users SET password_hash = %s WHERE email = %s",
            (generate_password_hash(password), email)
        )
        connection.commit()
        print("Password updated. You can now sign in with the new password.")
        return 0

    except Exception as error:
        if connection is not None:
            connection.rollback()
        print("Password reset failed:", type(error).__name__)
        return 1

    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None:
            connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
