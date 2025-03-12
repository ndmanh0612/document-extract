# database.py
import sqlite3

DB_PATH = "transactions.db"


def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS transactions (
                session_id TEXT PRIMARY KEY,
                filename TEXT,
                status TEXT,
                callback_url TEXT
            )
            """
        )
        conn.commit()


def update_transaction(session_id: str, status: str):
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE transactions SET status = ? WHERE session_id = ?",
            (status, session_id),
        )
        conn.commit()


def insert_transaction(session_id: str, filename: str, status: str, callback_url: str):
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO transactions (session_id, filename, status, callback_url) VALUES (?, ?, ?, ?)",
            (session_id, filename, status, callback_url),
        )
        conn.commit()