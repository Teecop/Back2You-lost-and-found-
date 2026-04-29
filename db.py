import sqlite3
import os


# =========================
# DB CONNECTION
# =========================
def get_db_connection():
    os.makedirs("instance", exist_ok=True)
    conn = sqlite3.connect("instance/users.db")
    conn.row_factory = sqlite3.Row
    return conn


# =========================
# INIT DATABASE
# =========================
def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        email TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        verified INTEGER DEFAULT 0,
        verification_token TEXT,
        is_admin INTEGER DEFAULT 0
    )
    """)

    try:
        cursor.execute("ALTER TABLE users ADD COLUMN is_admin INTEGER DEFAULT 0")
    except:
        pass

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        item_type TEXT,
        title TEXT,
        description TEXT,
        status TEXT DEFAULT 'pending',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    try:
        cursor.execute("ALTER TABLE items ADD COLUMN status TEXT DEFAULT 'pending'")
    except:
        pass

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS item_images (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        item_id INTEGER,
        image_path TEXT
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS matches (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lost_item_id INTEGER,
        found_item_id INTEGER,
        match_score REAL DEFAULT 0.0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS app_settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """)

    cursor.execute("""
    INSERT OR IGNORE INTO app_settings (key, value)
    VALUES ('active_model', 'clip')
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        match_id INTEGER NOT NULL,
        sender_id INTEGER NOT NULL,
        message TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    conn.commit()
    conn.close()


# =========================
# CONFIRMATION FUNCTION
# =========================
def confirm_action(action_name):
    confirm = input(f"⚠️ Type YES to confirm {action_name}: ")
    return confirm == "YES"


# =========================
# DELETE FUNCTIONS
# =========================

def delete_all_except_admins():
    if not confirm_action("DELETE ALL DATA (except admins)"):
        print("❌ Cancelled")
        return

    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("DELETE FROM messages")
    cursor.execute("DELETE FROM matches")
    cursor.execute("DELETE FROM item_images")
    cursor.execute("DELETE FROM items")
    cursor.execute("DELETE FROM users WHERE is_admin = 0")

    conn.commit()
    conn.close()

    print("✅ All data deleted (admins preserved)")


def delete_messages():
    if not confirm_action("DELETE ALL MESSAGES"):
        print("❌ Cancelled")
        return

    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("DELETE FROM messages")

    conn.commit()
    conn.close()

    print("✅ All messages deleted")


def delete_items():
    if not confirm_action("DELETE ALL POSTS"):
        print("❌ Cancelled")
        return

    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("DELETE FROM item_images")
    cursor.execute("DELETE FROM matches")
    cursor.execute("DELETE FROM items")

    conn.commit()
    conn.close()

    print("✅ All posts/items deleted")


def delete_matches():
    if not confirm_action("DELETE ALL MATCHES"):
        print("❌ Cancelled")
        return

    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("DELETE FROM matches")

    conn.commit()
    conn.close()

    print("✅ All matches deleted")


# =========================
# MENU
# =========================
if __name__ == "__main__":
    while True:
        print("\n=== DATABASE CONTROL PANEL ===")
        print("1. Delete everything (keep admins)")
        print("2. Delete messages only")
        print("3. Delete posts/items only")
        print("4. Delete matches only")
        print("5. Exit")

        choice = input("Enter choice: ")

        if choice == "1":
            delete_all_except_admins()

        elif choice == "2":
            delete_messages()

        elif choice == "3":
            delete_items()

        elif choice == "4":
            delete_matches()

        elif choice == "5":
            print("👋 Exiting...")
            break

        else:
            print("❌ Invalid option")