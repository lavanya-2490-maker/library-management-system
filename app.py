"""
Library Management System - Backend Server
Zero external dependencies: uses Python standard library (http.server + sqlite3).

Run:
    python app.py
Then open:
    http://localhost:8000
"""

from __future__ import annotations

import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import sys
from datetime import date, datetime, timedelta
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DB_PATH = Path(os.environ.get("DB_PATH", str(BASE_DIR / "library.db")))
DAILY_FINE_RATE = float(os.environ.get("DAILY_FINE_RATE", "10.0"))  # Fine per overdue day (in ₹)
DEFAULT_LOAN_DAYS = int(os.environ.get("DEFAULT_LOAN_DAYS", "14"))
SESSION_COOKIE_NAME = "bibliodesk_session"
SESSION_TTL_HOURS = int(os.environ.get("SESSION_TTL_HOURS", "24"))


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"{salt}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, expected_hex = stored_hash.split("$", 1)
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return hmac.compare_digest(digest.hex(), expected_hex)


def get_db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS books (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                author TEXT NOT NULL,
                isbn TEXT UNIQUE NOT NULL,
                genre TEXT NOT NULL,
                year INTEGER,
                total_copies INTEGER NOT NULL CHECK(total_copies >= 0),
                available_copies INTEGER NOT NULL CHECK(available_copies >= 0),
                shelf TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS members (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                phone TEXT DEFAULT '',
                membership_id TEXT UNIQUE NOT NULL,
                joined_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'inactive'))
            );

            CREATE TABLE IF NOT EXISTS loans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                book_id INTEGER NOT NULL,
                member_id INTEGER NOT NULL,
                issued_at TEXT NOT NULL,
                due_date TEXT NOT NULL,
                returned_at TEXT,
                fine REAL NOT NULL DEFAULT 0,
                notes TEXT DEFAULT '',
                FOREIGN KEY (book_id) REFERENCES books(id),
                FOREIGN KEY (member_id) REFERENCES members(id)
            );

            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                full_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('admin', 'staff')),
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS reservations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                book_id INTEGER NOT NULL,
                member_id INTEGER NOT NULL,
                reserved_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'waiting' CHECK(status IN ('waiting', 'fulfilled', 'cancelled')),
                notes TEXT DEFAULT '',
                FOREIGN KEY (book_id) REFERENCES books(id) ON DELETE CASCADE,
                FOREIGN KEY (member_id) REFERENCES members(id) ON DELETE CASCADE
            );
            """
        )

        # Seed sample reservations if none exist
        res_count = conn.execute("SELECT COUNT(*) FROM reservations").fetchone()[0]
        if res_count == 0:
            book_ids = [r[0] for r in conn.execute("SELECT id FROM books ORDER BY id ASC LIMIT 5").fetchall()]
            member_ids = [r[0] for r in conn.execute("SELECT id FROM members WHERE status = 'active' ORDER BY id ASC LIMIT 4").fetchall()]
            if len(book_ids) >= 2 and len(member_ids) >= 2:
                today_iso = date.today().isoformat()
                conn.executemany(
                    """
                    INSERT INTO reservations (book_id, member_id, reserved_at, status, notes)
                    VALUES (?, ?, ?, 'waiting', ?)
                    """,
                    [
                        (book_ids[0], member_ids[1], (date.today() - timedelta(days=2)).isoformat(), "Notify by phone"),
                        (book_ids[1], member_ids[0], today_iso, "Requested next available copy"),
                    ],
                )

        # Seed default librarian accounts if none exist
        user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if user_count == 0:
            now_iso = datetime.now().isoformat(timespec="seconds")
            conn.executemany(
                """
                INSERT INTO users (username, full_name, password_hash, role, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    ("admin", "Head Librarian", hash_password("admin123"), "admin", now_iso),
                    ("staff", "Desk Staff", hash_password("staff123"), "staff", now_iso),
                ],
            )

        # Seed sample data only when database is empty
        book_count = conn.execute("SELECT COUNT(*) FROM books").fetchone()[0]
        if book_count == 0:
            now = date.today().isoformat()
            sample_books = [
                ("Clean Code", "Robert C. Martin", "978-0132350884", "Technology", 2008, 4, 3, "A-101", now),
                ("Atomic Habits", "James Clear", "978-0735211292", "Self-Help", 2018, 5, 4, "B-204", now),
                ("The Pragmatic Programmer", "Andrew Hunt", "978-0135957059", "Technology", 2019, 3, 2, "A-102", now),
                ("Sapiens", "Yuval Noah Harari", "978-0062316097", "History", 2015, 4, 3, "C-301", now),
                ("To Kill a Mockingbird", "Harper Lee", "978-0061120084", "Fiction", 1960, 6, 5, "D-110", now),
                ("1984", "George Orwell", "978-0451524935", "Fiction", 1949, 4, 4, "D-112", now),
                ("A Brief History of Time", "Stephen Hawking", "978-0553380163", "Science", 1988, 3, 2, "E-205", now),
                ("Deep Work", "Cal Newport", "978-1455586691", "Self-Help", 2016, 3, 3, "B-208", now),
                ("Introduction to Algorithms", "Thomas H. Cormen", "978-0262033848", "Technology", 2009, 2, 1, "A-115", now),
                ("The Great Gatsby", "F. Scott Fitzgerald", "978-0743273565", "Fiction", 1925, 4, 4, "D-118", now),
            ]
            conn.executemany(
                """
                INSERT INTO books (title, author, isbn, genre, year, total_copies, available_copies, shelf, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                sample_books,
            )

            sample_members = [
                ("Aarav Sharma", "aarav.sharma@example.com", "9876543210", "LIB-1001", (date.today() - timedelta(days=120)).isoformat(), "active"),
                ("Priya Nair", "priya.nair@example.com", "9876543211", "LIB-1002", (date.today() - timedelta(days=95)).isoformat(), "active"),
                ("Rohan Verma", "rohan.verma@example.com", "9876543212", "LIB-1003", (date.today() - timedelta(days=60)).isoformat(), "active"),
                ("Sneha Patel", "sneha.patel@example.com", "9876543213", "LIB-1004", (date.today() - timedelta(days=45)).isoformat(), "active"),
                ("Karthik Reddy", "karthik.reddy@example.com", "9876543214", "LIB-1005", (date.today() - timedelta(days=200)).isoformat(), "inactive"),
            ]
            conn.executemany(
                """
                INSERT INTO members (name, email, phone, membership_id, joined_at, status)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                sample_members,
            )

            today = date.today()
            sample_loans = [
                # Active loan (due soon)
                (1, 1, (today - timedelta(days=5)).isoformat(), (today + timedelta(days=9)).isoformat(), None, 0.0, ""),
                # Overdue loan
                (2, 2, (today - timedelta(days=21)).isoformat(), (today - timedelta(days=7)).isoformat(), None, 0.0, "Reminder sent"),
                # Active loan
                (3, 3, (today - timedelta(days=3)).isoformat(), (today + timedelta(days=11)).isoformat(), None, 0.0, ""),
                # Overdue loan
                (4, 4, (today - timedelta(days=18)).isoformat(), (today - timedelta(days=4)).isoformat(), None, 0.0, ""),
                # Active loan
                (5, 1, (today - timedelta(days=2)).isoformat(), (today + timedelta(days=12)).isoformat(), None, 0.0, ""),
                # Active loan
                (7, 2, (today - timedelta(days=6)).isoformat(), (today + timedelta(days=8)).isoformat(), None, 0.0, ""),
                # Returned loan
                (9, 3, (today - timedelta(days=30)).isoformat(), (today - timedelta(days=16)).isoformat(), (today - timedelta(days=14)).isoformat(), 20.0, "Returned 2 days late"),
            ]
            conn.executemany(
                """
                INSERT INTO loans (book_id, member_id, issued_at, due_date, returned_at, fine, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                sample_loans,
            )


def calculate_fine(due_date_str: str, ref_date: date | None = None) -> tuple[int, float]:
    due = date.fromisoformat(due_date_str)
    today = ref_date or date.today()
    overdue_days = max(0, (today - due).days)
    return overdue_days, round(overdue_days * DAILY_FINE_RATE, 2)


def row_to_loan(row: sqlite3.Row) -> dict:
    item = dict(row)
    today = date.today()
    if item["returned_at"]:
        item["status"] = "returned"
        item["overdue_days"] = 0
        item["current_fine"] = item["fine"]
    else:
        overdue_days, current_fine = calculate_fine(item["due_date"], today)
        item["overdue_days"] = overdue_days
        item["current_fine"] = current_fine
        item["status"] = "overdue" if overdue_days > 0 else "active"
    return item


class LibraryHandler(BaseHTTPRequestHandler):
    server_version = "LibraryManagement/1.0"

    def log_message(self, format: str, *args) -> None:
        print(f"[{datetime.now().strftime('%H:%M:%S')}] {self.address_string()} - {format % args}")

    def send_json(self, data, status: int = HTTPStatus.OK, extra_headers: list[tuple[str, str]] | None = None) -> None:
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers:
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def send_error_json(self, message: str, status: int = HTTPStatus.BAD_REQUEST) -> None:
        self.send_json({"error": message}, status=status)

    def get_session_token(self) -> str | None:
        auth_header = self.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            return auth_header[7:].strip() or None
        cookie_header = self.headers.get("Cookie", "")
        if cookie_header:
            cookie = SimpleCookie()
            cookie.load(cookie_header)
            morsel = cookie.get(SESSION_COOKIE_NAME)
            if morsel and morsel.value:
                return morsel.value
        return None

    def get_current_user(self) -> dict | None:
        token = self.get_session_token()
        if not token:
            return None
        now_iso = datetime.now().isoformat(timespec="seconds")
        with get_db() as conn:
            row = conn.execute(
                """
                SELECT u.id, u.username, u.full_name, u.role, u.created_at, s.expires_at
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token = ?
                """,
                (token,),
            ).fetchone()
            if not row:
                return None
            if row["expires_at"] < now_iso:
                conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
                return None
        return {
            "id": row["id"],
            "username": row["username"],
            "full_name": row["full_name"],
            "role": row["role"],
            "created_at": row["created_at"],
        }

    def require_auth(self, roles: tuple[str, ...] | None = None) -> dict | None:
        user = self.get_current_user()
        if not user:
            self.send_error_json("Authentication required. Please sign in.", HTTPStatus.UNAUTHORIZED)
            return None
        if roles and user["role"] not in roles:
            self.send_error_json("You do not have permission for this action (admin only).", HTTPStatus.FORBIDDEN)
            return None
        return user

    def read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            raise ValueError("Invalid JSON payload.")
        if not isinstance(payload, dict):
            raise ValueError("JSON body must be an object.")
        return payload

    def serve_static(self, rel_path: str) -> None:
        if rel_path in ("", "/"):
            rel_path = "index.html"
        rel_path = rel_path.lstrip("/")
        target = (STATIC_DIR / rel_path).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
            target = STATIC_DIR / "index.html"
        if not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "File not found")
            return
        content_type, _ = mimetypes.guess_type(str(target))
        if not content_type:
            content_type = "application/octet-stream"
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ---------- HTTP Methods ----------

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/api/health":
            return self.send_json({"status": "ok"})
        if path == "/api/auth/me":
            user = self.get_current_user()
            if not user:
                return self.send_error_json("Not signed in.", HTTPStatus.UNAUTHORIZED)
            return self.send_json({"user": user})
        if path == "/api/users":
            if not self.require_auth(roles=("admin",)):
                return
            return self.handle_list_users()
        if path == "/api/dashboard":
            if not self.require_auth():
                return
            return self.handle_dashboard()
        if path == "/api/books":
            if not self.require_auth():
                return
            return self.handle_list_books(qs)
        if path == "/api/members":
            if not self.require_auth():
                return
            return self.handle_list_members(qs)
        m = re.fullmatch(r"/api/members/(\d+)/history", path)
        if m:
            if not self.require_auth():
                return
            return self.handle_member_history(int(m.group(1)))
        if path == "/api/reservations":
            if not self.require_auth():
                return
            return self.handle_list_reservations(qs)
        if path == "/api/loans":
            if not self.require_auth():
                return
            return self.handle_list_loans(qs)
        if path.startswith("/api/"):
            return self.send_error_json("Endpoint not found.", HTTPStatus.NOT_FOUND)
        return self.serve_static(path)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            if path == "/api/auth/login":
                return self.handle_login()
            if path == "/api/auth/logout":
                return self.handle_logout()
            if path == "/api/auth/change-password":
                user = self.require_auth()
                if not user:
                    return
                return self.handle_change_password(user)
            if path == "/api/users":
                if not self.require_auth(roles=("admin",)):
                    return
                return self.handle_create_user()
            if path == "/api/books":
                if not self.require_auth():
                    return
                return self.handle_create_book()
            if path == "/api/members":
                if not self.require_auth():
                    return
                return self.handle_create_member()
            if path == "/api/loans":
                if not self.require_auth():
                    return
                return self.handle_create_loan()
            if path == "/api/reservations":
                if not self.require_auth():
                    return
                return self.handle_create_reservation()
            m = re.fullmatch(r"/api/reservations/(\d+)/fulfill", path)
            if m:
                if not self.require_auth():
                    return
                return self.handle_fulfill_reservation(int(m.group(1)))
            m = re.fullmatch(r"/api/reservations/(\d+)/cancel", path)
            if m:
                if not self.require_auth():
                    return
                return self.handle_cancel_reservation(int(m.group(1)))
            m = re.fullmatch(r"/api/loans/(\d+)/return", path)
            if m:
                if not self.require_auth():
                    return
                return self.handle_return_loan(int(m.group(1)))
            return self.send_error_json("Endpoint not found.", HTTPStatus.NOT_FOUND)
        except ValueError as exc:
            return self.send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
        except sqlite3.IntegrityError as exc:
            return self.send_error_json(f"Database constraint error: {exc}", HTTPStatus.CONFLICT)

    def do_PUT(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            m = re.fullmatch(r"/api/books/(\d+)", path)
            if m:
                if not self.require_auth():
                    return
                return self.handle_update_book(int(m.group(1)))
            m = re.fullmatch(r"/api/members/(\d+)", path)
            if m:
                if not self.require_auth():
                    return
                return self.handle_update_member(int(m.group(1)))
            return self.send_error_json("Endpoint not found.", HTTPStatus.NOT_FOUND)
        except ValueError as exc:
            return self.send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
        except sqlite3.IntegrityError as exc:
            return self.send_error_json(f"Database constraint error: {exc}", HTTPStatus.CONFLICT)

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        m = re.fullmatch(r"/api/users/(\d+)", path)
        if m:
            user = self.require_auth(roles=("admin",))
            if not user:
                return
            return self.handle_delete_user(int(m.group(1)), user)
        m = re.fullmatch(r"/api/books/(\d+)", path)
        if m:
            if not self.require_auth(roles=("admin",)):
                return
            return self.handle_delete_book(int(m.group(1)))
        m = re.fullmatch(r"/api/members/(\d+)", path)
        if m:
            if not self.require_auth(roles=("admin",)):
                return
            return self.handle_delete_member(int(m.group(1)))
        return self.send_error_json("Endpoint not found.", HTTPStatus.NOT_FOUND)

    # ---------- Auth & User Handlers ----------

    def handle_login(self) -> None:
        body = self.read_json_body()
        username = str(body.get("username", "")).strip()
        password = str(body.get("password", ""))
        if not username or not password:
            raise ValueError("Username and password are required.")

        with get_db() as conn:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
            if not row or not verify_password(password, row["password_hash"]):
                return self.send_error_json("Invalid username or password.", HTTPStatus.UNAUTHORIZED)

            token = secrets.token_urlsafe(32)
            now = datetime.now()
            expires = now + timedelta(hours=SESSION_TTL_HOURS)
            conn.execute(
                "INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (token, row["id"], now.isoformat(timespec="seconds"), expires.isoformat(timespec="seconds")),
            )

        user = {
            "id": row["id"],
            "username": row["username"],
            "full_name": row["full_name"],
            "role": row["role"],
            "created_at": row["created_at"],
        }
        cookie = f"{SESSION_COOKIE_NAME}={token}; HttpOnly; SameSite=Lax; Path=/; Max-Age={SESSION_TTL_HOURS * 3600}"
        self.send_json({"user": user}, extra_headers=[("Set-Cookie", cookie)])

    def handle_logout(self) -> None:
        token = self.get_session_token()
        if token:
            with get_db() as conn:
                conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
        cookie = f"{SESSION_COOKIE_NAME}=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"
        self.send_json({"logged_out": True}, extra_headers=[("Set-Cookie", cookie)])

    def handle_change_password(self, current_user: dict) -> None:
        body = self.read_json_body()
        current_password = str(body.get("current_password", ""))
        new_password = str(body.get("new_password", ""))
        if not current_password or not new_password:
            raise ValueError("Current password and new password are required.")
        if len(new_password) < 6:
            raise ValueError("New password must be at least 6 characters long.")
        if current_password == new_password:
            raise ValueError("New password must be different from your current password.")

        current_token = self.get_session_token()
        with get_db() as conn:
            row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (current_user["id"],)).fetchone()
            if not row or not verify_password(current_password, row["password_hash"]):
                return self.send_error_json("Current password is incorrect.", HTTPStatus.UNAUTHORIZED)
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (hash_password(new_password), current_user["id"]),
            )
            # Invalidate any other sessions for this user
            if current_token:
                conn.execute(
                    "DELETE FROM sessions WHERE user_id = ? AND token != ?",
                    (current_user["id"], current_token),
                )
        self.send_json({"changed": True})

    def handle_list_users(self) -> None:
        with get_db() as conn:
            rows = conn.execute(
                "SELECT id, username, full_name, role, created_at FROM users ORDER BY role ASC, username ASC"
            ).fetchall()
        self.send_json({"users": [dict(r) for r in rows]})

    def handle_create_user(self) -> None:
        body = self.read_json_body()
        username = str(body.get("username", "")).strip()
        full_name = str(body.get("full_name", "")).strip()
        password = str(body.get("password", ""))
        role = str(body.get("role", "staff")).strip().lower()

        if not username or not full_name or not password:
            raise ValueError("Username, full name, and password are required.")
        if len(password) < 6:
            raise ValueError("Password must be at least 6 characters long.")
        if role not in ("admin", "staff"):
            raise ValueError("Role must be 'admin' or 'staff'.")

        with get_db() as conn:
            cur = conn.execute(
                """
                INSERT INTO users (username, full_name, password_hash, role, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (username, full_name, hash_password(password), role, datetime.now().isoformat(timespec="seconds")),
            )
            created = conn.execute(
                "SELECT id, username, full_name, role, created_at FROM users WHERE id = ?",
                (cur.lastrowid,),
            ).fetchone()
        self.send_json(dict(created), status=HTTPStatus.CREATED)

    def handle_delete_user(self, user_id: int, current_user: dict) -> None:
        if user_id == current_user["id"]:
            return self.send_error_json("You cannot delete your own account.", HTTPStatus.CONFLICT)
        with get_db() as conn:
            target = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if not target:
                return self.send_error_json("Account not found.", HTTPStatus.NOT_FOUND)
            if target["role"] == "admin":
                admin_count = conn.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0]
                if admin_count <= 1:
                    return self.send_error_json("Cannot delete the last admin account.", HTTPStatus.CONFLICT)
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        self.send_json({"deleted": True, "id": user_id})

    # ---------- Handlers ----------

    def handle_dashboard(self) -> None:
        today = date.today().isoformat()
        with get_db() as conn:
            book_stats = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_titles,
                    COALESCE(SUM(total_copies), 0) AS total_copies,
                    COALESCE(SUM(available_copies), 0) AS available_copies
                FROM books
                """
            ).fetchone()
            member_stats = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_members,
                    SUM(CASE WHEN status = 'active' THEN 1 ELSE 0 END) AS active_members
                FROM members
                """
            ).fetchone()
            loan_stats = conn.execute(
                """
                SELECT
                    SUM(CASE WHEN returned_at IS NULL THEN 1 ELSE 0 END) AS active_loans,
                    SUM(CASE WHEN returned_at IS NULL AND due_date < ? THEN 1 ELSE 0 END) AS overdue_loans,
                    COALESCE(SUM(fine), 0) AS collected_fines
                FROM loans
                """,
                (today,),
            ).fetchone()

            genre_rows = conn.execute(
                """
                SELECT genre, COUNT(*) AS titles, SUM(total_copies) AS copies
                FROM books
                GROUP BY genre
                ORDER BY copies DESC, genre ASC
                """
            ).fetchall()

            recent_rows = conn.execute(
                """
                SELECT l.*, b.title AS book_title, b.author AS book_author,
                       m.name AS member_name, m.membership_id
                FROM loans l
                JOIN books b ON b.id = l.book_id
                JOIN members m ON m.id = l.member_id
                ORDER BY l.id DESC
                LIMIT 6
                """
            ).fetchall()

            waiting_reservations = conn.execute(
                "SELECT COUNT(*) FROM reservations WHERE status = 'waiting'"
            ).fetchone()[0]

        self.send_json(
            {
                "total_titles": book_stats["total_titles"] or 0,
                "total_copies": book_stats["total_copies"] or 0,
                "available_copies": book_stats["available_copies"] or 0,
                "total_members": member_stats["total_members"] or 0,
                "active_members": member_stats["active_members"] or 0,
                "active_loans": loan_stats["active_loans"] or 0,
                "overdue_loans": loan_stats["overdue_loans"] or 0,
                "waiting_reservations": waiting_reservations or 0,
                "collected_fines": round(float(loan_stats["collected_fines"] or 0), 2),
                "genres": [dict(r) for r in genre_rows],
                "recent_loans": [row_to_loan(r) for r in recent_rows],
            }
        )

    def handle_list_books(self, qs: dict) -> None:
        q = (qs.get("q", [""])[0] or "").strip()
        genre = (qs.get("genre", [""])[0] or "").strip()
        status = (qs.get("status", [""])[0] or "").strip().lower()

        sql = "SELECT * FROM books WHERE 1=1"
        params: list = []

        if q:
            sql += " AND (title LIKE ? OR author LIKE ? OR isbn LIKE ? OR shelf LIKE ?)"
            like = f"%{q}%"
            params.extend([like, like, like, like])
        if genre and genre.lower() != "all":
            sql += " AND genre = ?"
            params.append(genre)
        if status == "available":
            sql += " AND available_copies > 0"
        elif status == "out":
            sql += " AND available_copies = 0"

        sql += " ORDER BY title ASC"

        with get_db() as conn:
            rows = conn.execute(sql, params).fetchall()
            genres = [r[0] for r in conn.execute("SELECT DISTINCT genre FROM books ORDER BY genre ASC").fetchall()]
        self.send_json({"books": [dict(r) for r in rows], "genres": genres})

    def handle_create_book(self) -> None:
        body = self.read_json_body()
        title = str(body.get("title", "")).strip()
        author = str(body.get("author", "")).strip()
        isbn = str(body.get("isbn", "")).strip()
        genre = str(body.get("genre", "")).strip() or "General"
        shelf = str(body.get("shelf", "")).strip()
        year_raw = body.get("year")
        year = int(year_raw) if year_raw not in (None, "") else None
        total_copies = int(body.get("total_copies", 1))

        if not title or not author or not isbn:
            raise ValueError("Title, author, and ISBN are required.")
        if total_copies < 1:
            raise ValueError("Total copies must be at least 1.")

        with get_db() as conn:
            cur = conn.execute(
                """
                INSERT INTO books (title, author, isbn, genre, year, total_copies, available_copies, shelf, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (title, author, isbn, genre, year, total_copies, total_copies, shelf, date.today().isoformat()),
            )
            book = conn.execute("SELECT * FROM books WHERE id = ?", (cur.lastrowid,)).fetchone()
        self.send_json(dict(book), status=HTTPStatus.CREATED)

    def handle_update_book(self, book_id: int) -> None:
        body = self.read_json_body()
        with get_db() as conn:
            existing = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
            if not existing:
                return self.send_error_json("Book not found.", HTTPStatus.NOT_FOUND)

            borrowed = existing["total_copies"] - existing["available_copies"]
            title = str(body.get("title", existing["title"])).strip()
            author = str(body.get("author", existing["author"])).strip()
            isbn = str(body.get("isbn", existing["isbn"])).strip()
            genre = str(body.get("genre", existing["genre"])).strip() or "General"
            shelf = str(body.get("shelf", existing["shelf"])).strip()
            year_raw = body.get("year", existing["year"])
            year = int(year_raw) if year_raw not in (None, "") else None
            total_copies = int(body.get("total_copies", existing["total_copies"]))

            if not title or not author or not isbn:
                raise ValueError("Title, author, and ISBN are required.")
            if total_copies < borrowed:
                raise ValueError(f"Cannot reduce total copies below {borrowed} (currently issued).")

            available_copies = total_copies - borrowed
            conn.execute(
                """
                UPDATE books
                SET title = ?, author = ?, isbn = ?, genre = ?, year = ?,
                    total_copies = ?, available_copies = ?, shelf = ?
                WHERE id = ?
                """,
                (title, author, isbn, genre, year, total_copies, available_copies, shelf, book_id),
            )
            updated = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
        self.send_json(dict(updated))

    def handle_delete_book(self, book_id: int) -> None:
        with get_db() as conn:
            existing = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
            if not existing:
                return self.send_error_json("Book not found.", HTTPStatus.NOT_FOUND)
            active_loans = conn.execute(
                "SELECT COUNT(*) FROM loans WHERE book_id = ? AND returned_at IS NULL", (book_id,)
            ).fetchone()[0]
            if active_loans > 0:
                return self.send_error_json(
                    "Cannot delete a book with active loans. Return all copies first.",
                    HTTPStatus.CONFLICT,
                )
            conn.execute("DELETE FROM loans WHERE book_id = ?", (book_id,))
            conn.execute("DELETE FROM books WHERE id = ?", (book_id,))
        self.send_json({"deleted": True, "id": book_id})

    def handle_list_members(self, qs: dict) -> None:
        q = (qs.get("q", [""])[0] or "").strip()
        sql = """
            SELECT m.*,
                SUM(CASE WHEN l.id IS NOT NULL AND l.returned_at IS NULL THEN 1 ELSE 0 END) AS active_loans,
                COUNT(l.id) AS total_loans
            FROM members m
            LEFT JOIN loans l ON l.member_id = m.id
            WHERE 1=1
        """
        params: list = []
        if q:
            sql += " AND (m.name LIKE ? OR m.email LIKE ? OR m.membership_id LIKE ? OR m.phone LIKE ?)"
            like = f"%{q}%"
            params.extend([like, like, like, like])
        sql += " GROUP BY m.id ORDER BY m.name ASC"

        with get_db() as conn:
            rows = conn.execute(sql, params).fetchall()
        self.send_json({"members": [dict(r) for r in rows]})

    def handle_create_member(self) -> None:
        body = self.read_json_body()
        name = str(body.get("name", "")).strip()
        email = str(body.get("email", "")).strip()
        phone = str(body.get("phone", "")).strip()
        status = str(body.get("status", "active")).strip().lower()
        if status not in ("active", "inactive"):
            status = "active"
        if not name or not email:
            raise ValueError("Member name and email are required.")

        with get_db() as conn:
            next_num = conn.execute("SELECT COALESCE(MAX(id), 0) + 1001 FROM members").fetchone()[0]
            membership_id = str(body.get("membership_id", "")).strip() or f"LIB-{next_num}"
            cur = conn.execute(
                """
                INSERT INTO members (name, email, phone, membership_id, joined_at, status)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (name, email, phone, membership_id, date.today().isoformat(), status),
            )
            member = conn.execute("SELECT * FROM members WHERE id = ?", (cur.lastrowid,)).fetchone()
        self.send_json(dict(member), status=HTTPStatus.CREATED)

    def handle_update_member(self, member_id: int) -> None:
        body = self.read_json_body()
        with get_db() as conn:
            existing = conn.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
            if not existing:
                return self.send_error_json("Member not found.", HTTPStatus.NOT_FOUND)

            name = str(body.get("name", existing["name"])).strip()
            email = str(body.get("email", existing["email"])).strip()
            phone = str(body.get("phone", existing["phone"])).strip()
            status = str(body.get("status", existing["status"])).strip().lower()
            if not name or not email:
                raise ValueError("Member name and email are required.")
            if status not in ("active", "inactive"):
                raise ValueError("Status must be 'active' or 'inactive'.")

            conn.execute(
                "UPDATE members SET name = ?, email = ?, phone = ?, status = ? WHERE id = ?",
                (name, email, phone, status, member_id),
            )
            updated = conn.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
        self.send_json(dict(updated))

    def handle_delete_member(self, member_id: int) -> None:
        with get_db() as conn:
            existing = conn.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
            if not existing:
                return self.send_error_json("Member not found.", HTTPStatus.NOT_FOUND)
            active_loans = conn.execute(
                "SELECT COUNT(*) FROM loans WHERE member_id = ? AND returned_at IS NULL", (member_id,)
            ).fetchone()[0]
            if active_loans > 0:
                return self.send_error_json(
                    "Cannot delete a member who currently has borrowed books.",
                    HTTPStatus.CONFLICT,
                )
            conn.execute("DELETE FROM loans WHERE member_id = ?", (member_id,))
            conn.execute("DELETE FROM members WHERE id = ?", (member_id,))
        self.send_json({"deleted": True, "id": member_id})

    def handle_list_loans(self, qs: dict) -> None:
        status = (qs.get("status", ["all"])[0] or "all").strip().lower()
        q = (qs.get("q", [""])[0] or "").strip()
        today = date.today().isoformat()

        sql = """
            SELECT l.*, b.title AS book_title, b.author AS book_author, b.isbn AS book_isbn,
                   m.name AS member_name, m.membership_id
            FROM loans l
            JOIN books b ON b.id = l.book_id
            JOIN members m ON m.id = l.member_id
            WHERE 1=1
        """
        params: list = []

        if status == "active":
            sql += " AND l.returned_at IS NULL"
        elif status == "overdue":
            sql += " AND l.returned_at IS NULL AND l.due_date < ?"
            params.append(today)
        elif status == "returned":
            sql += " AND l.returned_at IS NOT NULL"

        if q:
            sql += " AND (b.title LIKE ? OR b.author LIKE ? OR m.name LIKE ? OR m.membership_id LIKE ?)"
            like = f"%{q}%"
            params.extend([like, like, like, like])

        sql += " ORDER BY CASE WHEN l.returned_at IS NULL THEN 0 ELSE 1 END, l.due_date ASC, l.id DESC"

        with get_db() as conn:
            rows = conn.execute(sql, params).fetchall()
        self.send_json({"loans": [row_to_loan(r) for r in rows]})

    def handle_create_loan(self) -> None:
        body = self.read_json_body()
        book_id = int(body.get("book_id", 0))
        member_id = int(body.get("member_id", 0))
        days = int(body.get("days", DEFAULT_LOAN_DAYS))
        notes = str(body.get("notes", "")).strip()

        if not book_id or not member_id:
            raise ValueError("Please select both a book and a member.")
        if days < 1 or days > 90:
            raise ValueError("Loan duration must be between 1 and 90 days.")

        with get_db() as conn:
            book = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
            if not book:
                return self.send_error_json("Book not found.", HTTPStatus.NOT_FOUND)
            if book["available_copies"] <= 0:
                return self.send_error_json("No available copies for this book.", HTTPStatus.CONFLICT)

            member = conn.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
            if not member:
                return self.send_error_json("Member not found.", HTTPStatus.NOT_FOUND)
            if member["status"] != "active":
                return self.send_error_json("Member account is inactive.", HTTPStatus.CONFLICT)

            today = date.today()
            due_date = body.get("due_date")
            if due_date:
                # Validate ISO format
                date.fromisoformat(str(due_date))
                due_str = str(due_date)
            else:
                due_str = (today + timedelta(days=days)).isoformat()

            cur = conn.execute(
                """
                INSERT INTO loans (book_id, member_id, issued_at, due_date, returned_at, fine, notes)
                VALUES (?, ?, ?, ?, NULL, 0, ?)
                """,
                (book_id, member_id, today.isoformat(), due_str, notes),
            )
            conn.execute(
                "UPDATE books SET available_copies = available_copies - 1 WHERE id = ?",
                (book_id,),
            )
            loan = conn.execute(
                """
                SELECT l.*, b.title AS book_title, b.author AS book_author, b.isbn AS book_isbn,
                       m.name AS member_name, m.membership_id
                FROM loans l
                JOIN books b ON b.id = l.book_id
                JOIN members m ON m.id = l.member_id
                WHERE l.id = ?
                """,
                (cur.lastrowid,),
            ).fetchone()
        self.send_json(row_to_loan(loan), status=HTTPStatus.CREATED)

    def handle_return_loan(self, loan_id: int) -> None:
        with get_db() as conn:
            loan = conn.execute("SELECT * FROM loans WHERE id = ?", (loan_id,)).fetchone()
            if not loan:
                return self.send_error_json("Loan record not found.", HTTPStatus.NOT_FOUND)
            if loan["returned_at"]:
                return self.send_error_json("This book has already been returned.", HTTPStatus.CONFLICT)

            today = date.today()
            overdue_days, fine = calculate_fine(loan["due_date"], today)
            conn.execute(
                "UPDATE loans SET returned_at = ?, fine = ? WHERE id = ?",
                (today.isoformat(), fine, loan_id),
            )
            conn.execute(
                "UPDATE books SET available_copies = available_copies + 1 WHERE id = ?",
                (loan["book_id"],),
            )
            updated = conn.execute(
                """
                SELECT l.*, b.title AS book_title, b.author AS book_author, b.isbn AS book_isbn,
                       m.name AS member_name, m.membership_id
                FROM loans l
                JOIN books b ON b.id = l.book_id
                JOIN members m ON m.id = l.member_id
                WHERE l.id = ?
                """,
                (loan_id,),
            ).fetchone()
        result = row_to_loan(updated)
        result["overdue_days_at_return"] = overdue_days
        self.send_json(result)

    # ---------- Member History & Reservations ----------

    def handle_member_history(self, member_id: int) -> None:
        with get_db() as conn:
            member = conn.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
            if not member:
                return self.send_error_json("Member not found.", HTTPStatus.NOT_FOUND)

            loan_rows = conn.execute(
                """
                SELECT l.*, b.title AS book_title, b.author AS book_author, b.isbn AS book_isbn
                FROM loans l
                JOIN books b ON b.id = l.book_id
                WHERE l.member_id = ?
                ORDER BY CASE WHEN l.returned_at IS NULL THEN 0 ELSE 1 END, l.issued_at DESC, l.id DESC
                """,
                (member_id,),
            ).fetchall()

            reservation_rows = conn.execute(
                """
                SELECT r.*, b.title AS book_title, b.author AS book_author, b.available_copies
                FROM reservations r
                JOIN books b ON b.id = r.book_id
                WHERE r.member_id = ?
                ORDER BY CASE WHEN r.status = 'waiting' THEN 0 ELSE 1 END, r.id DESC
                """,
                (member_id,),
            ).fetchall()

        loans = [row_to_loan(r) for r in loan_rows]
        summary = {
            "total_borrowed": len(loans),
            "active_loans": sum(1 for l in loans if l["status"] in ("active", "overdue")),
            "overdue_loans": sum(1 for l in loans if l["status"] == "overdue"),
            "total_fines": round(sum(float(l["current_fine"] or 0) for l in loans), 2),
        }
        self.send_json(
            {
                "member": dict(member),
                "summary": summary,
                "loans": loans,
                "reservations": [dict(r) for r in reservation_rows],
            }
        )

    def handle_list_reservations(self, qs: dict) -> None:
        status = (qs.get("status", ["all"])[0] or "all").strip().lower()
        q = (qs.get("q", [""])[0] or "").strip()

        sql = """
            SELECT r.*, b.title AS book_title, b.author AS book_author,
                   b.available_copies, b.total_copies,
                   m.name AS member_name, m.membership_id
            FROM reservations r
            JOIN books b ON b.id = r.book_id
            JOIN members m ON m.id = r.member_id
            WHERE 1=1
        """
        params: list = []

        if status in ("waiting", "fulfilled", "cancelled"):
            sql += " AND r.status = ?"
            params.append(status)
        if q:
            sql += " AND (b.title LIKE ? OR b.author LIKE ? OR m.name LIKE ? OR m.membership_id LIKE ?)"
            like = f"%{q}%"
            params.extend([like, like, like, like])

        sql += " ORDER BY CASE WHEN r.status = 'waiting' THEN 0 ELSE 1 END, r.reserved_at ASC, r.id ASC"
        with get_db() as conn:
            rows = conn.execute(sql, params).fetchall()
        self.send_json({"reservations": [dict(r) for r in rows]})

    def handle_create_reservation(self) -> None:
        body = self.read_json_body()
        book_id = int(body.get("book_id", 0))
        member_id = int(body.get("member_id", 0))
        notes = str(body.get("notes", "")).strip()

        if not book_id or not member_id:
            raise ValueError("Please select both a book and a member.")

        with get_db() as conn:
            book = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
            if not book:
                return self.send_error_json("Book not found.", HTTPStatus.NOT_FOUND)
            member = conn.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
            if not member:
                return self.send_error_json("Member not found.", HTTPStatus.NOT_FOUND)
            if member["status"] != "active":
                return self.send_error_json("Member account is inactive.", HTTPStatus.CONFLICT)

            dup = conn.execute(
                "SELECT id FROM reservations WHERE book_id = ? AND member_id = ? AND status = 'waiting'",
                (book_id, member_id),
            ).fetchone()
            if dup:
                return self.send_error_json("This member already has a waiting reservation for this book.", HTTPStatus.CONFLICT)

            cur = conn.execute(
                """
                INSERT INTO reservations (book_id, member_id, reserved_at, status, notes)
                VALUES (?, ?, ?, 'waiting', ?)
                """,
                (book_id, member_id, date.today().isoformat(), notes),
            )
            created = conn.execute(
                """
                SELECT r.*, b.title AS book_title, b.author AS book_author,
                       b.available_copies, b.total_copies,
                       m.name AS member_name, m.membership_id
                FROM reservations r
                JOIN books b ON b.id = r.book_id
                JOIN members m ON m.id = r.member_id
                WHERE r.id = ?
                """,
                (cur.lastrowid,),
            ).fetchone()
        self.send_json(dict(created), status=HTTPStatus.CREATED)

    def handle_fulfill_reservation(self, reservation_id: int) -> None:
        with get_db() as conn:
            res = conn.execute("SELECT * FROM reservations WHERE id = ?", (reservation_id,)).fetchone()
            if not res:
                return self.send_error_json("Reservation not found.", HTTPStatus.NOT_FOUND)
            if res["status"] != "waiting":
                return self.send_error_json("Only waiting reservations can be fulfilled.", HTTPStatus.CONFLICT)

            book = conn.execute("SELECT * FROM books WHERE id = ?", (res["book_id"],)).fetchone()
            if not book or book["available_copies"] <= 0:
                return self.send_error_json("No copies available yet to fulfill this reservation.", HTTPStatus.CONFLICT)

            today = date.today()
            due_str = (today + timedelta(days=DEFAULT_LOAN_DAYS)).isoformat()
            conn.execute(
                """
                INSERT INTO loans (book_id, member_id, issued_at, due_date, returned_at, fine, notes)
                VALUES (?, ?, ?, ?, NULL, 0, ?)
                """,
                (res["book_id"], res["member_id"], today.isoformat(), due_str, "Fulfilled from waitlist"),
            )
            conn.execute(
                "UPDATE books SET available_copies = available_copies - 1 WHERE id = ?",
                (res["book_id"],),
            )
            conn.execute(
                "UPDATE reservations SET status = 'fulfilled' WHERE id = ?",
                (reservation_id,),
            )
        self.send_json({"fulfilled": True, "id": reservation_id, "due_date": due_str})

    def handle_cancel_reservation(self, reservation_id: int) -> None:
        with get_db() as conn:
            res = conn.execute("SELECT * FROM reservations WHERE id = ?", (reservation_id,)).fetchone()
            if not res:
                return self.send_error_json("Reservation not found.", HTTPStatus.NOT_FOUND)
            if res["status"] != "waiting":
                return self.send_error_json("Only waiting reservations can be cancelled.", HTTPStatus.CONFLICT)
            conn.execute("UPDATE reservations SET status = 'cancelled' WHERE id = ?", (reservation_id,))
        self.send_json({"cancelled": True, "id": reservation_id})


def main() -> None:
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.environ.get("PORT", "8000"))
    init_db()
    server = ThreadingHTTPServer((host, port), LibraryHandler)
    print(f"Library Management System running at http://{host}:{port}")
    print(f"Database file: {DB_PATH}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
        server.server_close()


if __name__ == "__main__":
    main()
