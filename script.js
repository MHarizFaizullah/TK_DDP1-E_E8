/* PaChill SSO integration & shared API helpers. Roles and sessions are verified by the backend. */
let csrfToken = "";
let sessionCache = null;
let sessionPromise = null;
const apiRequest = window.PaChillWeb ? window.PaChillWeb.apiRequest : window.fetch.bind(window);

function loginSSO() {
    const requested = new URLSearchParams(location.search).get("next");
    const target = requested && requested.startsWith("/") && !requested.startsWith("//")
        ? requested : "/student-dashboard.html";
    if (window.PaChillWeb) {
        window.PaChillWeb.begin(target).catch(error => showError(error.message));
    } else {
        location.assign("/auth/login?next=" + encodeURIComponent(target));
    }
}

// Compatibility for the old role page: a choice cannot grant permissions.
function selectRole() {
    location.assign("/login.html");
}

function showError(message) {
    let status = document.getElementById("session-message");
    if (!status) {
        status = document.createElement("p");
        status.id = "session-message";
        status.setAttribute("role", "alert");
        (document.querySelector("main") || document.body).prepend(status);
    }
    status.textContent = message;
}

function formatErrorDetail(detail, fallback) {
    if (typeof detail === "string" && detail.trim()) return detail;
    if (Array.isArray(detail) && detail.length) {
        return detail.map((item) => {
            if (typeof item === "string") return item;
            const loc = Array.isArray(item.loc) ? item.loc[item.loc.length - 1] : "";
            return loc ? `${loc}: ${item.msg}` : (item.msg || "Input tidak valid.");
        }).join("; ");
    }
    return fallback || "Permintaan gagal. Silakan coba lagi.";
}

async function getSession(force = false) {
    if (!force && sessionCache) return sessionCache;
    if (!force && sessionPromise) return sessionPromise;

    sessionPromise = (async () => {
        const response = await apiRequest("/api/auth/me", { credentials: "same-origin" });
        if (response.status === 401) {
            const nextPath = location.pathname + location.search;
            location.assign("/login.html?next=" + encodeURIComponent(nextPath));
            throw new Error("Sesi berakhir. Silakan login lagi.");
        }
        if (!response.ok) {
            throw new Error("Akun tidak dapat dimuat. Silakan coba lagi.");
        }
        const result = await response.json();
        csrfToken = result.csrf_token;
        sessionCache = {
            user: result.data,
            csrfToken: result.csrf_token,
            adminClaimEnabled: Boolean(result.admin_claim_enabled),
        };
        return sessionCache;
    })();

    try {
        return await sessionPromise;
    } finally {
        sessionPromise = null;
    }
}

async function account() {
    const session = await getSession();
    return session.user;
}

async function apiFetch(path, options = {}) {
    const method = (options.method || "GET").toUpperCase();
    const headers = Object.assign({}, options.headers || {});
    if (method !== "GET" && method !== "HEAD") {
        if (!csrfToken) await getSession();
        headers["X-CSRF-Token"] = csrfToken;
    }
    let body = options.body;
    if (body !== undefined && !(body instanceof Blob) && typeof body !== "string") {
        headers["Content-Type"] = "application/json";
        body = JSON.stringify(body);
    }

    const response = await apiRequest(path, {
        method,
        headers,
        body,
        credentials: "same-origin",
    });

    if (response.status === 401) {
        sessionCache = null;
        location.assign("/login.html?next=" + encodeURIComponent(location.pathname + location.search));
        throw new Error("Sesi berakhir. Silakan login lagi.");
    }

    const contentType = response.headers.get("content-type") || "";
    const payload = contentType.includes("application/json") ? await response.json() : null;
    if (!response.ok) {
        const msg = formatErrorDetail(payload && payload.detail, `Gagal (${response.status}).`);
        const err = new Error(msg);
        err.status = response.status;
        err.payload = payload;
        throw err;
    }
    return payload;
}

async function uploadRawFile(path, file) {
    if (!csrfToken) await getSession();
    const response = await apiRequest(path, {
        method: "POST",
        credentials: "same-origin",
        headers: {
            "Content-Type": "application/octet-stream",
            "X-CSRF-Token": csrfToken,
        },
        body: file,
    });
    if (response.status === 401) {
        sessionCache = null;
        location.assign("/login.html?next=" + encodeURIComponent(location.pathname + location.search));
        throw new Error("Sesi berakhir. Silakan login lagi.");
    }
    const contentType = response.headers.get("content-type") || "";
    const payload = contentType.includes("application/json") ? await response.json() : null;
    if (!response.ok) {
        const msg = formatErrorDetail(payload && payload.detail, `Unggah gagal (${response.status}).`);
        const err = new Error(msg);
        err.status = response.status;
        throw err;
    }
    return payload;
}

