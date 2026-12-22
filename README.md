# BiblioDesk — Library Management System

A full-stack Library Management System built with **Python** (standard library + SQLite) on the backend and **HTML, CSS, and JavaScript** on the frontend. No third-party packages required.

## Features

- **Login & Role-Based Access**: Session-based authentication (salted PBKDF2-HMAC-SHA256 passwords + HTTP-only cookies) with `admin` and `staff` roles.
- **Staff Accounts (Admin Only)**: Create and delete librarian/staff login accounts directly from the UI.
- **Dashboard**: Real-time summary stats (total copies, active members, books issued, overdue count, collected fines), recent circulation table, and genre breakdown chart.
- **Books Catalog**: Full CRUD (add, edit, delete), live search (title, author, ISBN, shelf), genre & availability filters, and CSV export.
- **Members Management**: Register, edit, search, and remove members (automatically prevents deleting members with active loans).
- **Issue & Return Workflow**: Issue available books with custom due dates (default 14 days), return books with automatic copy restoration, and late fine calculation (`₹10 / day`).
- **Reservations & Waitlist**: Reserve books for members, track waiting/fulfilled/cancelled holds, and fulfill a hold straight into an active loan with one click.
- **Member Borrowing History**: Click **History** on any member to view their loan summary, past/active loans, fines, and reservations in a modal.
- **Overdue Tracker**: Dedicated view highlighting late returns, days overdue, and accrued fines with a badge counter in the sidebar.
- **Change Password**: Signed-in users can update their password from the sidebar footer (automatically signs out other active sessions).
- **Printable Receipts & Reports**: Click **Receipt** on any loan for a print-friendly receipt, or **Print Report** on Loans / Overdue tabs.
- **Dark Mode**: Sun/moon toggle in the top bar (respects system preference and saves your choice in `localStorage`).
- **Keyboard Shortcuts**: Press `?` anytime to view the shortcuts guide (`/` or `Ctrl+K` to search, `1`–`7` to switch tabs, `B` add book, `M` add member, `I` issue book, `D` toggle dark mode, `Esc` close modals).
- **Responsive UI**: Works cleanly on desktop and mobile screens with modals, toast notifications, and `Esc` to close dialogs.

## Project Structure

```text
library-management-system/
├── app.py              # Python HTTP server, REST API & SQLite database
├── library.db          # Auto-created SQLite database (seeded on first run)
├── README.md           # Project documentation
└── static/
    ├── index.html      # Single-page UI layout and modals
    ├── style.css       # Responsive styling and theme
    └── app.js          # Frontend logic, API calls, filtering & CSV export
```

## How to Run

1. Open a terminal in this folder:
   ```bash
   cd library-management-system
   ```
2. Start the server (Python 3.10+):
   ```bash
   python app.py
   ```
   *(Optional: pass a custom port, e.g., `python app.py 8080`)*
3. Open your browser and visit:
   ```text
   http://localhost:8000
   ```

The SQLite database (`library.db`) is automatically created and populated with sample books, members, loans, and default accounts on the first run.

## Deployment (Docker & Environment Variables)

Run with Docker Compose (persists SQLite data in a named volume):

```bash
cd library-management-system
docker compose up --build -d
```

Or build and run directly with Docker:

```bash
docker build -t bibliodesk .
docker run -p 8000:8000 -v bibliodesk_data:/data bibliodesk
```

Configurable environment variables (see `.env.example`):

| Variable | Default | Description |
|----------|---------|-------------|
| `HOST` | `127.0.0.1` | Bind address (`0.0.0.0` in Docker) |
| `PORT` | `8000` | Server port |
| `DB_PATH` | `library.db` | SQLite database file path |
| `DAILY_FINE_RATE` | `10.0` | Overdue fine per day (₹) |
| `DEFAULT_LOAN_DAYS` | `14` | Default loan period in days |
| `SESSION_TTL_HOURS` | `24` | Login session lifetime in hours |

Health check endpoint: `GET /api/health` → `{"status": "ok"}`.

## Default Login Accounts

| Role | Username | Password | Permissions |
|------|----------|----------|-------------|
| **Admin** | `admin` | `admin123` | Full access (including deleting books/members and managing staff accounts) |
| **Staff** | `staff` | `staff123` | View dashboard, add/edit books & members, issue & return books |

## REST API Endpoints

| Method | Endpoint | Access | Description |
|--------|----------|--------|-------------|
| `GET` | `/api/health` | Public | Container/server health check |
| `POST` | `/api/auth/login` | Public | Sign in and start a session |
| `POST` | `/api/auth/logout` | Any | Sign out and clear session |
| `POST` | `/api/auth/change-password` | Signed in | Update current user's password |
| `GET` | `/api/auth/me` | Signed in | Get current user profile |
| `GET` | `/api/users` | Admin | List librarian/staff accounts |
| `POST` | `/api/users` | Admin | Create a staff or admin account |
| `DELETE` | `/api/users/:id` | Admin | Delete an account (not self or last admin) |
| `GET` | `/api/dashboard` | Signed in | Summary statistics, genre counts, recent loans |
| `GET` | `/api/books` | Signed in | List/filter books (`?q=`, `&genre=`, `&status=`) |
| `POST` | `/api/books` | Signed in | Add a new book |
| `PUT` | `/api/books/:id` | Signed in | Update a book |
| `DELETE` | `/api/books/:id` | Admin | Delete a book (if no active loans) |
| `GET` | `/api/members` | Signed in | List/search members (`?q=`) |
| `POST` | `/api/members` | Signed in | Register a new member |
| `PUT` | `/api/members/:id` | Signed in | Update a member |
| `DELETE` | `/api/members/:id` | Admin | Delete a member (if no active loans) |
| `GET` | `/api/members/:id/history` | Signed in | View a member's loans, fines, and reservations |
| `GET` | `/api/reservations` | Signed in | List/filter reservations (`?status=all\|waiting\|fulfilled\|cancelled`, `&q=`) |
| `POST` | `/api/reservations` | Signed in | Add a book reservation to the waitlist |
| `POST` | `/api/reservations/:id/fulfill` | Signed in | Convert a waiting reservation into an active loan |
| `POST` | `/api/reservations/:id/cancel` | Signed in | Cancel a waiting reservation |
| `GET` | `/api/loans` | Signed in | List/filter loans (`?status=all\|active\|overdue\|returned`, `&q=`) |
| `POST` | `/api/loans` | Signed in | Issue a book to a member |
| `POST` | `/api/loans/:id/return` | Signed in | Return a borrowed book and calculate late fine |
