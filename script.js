/* PaChill SSO integration. Roles and sessions are verified by the backend. */
let csrfToken = "";

function loginSSO() {
    const requested = new URLSearchParams(location.search).get("next");
    const target = requested && requested.startsWith("/") && !requested.startsWith("//")
        ? requested : "/student-dashboard.html";
    location.assign("/auth/login?next=" + encodeURIComponent(target));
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

async function account() {
    const response = await fetch("/api/auth/me", {credentials: "same-origin"});
    if (response.status === 401) {
        location.assign("/login.html?next=" + encodeURIComponent(location.pathname));
        throw new Error("Sesi berakhir. Silakan login lagi.");
    }
    if (!response.ok) throw new Error("Akun tidak dapat dimuat. Silakan coba lagi.");
    const result = await response.json();
    csrfToken = result.csrf_token;
    return result.data;
}

function openFeature(feature) {
    if (feature === "Kuis") location.assign("/kuis.html");
    if (feature === "Materi") location.assign("/materi.html");
}

function openSubject(subject, feature) {
    // Archive detail is still owned by the file-storage workstream.
    alert("Mata Kuliah: " + subject + "\nFitur: " + feature +
          "\n\nHalaman detail mata kuliah akan segera dibuat.");
}

async function logout() {
    try {
        // Refresh CSRF in case an admin activation rotated the session in another tab.
        await account();
        const response = await fetch("/api/auth/logout", {
            method: "POST", credentials: "same-origin",
            headers: {"X-CSRF-Token": csrfToken}
        });
        const result = await response.json();
        if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "Logout gagal. Coba lagi.");
        location.assign(result.logout_url);
    } catch (error) {
        showError(error.message);
    }
}

 document.addEventListener("DOMContentLoaded", async () => {
    // Public landing/login pages do not initiate SSO or require an existing session.
    localStorage.removeItem("selectedRole");
    const roleElement = document.getElementById("selectedRole");
    if (roleElement) roleElement.textContent = "Akun SSO Universitas Indonesia";
    if (!document.body.classList.contains("dashboard-body")) return;
    try {
        const user = await account();
        const name = user.name || user.username;
        document.querySelectorAll(".student-profile h4").forEach(el => { el.textContent = name; });
        document.querySelectorAll(".profile-avatar").forEach(el => { el.textContent = name.slice(0, 1).toUpperCase(); });
        const greeting = document.querySelector(".welcome-section h1");
        if (greeting) greeting.textContent = "Halo, " + name + "!";
    } catch (error) {
        showError(error.message);
    }
});
