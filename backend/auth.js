let csrfToken = "";
const $ = (id) => document.getElementById(id);
const apiRequest = window.PaChillWeb ? window.PaChillWeb.apiRequest : window.fetch.bind(window);
const explain = {
  admin_config: "Admin aplikasi ditetapkan melalui konfigurasi server (ADMIN_SSO_USERNAME).",
  special_code: "Admin aplikasi diaktifkan dengan kode khusus setelah login SSO.",
  asdos: "Identitas diverifikasi SSO; penugasan asdos dan mata kuliah ditetapkan admin aplikasi.",
  mahasiswa: "Akun SSO UI terverifikasi otomatis mendapat role default mahasiswa; staff tidak otomatis dianggap asdos.",
  unassigned: "SSO berhasil, tetapi role ini belum memiliki hak akses akademik. Hubungi admin. Staff tidak otomatis dianggap asdos."
};
async function api(path, method = "GET", body) {
  const headers = {};
  if (method !== "GET") headers["X-CSRF-Token"] = csrfToken;
  if (body) headers["Content-Type"] = "application/json";
  const response = await apiRequest(path, { method, headers, body: body ? JSON.stringify(body) : undefined, credentials: "same-origin" });
  if (response.status === 401) { location.assign("/login.html?next=%2Faccount.html"); throw new Error("Silakan login SSO lagi."); }
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Data belum valid. Periksa isianmu.");
  return data;
}
async function load() {
  const {data: user, csrf_token, admin_claim_enabled} = await api("/api/auth/me");
  csrfToken = csrf_token;
  $("identity").textContent = user.name;
  $("profile").replaceChildren();
  const classIds = Array.isArray(user.class_ids) && user.class_ids.length ? user.class_ids.join(", ") : "—";
  const courseIds = Array.isArray(user.course_ids) && user.course_ids.length ? user.course_ids.join(", ") : "—";
  for (const [label, value] of [
    ["Username", user.username],
    ["NPM", user.npm || "Tidak tersedia"],
    ["Role aplikasi", user.role],
    ["Role dari SSO", user.sso_role || "Tidak tersedia"],
    ["ID kelas tugas (asdos)", classIds],
    ["Mata kuliah tugas (legacy)", courseIds]
  ]) {
    const dt = document.createElement("dt"), dd = document.createElement("dd");
    dt.textContent = label; dd.textContent = value;
    $("profile").append(dt, dd);
  }
  const explainKey = user.role === "admin" ? (user.role_source === "admin_config" ? "admin_config" : "special_code") : user.role;
  $("role-explanation").textContent = explain[explainKey] || "";
  $("claim-panel").hidden = user.role === "admin" || !admin_claim_enabled;
  $("admin-panel").hidden = user.role !== "admin";
  if (user.role === "admin") {
    const {data} = await api("/api/admin/asdos");
    $("assignments").replaceChildren();
    for (const assignment of data) {
      const item = document.createElement("li");
      item.textContent = `${assignment.username} · ${assignment.course_id}`;
      $("assignments").append(item);
    }
    if (!data.length) $("assignments").textContent = "Belum ada penugasan.";
  }
}
async function action(task) {
  $("message").textContent = "Memproses…";
  try { await task(); $("message").textContent = "Berhasil disimpan."; }
  catch (error) { $("message").textContent = error.message; }
}
$("claim-form").addEventListener("submit", (event) => {
  event.preventDefault();
  action(async () => {
    await api("/api/auth/admin/claim", "POST", {code: $("admin-code").value.trim()});
    $("admin-code").value = "";
    await load();
  });
});
$("asdos-form").addEventListener("submit", (event) => {
  event.preventDefault();
  action(async () => {
    await api("/api/admin/asdos/" + encodeURIComponent($("asdos-username").value.trim()), "PUT", {course_ids: $("courses").value.split(",").map(value => value.trim()).filter(Boolean)});
    await load();
  });
});
$("revoke").addEventListener("click", () => action(async () => {
  if (!$("asdos-username").value.trim()) throw new Error("Isi username SSO terlebih dahulu.");
  await api("/api/admin/asdos/" + encodeURIComponent($("asdos-username").value.trim()), "DELETE");
  await load();
}));
$("logout").addEventListener("click", () => action(async () => {
  const result = await api("/api/auth/logout", "POST");
  window.PaChillWeb?.clear();
  location.assign(result.logout_url);
}));
load().catch(error => { $("message").textContent = error.message; });
