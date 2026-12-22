(() => {
  "use strict";

  const TAB_META = {
    dashboard: { title: "Dashboard", subtitle: "Overview of your library catalog, members, and loans" },
    books: { title: "Books Catalog", subtitle: "Add, edit, search, and manage book inventory" },
    members: { title: "Members", subtitle: "Manage library patrons and track their borrowing history" },
    loans: { title: "Issue & Return", subtitle: "Issue books to members and process returns with fine tracking" },
    overdue: { title: "Overdue Books", subtitle: "Follow up on late returns and accrued fines" },
    reservations: { title: "Reservations & Waitlist", subtitle: "Track book holds and convert them into loans when copies arrive" },
    users: { title: "Staff Accounts", subtitle: "Manage librarian and admin login credentials" },
  };

  let state = {
    activeTab: "dashboard",
    user: null,
    books: [],
    members: [],
    loans: [],
    reservations: [],
    users: [],
  };

  const isAdmin = () => state.user?.role === "admin";

  // ---------- Helpers ----------

  const $ = (id) => document.getElementById(id);

  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function formatDate(iso) {
    if (!iso) return "—";
    const d = new Date(iso + "T00:00:00");
    return d.toLocaleDateString(undefined, { day: "2-digit", month: "short", year: "numeric" });
  }

  function formatCurrency(amount) {
    return `₹${Number(amount || 0).toFixed(0)}`;
  }

  function statusBadge(status) {
    const map = {
      active: ["badge-info", "Active"],
      overdue: ["badge-danger", "Overdue"],
      returned: ["badge-success", "Returned"],
      inactive: ["badge-warn", "Inactive"],
    };
    const [cls, label] = map[status] || ["badge-info", status];
    return `<span class="badge ${cls}">${escapeHtml(label)}</span>`;
  }

  async function api(url, options = {}) {
    const res = await fetch(url, {
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const data = await res.json().catch(() => ({}));
    if (res.status === 401 && !url.startsWith("/api/auth/")) {
      showLogin();
      throw new Error("Session expired. Please sign in again.");
    }
    if (!res.ok) {
      throw new Error(data.error || `Request failed (${res.status})`);
    }
    return data;
  }

  function showLogin(errorMsg = "") {
    state.user = null;
    $("appShell").classList.add("hidden");
    $("loginScreen").classList.remove("hidden");
    const errEl = $("loginError");
    if (errorMsg) {
      errEl.textContent = errorMsg;
      errEl.classList.remove("hidden");
    } else {
      errEl.classList.add("hidden");
    }
  }

  function enterApp(user) {
    state.user = user;
    $("loginScreen").classList.add("hidden");
    $("appShell").classList.remove("hidden");
    $("currentUserName").textContent = user.full_name;
    $("currentUserRole").textContent = user.role;
    $("usersNavItem").classList.toggle("hidden", !isAdmin());
    if (!isAdmin() && state.activeTab === "users") {
      state.activeTab = "dashboard";
    }
    switchTab(state.activeTab);
  }

  function toast(message, type = "info") {
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    $("toastContainer").appendChild(el);
    setTimeout(() => el.remove(), 3200);
  }

  function debounce(fn, delay = 220) {
    let t;
    return (...args) => {
      clearTimeout(t);
      t = setTimeout(() => fn(...args), delay);
    };
  }

  function downloadCsv(filename, headers, rows) {
    const escapeCsv = (val) => `"${String(val ?? "").replaceAll('"', '""')}"`;
    const content = [headers.map(escapeCsv).join(","), ...rows.map((r) => r.map(escapeCsv).join(","))].join("\n");
    const blob = new Blob([content], { type: "text/csv;charset=utf-8;" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = filename;
    link.click();
    URL.revokeObjectURL(link.href);
  }

  // ---------- Modal Control ----------

  function openModal(id) {
    $(id).classList.remove("hidden");
  }

  function closeModal(id) {
    $(id).classList.add("hidden");
  }

  document.querySelectorAll("[data-close]").forEach((btn) => {
    btn.addEventListener("click", () => closeModal(btn.dataset.close));
  });

  document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
    backdrop.addEventListener("click", (e) => {
      if (e.target === backdrop) backdrop.classList.add("hidden");
    });
  });

  // ---------- Theme (Dark Mode) ----------

  const THEME_KEY = "bibliodesk_theme";

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    const isDark = theme === "dark";
    const moon = document.querySelector("#themeToggleBtn .icon-moon");
    const sun = document.querySelector("#themeToggleBtn .icon-sun");
    if (moon && sun) {
      moon.classList.toggle("hidden", isDark);
      sun.classList.toggle("hidden", !isDark);
    }
    try {
      localStorage.setItem(THEME_KEY, theme);
    } catch {
      // Ignore storage errors
    }
  }

  function toggleTheme() {
    const current = document.documentElement.getAttribute("data-theme") || "light";
    applyTheme(current === "dark" ? "light" : "dark");
  }

  (function initTheme() {
    let saved = null;
    try {
      saved = localStorage.getItem(THEME_KEY);
    } catch {
      // Ignore storage errors
    }
    const prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
    applyTheme(saved || (prefersDark ? "dark" : "light"));
  })();

  $("themeToggleBtn").addEventListener("click", toggleTheme);
  $("shortcutsBtn").addEventListener("click", () => openModal("shortcutsModal"));

  // ---------- Keyboard Shortcuts ----------

  function focusActiveSearch() {
    const map = {
      books: "bookSearch",
      members: "memberSearch",
      loans: "loanSearch",
      reservations: "reservationSearch",
    };
    const targetId = map[state.activeTab];
    if (targetId && $(targetId)) {
      $(targetId).focus();
      $(targetId).select();
    } else {
      switchTab("books");
      setTimeout(() => $("bookSearch").focus(), 40);
    }
  }

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      document.querySelectorAll(".modal-backdrop").forEach((m) => m.classList.add("hidden"));
      return;
    }

    // Ctrl+K / Cmd+K works even when focused inside inputs
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      if (!state.user) return;
      e.preventDefault();
      focusActiveSearch();
      return;
    }

    // Ignore shortcuts while typing in form controls or when not signed in
    const tag = (e.target.tagName || "").toLowerCase();
    const isTyping = tag === "input" || tag === "textarea" || tag === "select" || e.target.isContentEditable;
    if (isTyping || e.ctrlKey || e.metaKey || e.altKey || !state.user) return;

    if (e.key === "/") {
      e.preventDefault();
      focusActiveSearch();
    } else if (e.key === "?") {
      e.preventDefault();
      openModal("shortcutsModal");
    } else if (e.key.toLowerCase() === "d") {
      toggleTheme();
    } else if (e.key.toLowerCase() === "b") {
      openBookModal();
    } else if (e.key.toLowerCase() === "m") {
      openMemberModal();
    } else if (e.key.toLowerCase() === "i") {
      openIssueModal();
    } else if (e.key === "1") {
      switchTab("dashboard");
    } else if (e.key === "2") {
      switchTab("books");
    } else if (e.key === "3") {
      switchTab("members");
    } else if (e.key === "4") {
      switchTab("loans");
    } else if (e.key === "5") {
      switchTab("overdue");
    } else if (e.key === "6") {
      switchTab("reservations");
    } else if (e.key === "7" && isAdmin()) {
      switchTab("users");
    }
  });

  // ---------- Navigation ----------

  function switchTab(tab) {
    state.activeTab = tab;
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tab === tab);
    });
    document.querySelectorAll(".tab-panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === `tab-${tab}`);
    });
    $("pageTitle").textContent = TAB_META[tab].title;
    $("pageSubtitle").textContent = TAB_META[tab].subtitle;
    $("sidebar").classList.remove("open");

    if (tab === "dashboard") loadDashboard();
    if (tab === "books") loadBooks();
    if (tab === "members") loadMembers();
    if (tab === "loans") loadLoans();
    if (tab === "overdue") loadOverdue();
    if (tab === "reservations") loadReservations();
    if (tab === "users" && isAdmin()) loadUsers();
  }

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  document.querySelectorAll("[data-goto]").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.goto));
  });

  $("menuToggle").addEventListener("click", () => {
    $("sidebar").classList.toggle("open");
  });

  // ---------- Dashboard ----------

  async function loadDashboard() {
    try {
      const data = await api("/api/dashboard");
      const badge = $("overdueBadge");
      badge.textContent = data.overdue_loans;
      badge.classList.toggle("hidden", data.overdue_loans === 0);

      const resBadge = $("reservationsBadge");
      resBadge.textContent = data.waiting_reservations || 0;
      resBadge.classList.toggle("hidden", !data.waiting_reservations);

      $("statsGrid").innerHTML = `
        <div class="stat-card">
          <div class="stat-label">Total Books</div>
          <div class="stat-value">${data.total_copies}</div>
          <div class="stat-meta">${data.total_titles} unique titles · ${data.available_copies} available</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Active Members</div>
          <div class="stat-value">${data.active_members}</div>
          <div class="stat-meta">${data.total_members} registered total</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Books Issued</div>
          <div class="stat-value">${data.active_loans}</div>
          <div class="stat-meta">Currently checked out</div>
        </div>
        <div class="stat-card ${data.overdue_loans > 0 ? "accent-danger" : ""}">
          <div class="stat-label">Overdue Loans</div>
          <div class="stat-value">${data.overdue_loans}</div>
          <div class="stat-meta">${formatCurrency(data.collected_fines)} fines collected</div>
        </div>
      `;

      const recentBody = $("recentLoansBody");
      if (!data.recent_loans.length) {
        recentBody.innerHTML = `<tr><td colspan="4" class="empty-state">No circulation activity yet.</td></tr>`;
      } else {
        recentBody.innerHTML = data.recent_loans
          .map(
            (loan) => `
            <tr>
              <td>
                <div class="cell-title">${escapeHtml(loan.book_title)}</div>
                <div class="cell-sub">${escapeHtml(loan.book_author)}</div>
              </td>
              <td>
                <div class="cell-title">${escapeHtml(loan.member_name)}</div>
                <div class="cell-sub">${escapeHtml(loan.membership_id)}</div>
              </td>
              <td>${formatDate(loan.due_date)}</td>
              <td>${statusBadge(loan.status)}</td>
            </tr>
          `
          )
          .join("");
      }

      const maxCopies = Math.max(1, ...data.genres.map((g) => g.copies));
      const chart = $("genreChart");
      if (!data.genres.length) {
        chart.innerHTML = `<div class="empty-state">Add books to see genre breakdown.</div>`;
      } else {
        chart.innerHTML = data.genres
          .map(
            (g) => `
            <div>
              <div class="genre-row-head">
                <strong>${escapeHtml(g.genre)}</strong>
                <span>${g.copies} copies (${g.titles} titles)</span>
              </div>
              <div class="bar-track">
                <div class="bar-fill" style="width:${Math.round((g.copies / maxCopies) * 100)}%"></div>
              </div>
            </div>
          `
          )
          .join("");
      }
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // ---------- Books ----------

  async function loadBooks() {
    const q = $("bookSearch").value.trim();
    const genre = $("genreFilter").value;
    const status = $("availabilityFilter").value;
    const params = new URLSearchParams();
    if (q) params.set("q", q);
    if (genre && genre !== "all") params.set("genre", genre);
    if (status) params.set("status", status);

    try {
      const data = await api(`/api/books?${params.toString()}`);
      state.books = data.books;

      const currentGenre = $("genreFilter").value;
      $("genreFilter").innerHTML =
        `<option value="all">All Genres</option>` +
        data.genres.map((g) => `<option value="${escapeHtml(g)}">${escapeHtml(g)}</option>`).join("");
      if (data.genres.includes(currentGenre)) {
        $("genreFilter").value = currentGenre;
      }

      const tbody = $("booksTableBody");
      if (!data.books.length) {
        tbody.innerHTML = `<tr><td colspan="7" class="empty-state">No books match your filters.</td></tr>`;
        return;
      }

      tbody.innerHTML = data.books
        .map((book) => {
          const isAvail = book.available_copies > 0;
          return `
            <tr>
              <td>
                <div class="cell-title">${escapeHtml(book.title)}</div>
                <div class="cell-sub">${escapeHtml(book.author)}${book.year ? ` · ${book.year}` : ""}</div>
              </td>
              <td><code>${escapeHtml(book.isbn)}</code></td>
              <td>${escapeHtml(book.genre)}</td>
              <td>${escapeHtml(book.shelf || "—")}</td>
              <td><strong>${book.available_copies}</strong> / ${book.total_copies}</td>
              <td>${isAvail ? `<span class="badge badge-success">Available</span>` : `<span class="badge badge-danger">Out of stock</span>`}</td>
              <td class="text-right">
                <div class="actions-cell">
                  <button class="btn btn-secondary btn-sm" onclick="window._editBook(${book.id})">Edit</button>
                  ${isAdmin() ? `<button class="btn btn-danger-ghost btn-sm" onclick="window._deleteBook(${book.id})">Delete</button>` : ""}
                </div>
              </td>
            </tr>
          `;
        })
        .join("");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function openBookModal(book = null) {
    $("bookForm").reset();
    $("bookId").value = book ? book.id : "";
    $("bookModalTitle").textContent = book ? "Edit Book" : "Add New Book";
    $("saveBookBtn").textContent = book ? "Update Book" : "Save Book";
    if (book) {
      $("bookTitle").value = book.title;
      $("bookAuthor").value = book.author;
      $("bookIsbn").value = book.isbn;
      $("bookGenre").value = book.genre;
      $("bookYear").value = book.year || "";
      $("bookCopies").value = book.total_copies;
      $("bookShelf").value = book.shelf || "";
    }
    openModal("bookModal");
  }

  window._editBook = (id) => {
    const book = state.books.find((b) => b.id === id);
    if (book) openBookModal(book);
  };

  window._deleteBook = async (id) => {
    const book = state.books.find((b) => b.id === id);
    if (!confirm(`Delete "${book?.title || "this book"}"?`)) return;
    try {
      await api(`/api/books/${id}`, { method: "DELETE" });
      toast("Book deleted.", "success");
      loadBooks();
      loadDashboard();
    } catch (err) {
      toast(err.message, "error");
    }
  };

  $("bookForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = $("bookId").value;
    const payload = {
      title: $("bookTitle").value.trim(),
      author: $("bookAuthor").value.trim(),
      isbn: $("bookIsbn").value.trim(),
      genre: $("bookGenre").value.trim(),
      year: $("bookYear").value ? Number($("bookYear").value) : null,
      total_copies: Number($("bookCopies").value),
      shelf: $("bookShelf").value.trim(),
    };
    try {
      await api(id ? `/api/books/${id}` : "/api/books", {
        method: id ? "PUT" : "POST",
        body: JSON.stringify(payload),
      });
      closeModal("bookModal");
      toast(id ? "Book updated." : "Book added to catalog.", "success");
      loadBooks();
      loadDashboard();
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("addBookBtn").addEventListener("click", () => openBookModal());
  $("quickAddBookBtn").addEventListener("click", () => openBookModal());
  $("bookSearch").addEventListener("input", debounce(loadBooks));
  $("genreFilter").addEventListener("change", loadBooks);
  $("availabilityFilter").addEventListener("change", loadBooks);
  $("exportBooksBtn").addEventListener("click", () => {
    if (!state.books.length) return toast("No books to export.", "error");
    downloadCsv(
      "library-books.csv",
      ["Title", "Author", "ISBN", "Genre", "Year", "Shelf", "Available", "Total"],
      state.books.map((b) => [b.title, b.author, b.isbn, b.genre, b.year || "", b.shelf, b.available_copies, b.total_copies])
    );
  });

  // ---------- Members ----------

  async function loadMembers() {
    const q = $("memberSearch").value.trim();
    const params = new URLSearchParams();
    if (q) params.set("q", q);
    try {
      const data = await api(`/api/members?${params.toString()}`);
      state.members = data.members;
      const tbody = $("membersTableBody");
      if (!data.members.length) {
        tbody.innerHTML = `<tr><td colspan="7" class="empty-state">No members found.</td></tr>`;
        return;
      }
      tbody.innerHTML = data.members
        .map(
          (m) => `
          <tr>
            <td><div class="cell-title">${escapeHtml(m.name)}</div></td>
            <td><code>${escapeHtml(m.membership_id)}</code></td>
            <td>
              <div>${escapeHtml(m.email)}</div>
              <div class="cell-sub">${escapeHtml(m.phone || "No phone")}</div>
            </td>
            <td>${formatDate(m.joined_at)}</td>
            <td><strong>${m.active_loans}</strong> active <span class="cell-sub">(${m.total_loans} total)</span></td>
            <td>${statusBadge(m.status)}</td>
            <td class="text-right">
              <div class="actions-cell">
                <button class="btn btn-secondary btn-sm" onclick="window._viewHistory(${m.id})">History</button>
                <button class="btn btn-secondary btn-sm" onclick="window._editMember(${m.id})">Edit</button>
                ${isAdmin() ? `<button class="btn btn-danger-ghost btn-sm" onclick="window._deleteMember(${m.id})">Delete</button>` : ""}
              </div>
            </td>
          </tr>
        `
        )
        .join("");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function openMemberModal(member = null) {
    $("memberForm").reset();
    $("memberId").value = member ? member.id : "";
    $("memberModalTitle").textContent = member ? "Edit Member" : "Add New Member";
    if (member) {
      $("memberName").value = member.name;
      $("memberEmail").value = member.email;
      $("memberPhone").value = member.phone || "";
      $("memberStatus").value = member.status;
    }
    openModal("memberModal");
  }

  window._editMember = (id) => {
    const member = state.members.find((m) => m.id === id);
    if (member) openMemberModal(member);
  };

  window._deleteMember = async (id) => {
    const member = state.members.find((m) => m.id === id);
    if (!confirm(`Delete member "${member?.name || "this member"}"?`)) return;
    try {
      await api(`/api/members/${id}`, { method: "DELETE" });
      toast("Member deleted.", "success");
      loadMembers();
      loadDashboard();
    } catch (err) {
      toast(err.message, "error");
    }
  };

  $("memberForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = $("memberId").value;
    const payload = {
      name: $("memberName").value.trim(),
      email: $("memberEmail").value.trim(),
      phone: $("memberPhone").value.trim(),
      status: $("memberStatus").value,
    };
    try {
      await api(id ? `/api/members/${id}` : "/api/members", {
        method: id ? "PUT" : "POST",
        body: JSON.stringify(payload),
      });
      closeModal("memberModal");
      toast(id ? "Member updated." : "Member registered.", "success");
      loadMembers();
      loadDashboard();
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("addMemberBtn").addEventListener("click", () => openMemberModal());
  $("memberSearch").addEventListener("input", debounce(loadMembers));

  // ---------- Loans & Overdue ----------

  async function loadLoans() {
    const status = $("loanStatusFilter").value;
    const q = $("loanSearch").value.trim();
    const params = new URLSearchParams({ status });
    if (q) params.set("q", q);
    try {
      const data = await api(`/api/loans?${params.toString()}`);
      state.loans = data.loans;
      const tbody = $("loansTableBody");
      if (!data.loans.length) {
        tbody.innerHTML = `<tr><td colspan="7" class="empty-state">No loan records found.</td></tr>`;
        return;
      }
      tbody.innerHTML = data.loans
        .map(
          (loan) => `
          <tr>
            <td>
              <div class="cell-title">${escapeHtml(loan.book_title)}</div>
              <div class="cell-sub">${escapeHtml(loan.book_author)}</div>
            </td>
            <td>
              <div class="cell-title">${escapeHtml(loan.member_name)}</div>
              <div class="cell-sub">${escapeHtml(loan.membership_id)}</div>
            </td>
            <td>${formatDate(loan.issued_at)}</td>
            <td>
              <div>${formatDate(loan.due_date)}</div>
              ${loan.returned_at ? `<div class="cell-sub">Returned ${formatDate(loan.returned_at)}</div>` : ""}
            </td>
            <td>${loan.current_fine > 0 ? `<strong style="color:var(--danger-text)">${formatCurrency(loan.current_fine)}</strong>` : "—"}</td>
            <td>${statusBadge(loan.status)}</td>
            <td class="text-right">
              <div class="actions-cell">
                <button class="btn btn-secondary btn-sm" onclick="window._showReceipt(${loan.id})">Receipt</button>
                ${loan.status === "returned"
                  ? ""
                  : `<button class="btn btn-primary btn-sm" onclick="window._returnLoan(${loan.id})">Return</button>`}
              </div>
            </td>
          </tr>
        `
        )
        .join("");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function loadOverdue() {
    try {
      const data = await api("/api/loans?status=overdue");
      const badge = $("overdueBadge");
      badge.textContent = data.loans.length;
      badge.classList.toggle("hidden", data.loans.length === 0);
      $("overdueSummary").textContent = `${data.loans.length} overdue`;

      const tbody = $("overdueTableBody");
      if (!data.loans.length) {
        tbody.innerHTML = `<tr><td colspan="6" class="empty-state">All books are returned on time.</td></tr>`;
        return;
      }
      tbody.innerHTML = data.loans
        .map(
          (loan) => `
          <tr>
            <td>
              <div class="cell-title">${escapeHtml(loan.book_title)}</div>
              <div class="cell-sub">${escapeHtml(loan.book_author)}</div>
            </td>
            <td>
              <div class="cell-title">${escapeHtml(loan.member_name)}</div>
              <div class="cell-sub">${escapeHtml(loan.membership_id)}</div>
            </td>
            <td>${formatDate(loan.due_date)}</td>
            <td><span class="badge badge-danger">${loan.overdue_days} days</span></td>
            <td><strong style="color:var(--danger-text)">${formatCurrency(loan.current_fine)}</strong></td>
            <td class="text-right">
              <button class="btn btn-primary btn-sm" onclick="window._returnLoan(${loan.id})">Mark Returned</button>
            </td>
          </tr>
        `
        )
        .join("");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  window._returnLoan = async (id) => {
    try {
      const result = await api(`/api/loans/${id}/return`, { method: "POST" });
      const msg =
        result.fine > 0
          ? `Returned "${result.book_title}". Late fine: ${formatCurrency(result.fine)}.`
          : `Returned "${result.book_title}" on time.`;
      toast(msg, "success");
      loadDashboard();
      if (state.activeTab === "loans") loadLoans();
      if (state.activeTab === "overdue") loadOverdue();
      if (state.activeTab === "books") loadBooks();
    } catch (err) {
      toast(err.message, "error");
    }
  };

  async function openIssueModal() {
    try {
      const [booksRes, membersRes] = await Promise.all([
        api("/api/books?status=available"),
        api("/api/members"),
      ]);
      const availableBooks = booksRes.books;
      const activeMembers = membersRes.members.filter((m) => m.status === "active");

      if (!availableBooks.length) return toast("No books are currently available to issue.", "error");
      if (!activeMembers.length) return toast("No active members found.", "error");

      $("issueBookSelect").innerHTML = availableBooks
        .map((b) => `<option value="${b.id}">${escapeHtml(b.title)} — ${escapeHtml(b.author)} (${b.available_copies} left)</option>`)
        .join("");

      $("issueMemberSelect").innerHTML = activeMembers
        .map((m) => `<option value="${m.id}">${escapeHtml(m.name)} (${escapeHtml(m.membership_id)})</option>`)
        .join("");

      const defaultDue = new Date();
      defaultDue.setDate(defaultDue.getDate() + 14);
      $("issueDueDate").value = defaultDue.toISOString().slice(0, 10);
      $("issueNotes").value = "";
      openModal("issueModal");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  $("issueForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      book_id: Number($("issueBookSelect").value),
      member_id: Number($("issueMemberSelect").value),
      due_date: $("issueDueDate").value,
      notes: $("issueNotes").value.trim(),
    };
    try {
      const loan = await api("/api/loans", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      closeModal("issueModal");
      toast(`Issued "${loan.book_title}" to ${loan.member_name}.`, "success");
      loadDashboard();
      if (state.activeTab === "loans") loadLoans();
      if (state.activeTab === "books") loadBooks();
      if (state.activeTab === "members") loadMembers();
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("issueBookBtn").addEventListener("click", openIssueModal);
  $("quickIssueBtn").addEventListener("click", openIssueModal);
  $("loanSearch").addEventListener("input", debounce(loadLoans));
  $("loanStatusFilter").addEventListener("change", loadLoans);
  $("exportLoansBtn").addEventListener("click", () => {
    if (!state.loans.length) return toast("No loans to export.", "error");
    downloadCsv(
      "library-loans.csv",
      ["Book", "Author", "Member", "Member ID", "Issued", "Due Date", "Returned", "Fine", "Status"],
      state.loans.map((l) => [
        l.book_title,
        l.book_author,
        l.member_name,
        l.membership_id,
        l.issued_at,
        l.due_date,
        l.returned_at || "",
        l.current_fine,
        l.status,
      ])
    );
  });

  // ---------- Member Borrowing History ----------

  window._viewHistory = async (memberId) => {
    try {
      const data = await api(`/api/members/${memberId}/history`);
      const m = data.member;
      const s = data.summary;
      $("historyModalTitle").textContent = `${m.name} — Borrowing History`;
      $("historyModalSubtitle").textContent = `${m.membership_id} · ${m.email}${m.phone ? ` · ${m.phone}` : ""}`;

      $("historyStats").innerHTML = `
        <div class="history-stat"><span>Total Borrowed</span><strong>${s.total_borrowed}</strong></div>
        <div class="history-stat"><span>Active Loans</span><strong>${s.active_loans}</strong></div>
        <div class="history-stat"><span>Overdue</span><strong style="${s.overdue_loans > 0 ? "color:var(--danger-text)" : ""}">${s.overdue_loans}</strong></div>
        <div class="history-stat"><span>Total Fines</span><strong>${formatCurrency(s.total_fines)}</strong></div>
      `;

      const loansBody = $("historyLoansBody");
      if (!data.loans.length) {
        loansBody.innerHTML = `<tr><td colspan="6" class="empty-state">No borrowing history yet.</td></tr>`;
      } else {
        loansBody.innerHTML = data.loans
          .map(
            (l) => `
            <tr>
              <td><div class="cell-title">${escapeHtml(l.book_title)}</div><div class="cell-sub">${escapeHtml(l.book_author)}</div></td>
              <td>${formatDate(l.issued_at)}</td>
              <td>${formatDate(l.due_date)}</td>
              <td>${formatDate(l.returned_at)}</td>
              <td>${l.current_fine > 0 ? formatCurrency(l.current_fine) : "—"}</td>
              <td>${statusBadge(l.status)}</td>
            </tr>
          `
          )
          .join("");
      }

      const resBody = $("historyReservationsBody");
      if (!data.reservations.length) {
        resBody.innerHTML = `<tr><td colspan="4" class="empty-state">No reservations found.</td></tr>`;
      } else {
        resBody.innerHTML = data.reservations
          .map(
            (r) => `
            <tr>
              <td><div class="cell-title">${escapeHtml(r.book_title)}</div><div class="cell-sub">${escapeHtml(r.book_author)}</div></td>
              <td>${formatDate(r.reserved_at)}</td>
              <td>${escapeHtml(r.notes || "—")}</td>
              <td>${reservationBadge(r.status)}</td>
            </tr>
          `
          )
          .join("");
      }

      openModal("historyModal");
    } catch (err) {
      toast(err.message, "error");
    }
  };

  // ---------- Reservations / Waitlist ----------

  function reservationBadge(status) {
    const map = {
      waiting: ["badge-warn", "Waiting"],
      fulfilled: ["badge-success", "Fulfilled"],
      cancelled: ["badge-danger", "Cancelled"],
    };
    const [cls, label] = map[status] || ["badge-info", status];
    return `<span class="badge ${cls}">${escapeHtml(label)}</span>`;
  }

  async function loadReservations() {
    const status = $("reservationStatusFilter").value;
    const q = $("reservationSearch").value.trim();
    const params = new URLSearchParams({ status });
    if (q) params.set("q", q);
    try {
      const data = await api(`/api/reservations?${params.toString()}`);
      state.reservations = data.reservations;
      const tbody = $("reservationsTableBody");
      if (!data.reservations.length) {
        tbody.innerHTML = `<tr><td colspan="7" class="empty-state">No reservations found.</td></tr>`;
        return;
      }
      tbody.innerHTML = data.reservations
        .map((r) => {
          const canFulfill = r.status === "waiting" && r.available_copies > 0;
          return `
            <tr>
              <td>
                <div class="cell-title">${escapeHtml(r.book_title)}</div>
                <div class="cell-sub">${escapeHtml(r.book_author)}</div>
              </td>
              <td>
                <div class="cell-title">${escapeHtml(r.member_name)}</div>
                <div class="cell-sub">${escapeHtml(r.membership_id)}</div>
              </td>
              <td>${formatDate(r.reserved_at)}</td>
              <td>${r.available_copies > 0 ? `<span class="badge badge-success">${r.available_copies} left</span>` : `<span class="badge badge-danger">0 left</span>`}</td>
              <td>${escapeHtml(r.notes || "—")}</td>
              <td>${reservationBadge(r.status)}</td>
              <td class="text-right">
                ${r.status === "waiting"
                  ? `<div class="actions-cell">
                      <button class="btn btn-primary btn-sm" ${canFulfill ? "" : "disabled title='No copies available yet'"} onclick="window._fulfillReservation(${r.id})">Fulfill</button>
                      <button class="btn btn-danger-ghost btn-sm" onclick="window._cancelReservation(${r.id})">Cancel</button>
                    </div>`
                  : `<span class="cell-sub">—</span>`}
              </td>
            </tr>
          `;
        })
        .join("");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function openReservationModal() {
    try {
      const [booksRes, membersRes] = await Promise.all([api("/api/books"), api("/api/members")]);
      const activeMembers = membersRes.members.filter((m) => m.status === "active");
      if (!booksRes.books.length) return toast("No books in catalog.", "error");
      if (!activeMembers.length) return toast("No active members found.", "error");

      $("resBookSelect").innerHTML = booksRes.books
        .map((b) => `<option value="${b.id}">${escapeHtml(b.title)} — ${escapeHtml(b.author)} (${b.available_copies}/${b.total_copies} avail)</option>`)
        .join("");
      $("resMemberSelect").innerHTML = activeMembers
        .map((m) => `<option value="${m.id}">${escapeHtml(m.name)} (${escapeHtml(m.membership_id)})</option>`)
        .join("");
      $("resNotes").value = "";
      openModal("reservationModal");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  window._fulfillReservation = async (id) => {
    try {
      const res = await api(`/api/reservations/${id}/fulfill`, { method: "POST" });
      toast(`Reservation fulfilled and issued (due ${formatDate(res.due_date)}).`, "success");
      loadReservations();
      loadDashboard();
    } catch (err) {
      toast(err.message, "error");
    }
  };

  window._cancelReservation = async (id) => {
    if (!confirm("Cancel this reservation?")) return;
    try {
      await api(`/api/reservations/${id}/cancel`, { method: "POST" });
      toast("Reservation cancelled.", "info");
      loadReservations();
      loadDashboard();
    } catch (err) {
      toast(err.message, "error");
    }
  };

  $("addReservationBtn").addEventListener("click", openReservationModal);
  $("reservationSearch").addEventListener("input", debounce(loadReservations));
  $("reservationStatusFilter").addEventListener("change", loadReservations);
  $("reservationForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/reservations", {
        method: "POST",
        body: JSON.stringify({
          book_id: Number($("resBookSelect").value),
          member_id: Number($("resMemberSelect").value),
          notes: $("resNotes").value.trim(),
        }),
      });
      closeModal("reservationModal");
      toast("Book reserved and added to waitlist.", "success");
      loadReservations();
      loadDashboard();
    } catch (err) {
      toast(err.message, "error");
    }
  });

  // ---------- Printable Receipts & Reports ----------

  window._showReceipt = (loanId) => {
    const loan = state.loans.find((l) => l.id === loanId);
    if (!loan) return;
    const fine = Number(loan.current_fine || 0);
    $("receiptContent").innerHTML = `
      <div class="receipt-header">
        <h4>BiblioDesk Library</h4>
        <p>Loan Receipt #LD-${String(loan.id).padStart(4, "0")} · ${new Date().toLocaleString()}</p>
      </div>
      <div class="receipt-row"><span>Member</span><strong>${escapeHtml(loan.member_name)} (${escapeHtml(loan.membership_id)})</strong></div>
      <div class="receipt-row"><span>Book</span><strong>${escapeHtml(loan.book_title)}</strong></div>
      <div class="receipt-row"><span>Author</span><strong>${escapeHtml(loan.book_author)}</strong></div>
      <div class="receipt-row"><span>Issued Date</span><strong>${formatDate(loan.issued_at)}</strong></div>
      <div class="receipt-row"><span>Due Date</span><strong>${formatDate(loan.due_date)}</strong></div>
      <div class="receipt-row"><span>Returned</span><strong>${loan.returned_at ? formatDate(loan.returned_at) : "Not returned yet"}</strong></div>
      <div class="receipt-row"><span>Status</span><strong>${escapeHtml(loan.status.toUpperCase())}</strong></div>
      <div class="receipt-row receipt-total"><span>Late Fine</span><strong>${fine > 0 ? formatCurrency(fine) : "₹0"}</strong></div>
      <p class="receipt-foot">Late fine rate: ₹10 / day after due date. Thank you for using BiblioDesk.</p>
    `;
    openModal("receiptModal");
  };

  $("printReceiptBtn").addEventListener("click", () => {
    document.body.classList.add("printing-receipt");
    window.print();
    setTimeout(() => document.body.classList.remove("printing-receipt"), 200);
  });

  $("printLoansBtn").addEventListener("click", () => window.print());
  $("printOverdueBtn").addEventListener("click", () => window.print());

  // ---------- Change Password ----------

  $("changePasswordBtn").addEventListener("click", () => {
    $("passwordForm").reset();
    openModal("passwordModal");
  });

  $("passwordForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const current_password = $("currentPasswordInput").value;
    const new_password = $("newPasswordInput").value;
    const confirm_password = $("confirmPasswordInput").value;
    if (new_password !== confirm_password) {
      return toast("New passwords do not match.", "error");
    }
    try {
      await api("/api/auth/change-password", {
        method: "POST",
        body: JSON.stringify({ current_password, new_password }),
      });
      closeModal("passwordModal");
      toast("Password updated successfully.", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  // ---------- Auth & Users (Admin) ----------

  async function loadUsers() {
    try {
      const data = await api("/api/users");
      state.users = data.users;
      const tbody = $("usersTableBody");
      tbody.innerHTML = data.users
        .map(
          (u) => `
          <tr>
            <td><div class="cell-title">${escapeHtml(u.full_name)}</div></td>
            <td><code>${escapeHtml(u.username)}</code></td>
            <td><span class="badge ${u.role === "admin" ? "badge-warn" : "badge-info"}">${escapeHtml(u.role.toUpperCase())}</span></td>
            <td>${formatDate(String(u.created_at || "").slice(0, 10))}</td>
            <td class="text-right">
              ${u.id === state.user?.id
                ? `<span class="cell-sub">Current user</span>`
                : `<button class="btn btn-danger-ghost btn-sm" onclick="window._deleteUser(${u.id})">Delete</button>`}
            </td>
          </tr>
        `
        )
        .join("");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  window._deleteUser = async (id) => {
    const user = state.users.find((u) => u.id === id);
    if (!confirm(`Delete account "${user?.username || "this account"}"?`)) return;
    try {
      await api(`/api/users/${id}`, { method: "DELETE" });
      toast("Account deleted.", "success");
      loadUsers();
    } catch (err) {
      toast(err.message, "error");
    }
  };

  $("addUserBtn").addEventListener("click", () => {
    $("userForm").reset();
    openModal("userModal");
  });

  $("userForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      full_name: $("userFullName").value.trim(),
      username: $("userUsername").value.trim(),
      role: $("userRole").value,
      password: $("userPassword").value,
    };
    try {
      await api("/api/users", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      closeModal("userModal");
      toast(`Account "${payload.username}" created.`, "success");
      loadUsers();
    } catch (err) {
      toast(err.message, "error");
    }
  });

  document.querySelectorAll(".demo-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      $("loginUsername").value = btn.dataset.user;
      $("loginPassword").value = btn.dataset.pass;
    });
  });

  $("loginForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = $("loginError");
    errEl.classList.add("hidden");
    try {
      const data = await api("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({
          username: $("loginUsername").value.trim(),
          password: $("loginPassword").value,
        }),
      });
      $("loginPassword").value = "";
      toast(`Welcome back, ${data.user.full_name}!`, "success");
      enterApp(data.user);
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  });

  $("logoutBtn").addEventListener("click", async () => {
    try {
      await api("/api/auth/logout", { method: "POST" });
    } catch {
      // Ignore logout network error
    }
    toast("Signed out.", "info");
    showLogin();
  });

  // Boot: check existing session
  (async () => {
    try {
      const data = await api("/api/auth/me");
      enterApp(data.user);
    } catch {
      showLogin();
    }
  })();
})();