function el(tag, attrs = null, ...children) {
    const node = document.createElement(tag);
    if (attrs) {
        for (const [key, value] of Object.entries(attrs)) {
            if (value === null || value === undefined || value === false) continue;
            if (key === "className") {
                node.className = value;
            } else if (key === "dataset" && typeof value === "object") {
                for (const [dKey, dVal] of Object.entries(value)) {
                    node.dataset[dKey] = dVal;
                }
            } else if (key.startsWith("on") && typeof value === "function") {
                node.addEventListener(key.slice(2).toLowerCase(), value);
            } else if (key === "text") {
                node.textContent = String(value);
            } else if (key in node && key !== "list" && key !== "form") {
                node[key] = value;
            } else {
                node.setAttribute(key, value === true ? "" : String(value));
            }
        }
    }
    for (const child of children.flat()) {
        if (child === null || child === undefined || child === false) continue;
        node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return node;
}

function showBanner(container, message, type = "info") {
    if (!container) return;
    if (!message) {
        container.replaceChildren();
        return;
    }
    const banner = el("div", {
        className: `portal-banner portal-banner-${type}`,
        role: type === "error" ? "alert" : "status",
    }, message);
    container.replaceChildren(banner);
}

function formatBytes(bytes) {
    if (typeof bytes !== "number" || Number.isNaN(bytes)) return "-";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatSemester(startYear, term) {
    const termLabel = term ? term.charAt(0).toUpperCase() + term.slice(1) : "";
    return `${startYear}/${Number(startYear) + 1} · ${termLabel}`;
}

function formatDate(iso) {
    if (!iso) return "-";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return iso;
    return date.toLocaleString("id-ID", { dateStyle: "medium", timeStyle: "short" });
}

function roleDisplay(role) {
    const map = {
        admin: "Admin",
        asdos: "Asisten Dosen",
        mahasiswa: "Mahasiswa",
        unassigned: "Belum Memiliki Peran",
    };
    return map[role] || role || "Fasilkom UI";
}

function openFeature(feature) {
    if (feature === "Kuis") location.assign("/kuis.html");
    if (feature === "Materi") location.assign("/materi.html");
    if (feature === "Pendaftaran") location.assign("/enrollment.html");
}

function openSubject(classId, feature) {
    const tab = feature === "Kuis" ? "kuis" : feature === "Kelola" ? "kelola" : "materi";
    location.assign(`/kelas.html?id=${encodeURIComponent(classId)}&tab=${encodeURIComponent(tab)}`);
}

async function logout() {
    try {
        // Refresh CSRF in case an admin activation rotated the session in another tab.
        await getSession(true);
        const response = await apiRequest("/api/auth/logout", {
            method: "POST",
            credentials: "same-origin",
            headers: { "X-CSRF-Token": csrfToken },
        });
        const result = await response.json();
        if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "Logout gagal. Coba lagi.");
        sessionCache = null;
        window.PaChillWeb?.clear();
        location.assign(result.logout_url);
    } catch (error) {
        showError(error.message);
    }
}

window.PaChill = {
    account,
    getSession,
    getCsrfToken: () => csrfToken,
    apiFetch,
    uploadRawFile,
    el,
    showBanner,
    formatBytes,
    formatSemester,
    formatDate,
    formatErrorDetail,
    openSubject,
};

document.addEventListener("DOMContentLoaded", async () => {
    // Public landing/login pages do not initiate SSO or require an existing session.
    if (window.PaChillWeb) {
        window.PaChillWeb.finish().catch(error => showError(error.message));
    }
    localStorage.removeItem("selectedRole");
    const roleElement = document.getElementById("selectedRole");
    if (roleElement) roleElement.textContent = "Akun SSO Universitas Indonesia";
    if (!document.body.classList.contains("dashboard-body")) return;
    try {
        const session = await getSession();
        const user = session.user;
        const name = user.name || user.username;
        document.querySelectorAll(".student-profile h4").forEach((node) => { node.textContent = name; });
        document.querySelectorAll(".student-profile p").forEach((node) => {
            node.textContent = `Fasilkom UI · ${roleDisplay(user.role)}`;
        });
        document.querySelectorAll(".profile-avatar").forEach((node) => {
            node.textContent = name.slice(0, 1).toUpperCase();
        });
        const greeting = document.querySelector(".welcome-section h1");
        if (greeting) greeting.textContent = "Halo, " + name + "!";
    } catch (error) {
        showError(error.message);
    }
});
