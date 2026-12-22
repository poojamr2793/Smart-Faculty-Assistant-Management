
import mysql.connector
from config import Config


def get_db_connection():
    if not Config.DB_PASSWORD:
        raise RuntimeError("Set DB_PASSWORD in the project .env file.")

    return mysql.connector.connect(
        host=Config.DB_HOST,
        port=Config.DB_PORT,
        user=Config.DB_USER,
        password=Config.DB_PASSWORD,
        database=Config.DB_NAME,
        connection_timeout=Config.DB_CONNECTION_TIMEOUT,
        use_pure=True
    )
