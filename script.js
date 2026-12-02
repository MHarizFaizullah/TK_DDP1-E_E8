
/* =====================================
   PACHILL - MAIN JAVASCRIPT
===================================== */


/* =====================================
   1. ROLE SELECTION
===================================== */

function selectRole(role) {
    localStorage.setItem("selectedRole", role);

    window.location.href = "login.html";
}


/* =====================================
   2. LOAD LOGIN PAGE
===================================== */

function loadLoginPage() {
    const role = localStorage.getItem("selectedRole");
    const roleElement = document.getElementById("selectedRole");

    // Berhenti jika bukan halaman login
    if (!roleElement) return;

    // Periksa role yang dipilih
    if (role !== "Mahasiswa" && role !== "ASDOS") {
        window.location.href = "role.html";
        return;
    }

    // Tampilkan role pada halaman login
    roleElement.textContent = role;
}


/* =====================================
   3. SIMULATE SSO LOGIN
===================================== */

function simulateSSO() {
    const role = localStorage.getItem("selectedRole");

    if (!role) {
        window.location.href = "role.html";
        return;
    }

    if (role === "Mahasiswa") {
        window.location.href = "student-dashboard.html";
    }

    else if (role === "ASDOS") {
        alert("Dashboard ASDOS akan segera tersedia!");
    }
}


/* =====================================
   4. OPEN DASHBOARD FEATURE
===================================== */

function openFeature(feature) {
    localStorage.setItem("selectedFeature", feature);

    if (feature === "Kuis") {
        window.location.href = "kuis.html";
    }

    else if (feature === "Materi") {
        window.location.href = "materi.html";
    }
}


/* =====================================
   5. OPEN COURSE
===================================== */

function openSubject(subject, feature) {
    localStorage.setItem("selectedCourse", subject);
    localStorage.setItem("selectedFeature", feature);

    alert(
        "Mata Kuliah: " + subject +
        "\nFitur: " + feature +
        "\n\nHalaman detail mata kuliah akan segera dibuat."
    );
}


/* =====================================
   6. LOGOUT
===================================== */

function logout() {
    localStorage.removeItem("selectedRole");
    localStorage.removeItem("selectedCourse");
    localStorage.removeItem("selectedFeature");

    window.location.href = "index.html";
}


/* =====================================
   7. INITIALIZE WEBSITE
===================================== */

document.addEventListener("DOMContentLoaded", function () {

    // Menampilkan role pada halaman login
    loadLoginPage();

});
