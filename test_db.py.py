
import mysql.connector
import traceback

print("1. Test started", flush=True)

try:
    print("2. Connecting to MySQL...", flush=True)

    conn = mysql.connector.connect(
        host="127.0.0.1",
        port=3306,
        user="root",
        password="pooja@2003",
        database="smart_faculty_db",
        connection_timeout=5
    )

    print("3. Connection successful:", conn.is_connected(), flush=True)
    conn.close()

except Exception:
    print("4. Connection error:", flush=True)
    traceback.print_exc()

input("Press Enter to exit...")
