
from getpass import getpass
from werkzeug.security import generate_password_hash
from db_config import get_db_connection

connection = None
cursor = None

try:
    student_id = int(input("Enter student ID: "))

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    cursor.execute("""
        SELECT student_id, name, email
        FROM students
        WHERE student_id = %s
    """, (student_id,))

    student = cursor.fetchone()

    if not student:
        print("Student ID not found.")
    elif not student["email"]:
        print("This student does not have an email address.")
    else:
        cursor.execute("""
            SELECT id FROM users
            WHERE student_id = %s OR email = %s
        """, (student_id, student["email"]))

        existing = cursor.fetchone()

        if existing:
            print("An account already exists for this student or email.")
        else:
            password = getpass("Enter temporary password: ")
            confirm = getpass("Confirm password: ")

            if len(password) < 8:
                print("Password must contain at least 8 characters.")
            elif password != confirm:
                print("Passwords do not match.")
            else:
                password_hash = generate_password_hash(password)

                cursor.execute("""
                    INSERT INTO users
                    (full_name, email, password_hash, role, student_id)
                    VALUES (%s, %s, %s, 'student', %s)
                """, (
                    student["name"],
                    student["email"],
                    password_hash,
                    student_id
                ))

                connection.commit()
                print("Student login account created successfully!")
                print("Student name:", student["name"])
                print("Login email:", student["email"])

except Exception as e:
    if connection:
        connection.rollback()
    print("Error:", e)

finally:
    if cursor:
        cursor.close()
    if connection:
        connection.close()
