/* Same-tab SSO exchange and API requests for the Firebase deployment. */
(() => {
    const origin = window.PACHILL_API_ORIGIN;
    const verifierKey = "pachill.login-verifier";
    const tokenKey = "pachill.session";

    async function begin(next) {
        const random = crypto.getRandomValues(new Uint8Array(32));
        const verifier = btoa(String.fromCharCode(...random)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
        const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
        const challenge = Array.from(new Uint8Array(bytes), value => value.toString(16).padStart(2, "0")).join("");
        sessionStorage.setItem(verifierKey, verifier);
        location.assign(`${origin}/auth/login?${new URLSearchParams({next, challenge})}`);
    }

    async function finish() {
        if (location.pathname !== "/login.html") return;
        const code = new URLSearchParams(location.hash.slice(1)).get("sso_code");
        if (!code) return;
        history.replaceState(null, "", location.pathname + location.search);
        const verifier = sessionStorage.getItem(verifierKey);
        sessionStorage.removeItem(verifierKey);
        if (!verifier) throw new Error("Mulai ulang login SSO dari tab ini.");
        const response = await fetch(`${origin}/api/auth/exchange`, {
            method: "POST",
            credentials: "omit",
            redirect: "error",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({code, verifier}),
        });
        if (!response.ok) throw new Error("Sesi login berakhir. Klik Login SSO untuk mencoba lagi.");
        const {token, next} = await response.json();
        sessionStorage.setItem(tokenKey, token);
        const target = new URL(next, location.origin);
        location.replace(target.origin === location.origin ? target.href : "/student-dashboard.html");
    }

    function clear() {
        sessionStorage.removeItem(tokenKey);
    }

    async function apiRequest(path, options = {}) {
        const url = new URL(path, origin);
        if (url.origin !== origin || !url.pathname.startsWith("/api/")) throw new Error("Alamat API tidak valid.");
        const headers = new Headers(options.headers);
        const token = sessionStorage.getItem(tokenKey);
        if (token) headers.set("Authorization", `Bearer ${token}`);
        const response = await fetch(url, {...options, headers, credentials: "omit", redirect: "error"});
        if (response.status === 401) clear();
        return response;
    }

    async function openResource(item, preview) {
        const tab = preview ? window.open("about:blank", "_blank") : null;
        if (tab) tab.opener = null;
        try {
            const path = preview ? `${item.download_url}?inline=true` : item.download_url;
            const response = await apiRequest(path);
            if (response.status === 401) {
                location.assign("/login.html?next=" + encodeURIComponent(location.pathname + location.search));
                throw new Error("Sesi berakhir. Silakan login lagi.");
            }
            if (!response.ok) throw new Error("File tidak bisa dibuka.");
            const blob = await response.blob();
            const canPreview = tab && ["application/pdf", "image/jpeg", "image/png"].includes(blob.type);
            const url = URL.createObjectURL(blob);
            if (canPreview) {
                tab.location.replace(url);
            } else {
                if (tab) tab.close();
                const link = document.createElement("a");
                link.href = url;
                link.download = item.original_name;
                document.body.append(link);
                link.click();
                link.remove();
            }
            setTimeout(() => URL.revokeObjectURL(url), 60000);
        } catch (error) {
            if (tab) tab.close();
            throw error;
        }
    }

    window.PaChillWeb = {begin, finish, clear, apiRequest, openResource};
})();
