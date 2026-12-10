/* PaChill Portal: dynamic course listing, detail kelas, kuis/nilai, materi, enrollment & admin controls.
 * All API text is rendered using textContent via PaChill.el (never innerHTML) to prevent XSS.
 */
(function () {
    const P = window.PaChill;
    if (!P) return;
    const { apiFetch, uploadRawFile, getSession, el, showBanner, formatBytes, formatSemester, formatDate, openSubject } = P;

    const COLORS = ["blue", "red", "purple", "green", "orange"];
    const INLINE_MIMES = new Set(["application/pdf", "image/png", "image/jpeg"]);

    function iconCode(courseCode, courseName) {
        const words = (courseName || courseCode || "MK").trim().split(/\s+/);
        if (words.length >= 2) {
            return (words[0][0] + words[1][0]).toUpperCase();
        }
        return (courseCode || "MK").slice(0, 2).toUpperCase();
    }

    function statusBadge(text, variant) {
        return el("span", { className: `portal-badge portal-badge-${variant || "neutral"}` }, text);
    }

    function createTable(headers, rows) {
        const thead = el("thead", null, el("tr", null, headers.map((h) => el("th", null, h))));
        const tbody = el("tbody", null, rows.map((cells) => el("tr", null, cells.map((cell) => el("td", null, cell)))));
        return el("table", { className: "portal-table" }, thead, tbody);
    }

    function makeDownloadLinks(item) {
        const wrap = el("div", { className: "inline-actions" });
        if (INLINE_MIMES.has(item.mime_type)) {
            wrap.append(el("a", {
                href: `${item.download_url}?inline=true`,
                target: "_blank",
                rel: "noopener noreferrer",
                className: "portal-btn portal-btn-ghost portal-btn-sm",
                onclick: window.PaChillWeb && ((event) => {
                    event.preventDefault();
                    window.PaChillWeb.openResource(item, true).catch(error => showError(error.message));
                }),
            }, "Pratinjau"));
        }
        wrap.append(el("a", {
            href: item.download_url,
            className: "portal-btn portal-btn-secondary portal-btn-sm",
            onclick: window.PaChillWeb && ((event) => {
                event.preventDefault();
                window.PaChillWeb.openResource(item, false).catch(error => showError(error.message));
            }),
        }, "Unduh"));
        return wrap;
    }

    /* =====================================================
       1. MATERI & KUIS CLASS LISTING (materi.html / kuis.html)
    ===================================================== */
    async function initClassListPage(mode) {
        const statusBox = document.getElementById("portal-status");
        const grid = document.getElementById("class-grid");
        const emptyBox = document.getElementById("class-empty");
        const featureName = mode === "kuis" ? "Kuis" : "Materi";

        try {
            await getSession();
            const classesRes = await apiFetch("/api/academic/classes");
            const classes = classesRes.data || [];

            grid.replaceChildren();
            if (!classes.length) {
                emptyBox.hidden = false;
                emptyBox.replaceChildren(
                    el("p", null, "Kamu belum terdaftar atau ditugaskan pada kelas mana pun."),
                    el("a", { href: "/enrollment.html", className: "portal-btn portal-btn-primary" }, "Buka Pendaftaran Kelas →")
                );
            } else {
                emptyBox.hidden = true;
                classes.forEach((cls, idx) => {
                    const color = COLORS[idx % COLORS.length];
                    const roleBadge = cls.can_manage
                        ? statusBadge("Pengelola", "info")
                        : statusBadge("Mahasiswa", "success");
                    const card = el("article", { className: "subject-card" },
                        el("div", { className: "card-top-row" },
                            el("div", { className: `subject-icon ${color}` }, iconCode(cls.course_code, cls.course_name)),
                            roleBadge
                        ),
                        el("h3", null, cls.course_name),
                        el("p", null, `${cls.course_code} · Kelas ${cls.label} · ${cls.program_id} · ${formatSemester(cls.start_year, cls.term)}`),
                        el("button", {
                            type: "button",
                            onclick: () => openSubject(cls.id, featureName),
                        }, mode === "kuis" ? "Lihat Kuis & Nilai →" : "Lihat Materi →")
                    );
                    grid.append(card);
                });
            }

            if (mode === "kuis") {
                await loadMyGradesSummary();
            }
        } catch (error) {
            showBanner(statusBox, error.message, "error");
        }
    }

    async function loadMyGradesSummary() {
        const section = document.getElementById("my-grades-section");
        const container = document.getElementById("my-grades-container");
        if (!section || !container) return;
        try {
            const res = await apiFetch("/api/academic/me/grades");
            const grades = res.data || [];
            section.hidden = false;
            if (!grades.length) {
                container.replaceChildren(el("p", { className: "muted-text" }, "Belum ada nilai kuis yang dipublikasikan."));
                return;
            }
            const rows = grades.map((g) => [
                `${g.course_code} (${g.label})`,
                g.title,
                g.score === null ? statusBadge("Belum dinilai", "neutral") : statusBadge(String(g.score), "success"),
                String(g.max_score),
                formatSemester(g.start_year, g.term),
                el("a", {
                    href: `/kelas.html?id=${encodeURIComponent(g.class_id)}&tab=kuis`,
                    className: "inline-link",
                }, "Buka Kelas →"),
            ]);
            container.replaceChildren(createTable(["Kelas", "Kuis", "Nilai", "Maks", "Semester", "Aksi"], rows));
        } catch (error) {
            if (error.status === 403) {
                section.hidden = true;
                return;
            }
            section.hidden = false;
            container.replaceChildren(el("p", { className: "muted-text" }, error.message));
        }
    }

    /* =====================================================
       2. COURSE DETAIL PAGE (kelas.html)
    ===================================================== */
    async function initKelasPage() {
        const params = new URLSearchParams(location.search);
        const classId = Number(params.get("id"));
        let activeTab = params.get("tab") || "materi";

        const statusBox = document.getElementById("portal-status");
        const headerBox = document.getElementById("class-header");
        const tabsNav = document.getElementById("class-tabs");
        const backLink = document.getElementById("back-link");
        if (activeTab === "kuis" && backLink) {
            backLink.href = "kuis.html";
            backLink.textContent = "← Kembali ke Arsip Kuis";
        }

        if (!classId || !Number.isInteger(classId) || classId <= 0) {
            headerBox.replaceChildren(el("p", { className: "muted-text" }, "ID kelas tidak valid."));
            showBanner(statusBox, "Pilih kelas terlebih dahulu dari halaman Materi, Kuis, atau Pendaftaran.", "error");
            return;
        }

        const session = await getSession();
        const currentUser = session.user;

        let classDetail = null;
        let selectedQuizId = null;
        let semestersMap = new Map();

        async function loadSemestersLookup() {
            try {
                const res = await apiFetch("/api/academic/semesters");
                semestersMap = new Map((res.data || []).map((s) => [s.id, s]));
            } catch (_) {
                semestersMap = new Map();
            }
        }

        async function loadClassDetail() {
            const [clsRes, coursesRes] = await Promise.all([
                apiFetch(`/api/academic/classes/${classId}`),
                apiFetch("/api/academic/courses").catch(() => ({ data: [] })),
            ]);
            classDetail = clsRes.data;
            const courseMatch = (coursesRes.data || []).find((c) => c.code === classDetail.course_code);
            const sem = semestersMap.get(classDetail.semester_id);
            const courseTitle = courseMatch ? `${courseMatch.name} (${classDetail.course_code})` : classDetail.course_code;
            const semLabel = sem ? formatSemester(sem.start_year, sem.term) : `Semester #${classDetail.semester_id}`;

            headerBox.replaceChildren(
                el("div", { className: "class-hero-row" },
                    el("div", null,
                        el("p", { className: "feature-category" }, `${classDetail.program_id} · KELAS ${classDetail.label} · ${semLabel}`),
                        el("h1", { className: "class-title" }, courseTitle)
                    ),
                    el("div", { className: "badge-group" },
                        classDetail.can_manage ? statusBadge("Pengelola Kelas", "info") : statusBadge("Mahasiswa Terdaftar", "success"),
                        classDetail.registration_open ? statusBadge("Pendaftaran Dibuka", "success") : statusBadge("Pendaftaran Ditutup", "neutral")
                    )
                )
            );

            tabsNav.hidden = false;
            const kelolaBtn = document.getElementById("tab-btn-kelola");
            kelolaBtn.hidden = !classDetail.can_manage;
            if (!classDetail.can_manage && activeTab === "kelola") {
                activeTab = "materi";
            }
        }

        function switchTab(tab) {
            activeTab = tab;
            for (const btn of tabsNav.querySelectorAll(".portal-tab")) {
                btn.classList.toggle("active", btn.dataset.tab === tab);
            }
            document.getElementById("panel-materi").hidden = tab !== "materi";
            document.getElementById("panel-kuis").hidden = tab !== "kuis";
            document.getElementById("panel-kelola").hidden = tab !== "kelola" || !classDetail.can_manage;

            const nextUrl = new URL(location.href);
            nextUrl.searchParams.set("tab", tab);
            history.replaceState(null, "", nextUrl.toString());
        }

        tabsNav.addEventListener("click", async (event) => {
            const btn = event.target.closest(".portal-tab");
            if (!btn || btn.hidden) return;
            switchTab(btn.dataset.tab);
            if (btn.dataset.tab === "materi") await loadMaterials();
            if (btn.dataset.tab === "kuis") await loadQuizzesSection();
            if (btn.dataset.tab === "kelola") await loadManageSection();
        });

        /* --- Tab Materi --- */
        async function loadMaterials() {
            const uploadCard = document.getElementById("material-upload-card");
            const listBox = document.getElementById("materials-list");
            uploadCard.hidden = !classDetail.can_manage;
            try {
                const res = await apiFetch(`/api/resources/classes/${classId}?kind=materi`);
                const items = res.data || [];
                if (!items.length) {
                    listBox.replaceChildren(el("p", { className: "muted-text" }, "Belum ada materi yang diunggah untuk kelas ini."));
                    return;
                }
                const list = el("div", { className: "resource-list" });
                for (const item of items) {
                    const actions = makeDownloadLinks(item);
                    if (classDetail.can_manage) {
                        actions.append(el("button", {
                            type: "button",
                            className: "portal-btn portal-btn-danger portal-btn-sm",
                            onclick: async () => {
                                if (!confirm(`Hapus materi "${item.title}"?`)) return;
                                try {
                                    await apiFetch(`/api/resources/${item.id}`, { method: "DELETE" });
                                    showBanner(statusBox, `Materi "${item.title}" berhasil dihapus.`, "success");
                                    await loadMaterials();
                                } catch (err) {
                                    showBanner(statusBox, err.message, "error");
                                }
                            },
                        }, "Hapus"));
                    }
                    list.append(el("div", { className: "resource-item" },
                        el("div", { className: "resource-info" },
                            el("strong", null, item.title),
                            el("p", { className: "muted-text" },
                                `${item.original_name} · ${formatBytes(item.size_bytes)} · Diunggah oleh ${item.uploaded_by} · ${formatDate(item.created_at)}`)
                        ),
                        actions
                    ));
                }
                listBox.replaceChildren(list);
            } catch (error) {
                showBanner(statusBox, error.message, "error");
            }
        }

        const matUploadForm = document.getElementById("material-upload-form");
        matUploadForm.addEventListener("submit", async (event) => {
            event.preventDefault();
            const title = document.getElementById("material-title").value.trim();
            const fileInput = document.getElementById("material-file");
            const file = fileInput.files[0];
            if (!title || !file) {
                showBanner(statusBox, "Judul dan file materi wajib diisi.", "error");
                return;
            }
            try {
                const qs = new URLSearchParams({ title, filename: file.name });
                await uploadRawFile(`/api/resources/classes/${classId}/materials?${qs.toString()}`, file);
                matUploadForm.reset();
                showBanner(statusBox, `Materi "${title}" berhasil diunggah.`, "success");
                await loadMaterials();
            } catch (error) {
                showBanner(statusBox, error.message, "error");
            }
        });

        /* --- Tab Kuis & Nilai --- */
        async function loadQuizzesSection() {
            const studentView = document.getElementById("student-quiz-view");
            const staffView = document.getElementById("staff-quiz-view");
            studentView.hidden = classDetail.can_manage;
            staffView.hidden = !classDetail.can_manage;

            try {
                const [quizzesRes, scansRes] = await Promise.all([
                    apiFetch(`/api/academic/classes/${classId}/quizzes`),
                    apiFetch(`/api/resources/classes/${classId}?kind=scan_kuis`),
                ]);
                const quizzes = quizzesRes.data || [];
                const scans = scansRes.data || [];

                if (!classDetail.can_manage) {
                    await renderStudentQuizzes(quizzes, scans);
                } else {
                    await renderStaffQuizzes(quizzes, scans);
                }
            } catch (error) {
                showBanner(statusBox, error.message, "error");
            }
        }

        async function renderStudentQuizzes(quizzes, scans) {
            const container = document.getElementById("student-quiz-list");
            if (!quizzes.length) {
                container.replaceChildren(el("p", { className: "muted-text" }, "Belum ada kuis yang dipublikasikan di kelas ini."));
                return;
            }
            let gradesByQuiz = new Map();
            let gradeNote = "";
            try {
                const gradesRes = await apiFetch("/api/academic/me/grades");
                for (const g of (gradesRes.data || [])) {
                    if (g.class_id === classId) gradesByQuiz.set(g.quiz_id, g);
                }
            } catch (err) {
                if (err.status === 403) gradeNote = err.message;
                else throw err;
            }

            const scanByQuiz = new Map(scans.map((s) => [s.quiz_id, s]));
            const rows = quizzes.map((q) => {
                const g = gradesByQuiz.get(q.id);
                const scan = scanByQuiz.get(q.id);
                const scoreCell = gradeNote
                    ? statusBadge("NPM tidak tersedia", "neutral")
                    : (!g || g.score === null)
                        ? statusBadge("Belum dinilai", "neutral")
                        : statusBadge(`${g.score} / ${q.max_score}`, "success");
                const scanCell = scan
                    ? makeDownloadLinks(scan)
                    : el("span", { className: "muted-text" }, "Belum ada scan");
                return [q.title, String(q.max_score), scoreCell, scanCell];
            });
            const nodes = [];
            if (gradeNote) nodes.push(el("p", { className: "muted-text" }, gradeNote));
            nodes.push(createTable(["Judul Kuis", "Skor Maks", "Nilai Saya", "Scan Jawaban"], rows));
            container.replaceChildren(...nodes);
        }

        async function renderStaffQuizzes(quizzes, scans) {
            const listBox = document.getElementById("staff-quiz-list");
            const gradingPanel = document.getElementById("quiz-grading-panel");

            if (!quizzes.length) {
                listBox.replaceChildren(el("p", { className: "muted-text" }, "Belum ada kuis. Buat kuis pertama menggunakan formulir di atas."));
                gradingPanel.hidden = true;
                return;
            }

            const rows = quizzes.map((q) => {
                const pubBadge = q.published
                    ? statusBadge("Dipublikasikan", "success")
                    : statusBadge("Draft", "neutral");
                const actions = el("div", { className: "inline-actions" },
                    el("button", {
                        type: "button",
                        className: "portal-btn portal-btn-primary portal-btn-sm",
                        onclick: () => openGradingPanel(q),
                    }, selectedQuizId === q.id ? "Sedang Dibuka" : "Kelola Nilai & Scan"),
                    el("button", {
                        type: "button",
                        className: "portal-btn portal-btn-secondary portal-btn-sm",
                        onclick: async () => {
                            try {
                                await apiFetch(`/api/academic/quizzes/${q.id}/publication`, {
                                    method: "PUT",
                                    body: { published: !q.published, expected_version: q.version },
                                });
                                showBanner(statusBox, `Status publikasi "${q.title}" diperbarui.`, "success");
                                await loadQuizzesSection();
                            } catch (err) {
                                showBanner(statusBox, err.message, "error");
                                if (err.status === 409) await loadQuizzesSection();
                            }
                        },
                    }, q.published ? "Sembunyikan" : "Publikasikan")
                );
                return [q.title, String(q.max_score), pubBadge, `v${q.version}`, actions];
            });

            listBox.replaceChildren(createTable(["Kuis", "Maks", "Status", "Versi", "Aksi"], rows));

            if (selectedQuizId) {
                const current = quizzes.find((q) => q.id === selectedQuizId);
                if (current) {
                    await openGradingPanel(current, scans);
                } else {
                    gradingPanel.hidden = true;
                }
            }
        }

        async function openGradingPanel(quiz, prefetchedScans) {
            selectedQuizId = quiz.id;
            const gradingPanel = document.getElementById("quiz-grading-panel");
            const titleEl = document.getElementById("selected-quiz-title");
            const wrap = document.getElementById("quiz-grades-table-wrap");
            const historyPanel = document.getElementById("grade-history-panel");
            gradingPanel.hidden = false;
            historyPanel.hidden = true;
            titleEl.textContent = `Penilaian & Scan: ${quiz.title} (Maks: ${quiz.max_score})`;

            try {
                const [gradesRes, scansRes] = await Promise.all([
                    apiFetch(`/api/academic/quizzes/${quiz.id}/grades`),
                    prefetchedScans ? Promise.resolve({ data: prefetchedScans }) : apiFetch(`/api/resources/classes/${classId}?kind=scan_kuis`),
                ]);
                const rosterGrades = gradesRes.data || [];
                const scans = (scansRes.data || []).filter((s) => s.quiz_id === quiz.id);
                const scanByNpm = new Map(scans.map((s) => [s.npm, s]));

                if (!rosterGrades.length) {
                    wrap.replaceChildren(el("p", { className: "muted-text" }, "Belum ada mahasiswa aktif di kelas ini. Tambahkan mahasiswa di tab Roster & Pengaturan."));
                    return;
                }

                const rows = rosterGrades.map((row) => {
                    const isSelf = Boolean(currentUser.npm && currentUser.npm === row.npm);
                    const scoreInput = el("input", {
                        type: "text",
                        inputmode: "decimal",
                        className: "grade-input",
                        value: row.score === null ? "" : String(row.score),
                        placeholder: "null",
                        disabled: isSelf,
                    });
                    const saveBtn = el("button", {
                        type: "button",
                        className: "portal-btn portal-btn-primary portal-btn-sm",
                        disabled: isSelf,
                        onclick: async () => {
                            const rawVal = scoreInput.value.trim();
                            const scoreVal = rawVal === "" ? null : rawVal;
                            try {
                                await apiFetch(`/api/academic/quizzes/${quiz.id}/grades/${encodeURIComponent(row.npm)}`, {
                                    method: "PUT",
                                    body: { score: scoreVal, expected_version: row.version },
                                });
                                showBanner(statusBox, `Nilai ${row.name} (${row.npm}) disimpan.`, "success");
                                await openGradingPanel(quiz);
                            } catch (err) {
                                showBanner(statusBox, err.message, "error");
                                if (err.status === 409) await openGradingPanel(quiz);
                            }
                        },
                    }, "Simpan");

                    const histBtn = el("button", {
                        type: "button",
                        className: "portal-btn portal-btn-ghost portal-btn-sm",
                        onclick: () => loadGradeHistory(quiz.id, row.npm, row.name),
                    }, "Riwayat");

                    const gradeControl = el("div", { className: "inline-actions" },
                        scoreInput,
                        saveBtn,
                        histBtn,
                        isSelf ? el("span", { className: "muted-text" }, "(Akun sendiri)") : null
                    );

                    const existingScan = scanByNpm.get(row.npm);
                    let scanControl;
                    if (existingScan) {
                        scanControl = el("div", { className: "inline-actions" },
                            makeDownloadLinks(existingScan),
                            el("button", {
                                type: "button",
                                className: "portal-btn portal-btn-danger portal-btn-sm",
                                onclick: async () => {
                                    if (!confirm(`Hapus scan jawaban ${row.npm}?`)) return;
                                    try {
                                        await apiFetch(`/api/resources/${existingScan.id}`, { method: "DELETE" });
                                        showBanner(statusBox, `Scan ${row.npm} dihapus.`, "success");
                                        await openGradingPanel(quiz);
                                    } catch (err) {
                                        showBanner(statusBox, err.message, "error");
                                    }
                                },
                            }, "Hapus")
                        );
                    } else {
                        const fileInput = el("input", {
                            type: "file",
                            accept: ".pdf,.png,.jpg,.jpeg",
                            className: "compact-file-input",
                        });
                        const uploadBtn = el("button", {
                            type: "button",
                            className: "portal-btn portal-btn-secondary portal-btn-sm",
                            onclick: async () => {
                                const file = fileInput.files[0];
                                if (!file) {
                                    showBanner(statusBox, "Pilih file scan (.pdf/.png/.jpg) terlebih dahulu.", "error");
                                    return;
                                }
                                try {
                                    const qs = new URLSearchParams({ npm: row.npm, filename: file.name });
                                    await uploadRawFile(`/api/resources/quizzes/${quiz.id}/scans?${qs.toString()}`, file);
                                    showBanner(statusBox, `Scan jawaban ${row.npm} berhasil diunggah.`, "success");
                                    await openGradingPanel(quiz);
                                } catch (err) {
                                    showBanner(statusBox, err.message, "error");
                                }
                            },
                        }, "Unggah Scan");
                        scanControl = el("div", { className: "inline-actions" }, fileInput, uploadBtn);
                    }

                    return [row.npm, row.name, `v${row.version}`, gradeControl, scanControl];
                });

                wrap.replaceChildren(createTable(["NPM", "Nama", "Versi", "Nilai", "Scan Jawaban"], rows));
            } catch (error) {
                showBanner(statusBox, error.message, "error");
            }
        }

        async function loadGradeHistory(quizId, npm, studentName) {
            const panel = document.getElementById("grade-history-panel");
            const title = document.getElementById("grade-history-title");
            const wrap = document.getElementById("grade-history-wrap");
            panel.hidden = false;
            title.textContent = `Riwayat Nilai: ${studentName} (${npm})`;
            try {
                const res = await apiFetch(`/api/academic/quizzes/${quizId}/grades/${encodeURIComponent(npm)}/history`);
                const items = res.data || [];
                if (!items.length) {
                    wrap.replaceChildren(el("p", { className: "muted-text" }, "Belum ada riwayat perubahan nilai."));
                    return;
                }
                const rows = items.map((h) => [
                    `v${h.version}`,
                    h.old_score === null ? "null" : String(h.old_score),
                    h.new_score === null ? "null" : String(h.new_score),
                    h.changed_by,
                    h.was_published ? "Ya" : "Tidak",
                    formatDate(h.changed_at),
                ]);
                wrap.replaceChildren(createTable(["Versi", "Nilai Lama", "Nilai Baru", "Diubah Oleh", "Saat Publik", "Waktu"], rows));
            } catch (error) {
                showBanner(statusBox, error.message, "error");
            }
        }

        document.getElementById("close-history-btn").addEventListener("click", () => {
            document.getElementById("grade-history-panel").hidden = true;
        });

        const quizCreateForm = document.getElementById("quiz-create-form");
        quizCreateForm.addEventListener("submit", async (event) => {
            event.preventDefault();
            const title = document.getElementById("quiz-title").value.trim();
            const maxScore = document.getElementById("quiz-max-score").value.trim();
            try {
                const res = await apiFetch(`/api/academic/classes/${classId}/quizzes`, {
                    method: "POST",
                    body: { title, max_score: maxScore },
                });
                selectedQuizId = res.data.id;
                quizCreateForm.reset();
                document.getElementById("quiz-max-score").value = "100";
                showBanner(statusBox, `Kuis "${title}" berhasil dibuat.`, "success");
                await loadQuizzesSection();
            } catch (error) {
                showBanner(statusBox, error.message, "error");
            }
        });

        /* --- Tab Roster & Pengaturan --- */
        async function loadManageSection() {
            if (!classDetail.can_manage) return;
            const isAdmin = currentUser.role === "admin";
            document.getElementById("class-registration-card").hidden = !isAdmin;
            document.getElementById("admin-roster-tools").hidden = !isAdmin;
            document.getElementById("admin-asdos-tools").hidden = !isAdmin;

            if (isAdmin) {
                const regDesc = document.getElementById("class-registration-desc");
                const regBtn = document.getElementById("toggle-registration-btn");
                regDesc.textContent = classDetail.registration_open
                    ? "Saat ini pendaftaran kelas TERBUKA bagi mahasiswa & calon ASDOS."
                    : "Saat ini pendaftaran kelas TERTUTUP.";
                regBtn.textContent = classDetail.registration_open ? "Tutup Pendaftaran" : "Buka Pendaftaran";
            }

            try {
                const rosterRes = await apiFetch(`/api/academic/classes/${classId}/students`);
                const students = rosterRes.data || [];
                const rosterWrap = document.getElementById("roster-table-wrap");
                if (!students.length) {
                    rosterWrap.replaceChildren(el("p", { className: "muted-text" }, "Belum ada mahasiswa aktif terdaftar di kelas ini."));
                } else {
                    const headers = isAdmin ? ["NPM", "Nama", "Aksi"] : ["NPM", "Nama"];
                    const rows = students.map((s) => {
                        const base = [s.npm, s.name];
                        if (isAdmin) {
                            base.push(el("button", {
                                type: "button",
                                className: "portal-btn portal-btn-danger portal-btn-sm",
                                onclick: async () => {
                                    if (!confirm(`Nonaktifkan ${s.name} (${s.npm}) dari kelas ini?`)) return;
                                    try {
                                        await apiFetch(`/api/academic/classes/${classId}/students/${encodeURIComponent(s.npm)}`, { method: "DELETE" });
                                        showBanner(statusBox, `Mahasiswa ${s.npm} dinonaktifkan dari kelas.`, "success");
                                        await loadManageSection();
                                    } catch (err) {
                                        showBanner(statusBox, err.message, "error");
                                    }
                                },
                            }, "Keluarkan"));
                        }
                        return base;
                    });
                    rosterWrap.replaceChildren(createTable(headers, rows));
                }

                if (isAdmin) {
                    await loadClassAsdos();
                }
            } catch (error) {
                showBanner(statusBox, error.message, "error");
            }
        }

        async function loadClassAsdos() {
            const box = document.getElementById("class-asdos-list");
            const res = await apiFetch(`/api/academic/classes/${classId}/asdos`);
            const list = res.data || [];
            if (!list.length) {
                box.replaceChildren(el("p", { className: "muted-text" }, "Belum ada ASDOS yang ditugaskan di kelas ini."));
                return;
            }
            const rows = list.map((a) => [
                a.username,
                a.name,
                el("button", {
                    type: "button",
                    className: "portal-btn portal-btn-danger portal-btn-sm",
                    onclick: async () => {
                        if (!confirm(`Cabut penugasan ASDOS ${a.username}?`)) return;
                        try {
                            await apiFetch(`/api/academic/classes/${classId}/asdos/${encodeURIComponent(a.username)}`, { method: "DELETE" });
                            showBanner(statusBox, `Penugasan ASDOS ${a.username} dicabut.`, "success");
                            await loadClassAsdos();
                        } catch (err) {
                            showBanner(statusBox, err.message, "error");
                        }
                    },
                }, "Cabut"),
            ]);
            box.replaceChildren(createTable(["Username SSO", "Nama", "Aksi"], rows));
        }

        document.getElementById("toggle-registration-btn").addEventListener("click", async () => {
            try {
                await apiFetch(`/api/academic/classes/${classId}/registration`, {
                    method: "PUT",
                    body: { open: !classDetail.registration_open },
                });
                await loadClassDetail();
                await loadManageSection();
                showBanner(statusBox, "Status pendaftaran kelas diperbarui.", "success");
            } catch (error) {
                showBanner(statusBox, error.message, "error");
            }
        });

        const addStudentForm = document.getElementById("add-student-form");
        addStudentForm.addEventListener("submit", async (event) => {
            event.preventDefault();
            const npm = document.getElementById("student-npm").value.trim();
            const name = document.getElementById("student-name").value.trim();
            try {
                await apiFetch(`/api/academic/classes/${classId}/students/${encodeURIComponent(npm)}`, {
                    method: "PUT",
                    body: { npm, name },
                });
                addStudentForm.reset();
                showBanner(statusBox, `Mahasiswa ${name} (${npm}) berhasil disimpan.`, "success");
                await loadManageSection();
            } catch (error) {
                showBanner(statusBox, error.message, "error");
            }
        });

        const importRosterForm = document.getElementById("import-roster-form");
        importRosterForm.addEventListener("submit", async (event) => {
            event.preventDefault();
            const file = document.getElementById("roster-file").files[0];
            if (!file) {
                showBanner(statusBox, "Pilih file CSV atau XLSX terlebih dahulu.", "error");
                return;
            }
            try {
                const qs = new URLSearchParams({ filename: file.name });
                const res = await uploadRawFile(`/api/academic/classes/${classId}/students/import?${qs.toString()}`, file);
                importRosterForm.reset();
                showBanner(statusBox, `Impor berhasil: ${res.imported} mahasiswa diproses.`, "success");
                await loadManageSection();
            } catch (error) {
                showBanner(statusBox, error.message, "error");
            }
        });

        document.getElementById("user-search-form").addEventListener("submit", async (event) => {
            event.preventDefault();
            const q = document.getElementById("user-search-query").value.trim();
            const resultsBox = document.getElementById("user-search-results");
            try {
                const qs = new URLSearchParams({ q });
                const res = await apiFetch(`/api/academic/users?${qs.toString()}`);
                const users = res.data || [];
                if (!users.length) {
                    resultsBox.replaceChildren(el("p", { className: "muted-text" }, "Tidak ada pengguna yang cocok."));
                    return;
                }
                const rows = users.map((u) => [
                    u.username,
                    u.name,
                    u.npm || "-",
                    u.sso_role || "-",
                    el("button", {
                        type: "button",
                        className: "portal-btn portal-btn-secondary portal-btn-sm",
                        onclick: () => {
                            document.getElementById("assign-asdos-username").value = u.username;
                        },
                    }, "Pilih"),
                ]);
                resultsBox.replaceChildren(createTable(["Username", "Nama", "NPM", "Role SSO", "Aksi"], rows));
            } catch (error) {
                showBanner(statusBox, error.message, "error");
            }
        });

        const assignAsdosForm = document.getElementById("assign-asdos-form");
        assignAsdosForm.addEventListener("submit", async (event) => {
            event.preventDefault();
            const username = document.getElementById("assign-asdos-username").value.trim();
            try {
                await apiFetch(`/api/academic/classes/${classId}/asdos/${encodeURIComponent(username)}`, { method: "PUT" });
                assignAsdosForm.reset();
                showBanner(statusBox, `ASDOS ${username} berhasil ditugaskan ke kelas ini.`, "success");
                await loadClassAsdos();
            } catch (error) {
                showBanner(statusBox, error.message, "error");
            }
        });

        try {
            await loadSemestersLookup();
            await loadClassDetail();
            switchTab(activeTab);
            if (activeTab === "kuis") await loadQuizzesSection();
            else if (activeTab === "kelola" && classDetail.can_manage) await loadManageSection();
            else await loadMaterials();
        } catch (error) {
            headerBox.replaceChildren(el("p", { className: "muted-text" }, "Kelas tidak dapat diakses."));
            showBanner(statusBox, error.message, "error");
        }
    }

    /* =====================================================
       3. ENROLLMENT & ADMIN PANEL (enrollment.html)
    ===================================================== */
    async function initEnrollmentPage() {
        const statusBox = document.getElementById("portal-status");
        const grid = document.getElementById("enrollment-grid");
        const emptyBox = document.getElementById("enrollment-empty");
        const filterProgram = document.getElementById("filter-program");
        const filterSemester = document.getElementById("filter-semester");
        const filterQuery = document.getElementById("filter-query");

        const session = await getSession();
        const isAdmin = session.user.role === "admin";

        let programs = [];
        let semesters = [];

        async function loadFiltersAndMetadata() {
            const [progRes, semRes] = await Promise.all([
                apiFetch("/api/academic/programs"),
                apiFetch("/api/academic/semesters"),
            ]);
            programs = progRes.data || [];
            semesters = semRes.data || [];

            filterProgram.replaceChildren(el("option", { value: "" }, "Semua Program"));
            for (const p of programs) {
                filterProgram.append(el("option", { value: p.id }, `${p.id} — ${p.name}`));
            }

            filterSemester.replaceChildren(el("option", { value: "" }, "Semua Semester"));
            for (const s of semesters) {
                filterSemester.append(el("option", { value: String(s.id) }, formatSemester(s.start_year, s.term)));
            }

            if (isAdmin) {
                populateAdminSelectors();
            }
        }

        async function loadOpenClasses() {
            const params = new URLSearchParams();
            if (filterProgram.value) params.set("program_id", filterProgram.value);
            if (filterSemester.value) params.set("semester_id", filterSemester.value);
            if (filterQuery.value.trim()) params.set("q", filterQuery.value.trim());

            const qs = params.toString();
            const res = await apiFetch("/api/academic/enrollment/classes" + (qs ? `?${qs}` : ""));
            const classes = res.data || [];
            grid.replaceChildren();

            if (!classes.length) {
                emptyBox.hidden = false;
                emptyBox.replaceChildren(el("p", null, "Tidak ada kelas dengan pendaftaran terbuka yang sesuai filter."));
                return;
            }
            emptyBox.hidden = true;

            classes.forEach((cls, idx) => {
                const color = COLORS[idx % COLORS.length];
                const studentMap = {
                    enrolled: ["Terdaftar", "success"],
                    available: ["Tersedia", "info"],
                    removed: ["Dinonaktifkan", "danger"],
                    unavailable: ["Butuh NPM SSO", "neutral"],
                };
                const asdosMap = {
                    none: null,
                    pending: ["Asdos: Pending", "warning"],
                    approved: ["Asdos: Disetujui", "success"],
                    rejected: ["Asdos: Ditolak", "danger"],
                    revoked: ["Asdos: Dicabut", "danger"],
                };
                const [stLabel, stVar] = studentMap[cls.student_status] || [cls.student_status, "neutral"];
                const badges = el("div", { className: "badge-group" }, statusBadge(stLabel, stVar));
                if (asdosMap[cls.asdos_status]) {
                    badges.append(statusBadge(asdosMap[cls.asdos_status][0], asdosMap[cls.asdos_status][1]));
                }

                const actions = el("div", { className: "inline-actions enroll-actions" });
                if (cls.student_status === "available") {
                    actions.append(el("button", {
                        type: "button",
                        className: "portal-btn portal-btn-primary portal-btn-sm",
                        onclick: async () => {
                            try {
                                await apiFetch(`/api/academic/classes/${cls.id}/enrollment`, { method: "PUT" });
                                showBanner(statusBox, `Berhasil mendaftar ke ${cls.course_name} (${cls.label}).`, "success");
                                await loadOpenClasses();
                                if (isAdmin) await loadAdminClasses();
                            } catch (err) {
                                showBanner(statusBox, err.message, "error");
                            }
                        },
                    }, "Daftar Mahasiswa"));
                }
                if (cls.asdos_status === "none" && cls.student_status !== "unavailable") {
                    actions.append(el("button", {
                        type: "button",
                        className: "portal-btn portal-btn-secondary portal-btn-sm",
                        onclick: async () => {
                            try {
                                await apiFetch(`/api/academic/classes/${cls.id}/asdos-application`, { method: "PUT" });
                                showBanner(statusBox, `Pengajuan ASDOS untuk ${cls.course_name} (${cls.label}) dikirim.`, "success");
                                await Promise.all([loadOpenClasses(), loadMyApplications()]);
                                if (isAdmin) await loadAdminApplications();
                            } catch (err) {
                                showBanner(statusBox, err.message, "error");
                            }
                        },
                    }, "Ajukan ASDOS"));
                }
                if (cls.student_status === "enrolled" || cls.asdos_status === "approved") {
                    actions.append(el("a", {
                        href: `/kelas.html?id=${encodeURIComponent(cls.id)}`,
                        className: "portal-btn portal-btn-ghost portal-btn-sm",
                    }, "Buka Kelas →"));
                }

                const card = el("article", { className: "subject-card enrollment-item-card" },
                    el("div", { className: "card-top-row" },
                        el("div", { className: `subject-icon ${color}` }, iconCode(cls.course_code, cls.course_name)),
                        badges
                    ),
                    el("h3", null, cls.course_name),
                    el("p", null, `${cls.course_code} · Kelas ${cls.label} · ${cls.program_name} (${cls.program_id}) · ${formatSemester(cls.start_year, cls.term)}`),
                    actions
                );
                grid.append(card);
            });
        }

        async function loadMyApplications() {
            const wrap = document.getElementById("my-applications-wrap");
            const res = await apiFetch("/api/academic/me/asdos-applications");
            const apps = res.data || [];
            if (!apps.length) {
                wrap.replaceChildren(el("p", { className: "muted-text" }, "Kamu belum memiliki riwayat pengajuan ASDOS."));
                return;
            }
            const variantMap = { pending: "warning", approved: "success", rejected: "danger", revoked: "danger" };
            const rows = apps.map((a) => [
                `Kelas #${a.class_id}`,
                statusBadge(a.status, variantMap[a.status] || "neutral"),
                formatDate(a.submitted_at),
                a.reviewed_by || "-",
                a.reviewed_at ? formatDate(a.reviewed_at) : "-",
            ]);
            wrap.replaceChildren(createTable(["Kelas", "Status", "Diajukan", "Peninjau", "Waktu Tinjau"], rows));
        }

        /* --- Admin Panel --- */
        function populateAdminSelectors() {
            const classProg = document.getElementById("class-program");
            const classSem = document.getElementById("class-semester");
            const semList = document.getElementById("semesters-list-wrap");

            classProg.replaceChildren();
            for (const p of programs) {
                classProg.append(el("option", { value: p.id }, `${p.id} — ${p.name}`));
            }

            classSem.replaceChildren();
            for (const s of semesters) {
                classSem.append(el("option", { value: String(s.id) }, formatSemester(s.start_year, s.term)));
            }

            if (!semesters.length) {
                semList.replaceChildren(el("p", { className: "muted-text" }, "Belum ada semester."));
            } else {
                const ul = el("ul", { className: "compact-list" });
                for (const s of semesters) {
                    ul.append(el("li", null, `#${s.id} · ${formatSemester(s.start_year, s.term)}`));
                }
                semList.replaceChildren(ul);
            }
        }

        async function loadCoursesForSelectedProgram() {
            const progId = document.getElementById("class-program").value;
            const courseSelect = document.getElementById("class-course");
            if (!progId) return;
            const res = await apiFetch(`/api/academic/courses?program_id=${encodeURIComponent(progId)}`);
            const courses = res.data || [];
            courseSelect.replaceChildren();
            for (const c of courses) {
                courseSelect.append(el("option", { value: c.code }, `${c.code} — ${c.name}`));
            }
        }

        async function loadAdminApplications() {
            const status = document.getElementById("admin-app-status").value;
            const wrap = document.getElementById("admin-applications-wrap");
            const res = await apiFetch(`/api/academic/asdos-applications?status=${encodeURIComponent(status)}`);
            const apps = res.data || [];
            if (!apps.length) {
                wrap.replaceChildren(el("p", { className: "muted-text" }, `Tidak ada pengajuan dengan status "${status}".`));
                return;
            }
            const rows = apps.map((a) => {
                const actionCell = a.status === "pending"
                    ? el("div", { className: "inline-actions" },
                        el("button", {
                            type: "button",
                            className: "portal-btn portal-btn-primary portal-btn-sm",
                            onclick: () => reviewApplication(a.id, "approved"),
                        }, "Setujui"),
                        el("button", {
                            type: "button",
                            className: "portal-btn portal-btn-danger portal-btn-sm",
                            onclick: () => reviewApplication(a.id, "rejected"),
                        }, "Tolak")
                    )
                    : statusBadge(a.status, a.status === "approved" ? "success" : "danger");

                return [
                    `${a.name} (${a.username})`,
                    a.npm || "-",
                    `${a.course_code} · Kelas ${a.label} (${a.program_id})`,
                    formatDate(a.submitted_at),
                    actionCell,
                ];
            });
            wrap.replaceChildren(createTable(["Pendaftar", "NPM", "Kelas", "Diajukan", "Keputusan"], rows));
        }

        async function reviewApplication(appId, decision) {
            try {
                await apiFetch(`/api/academic/asdos-applications/${appId}`, {
                    method: "PUT",
                    body: { status: decision },
                });
                showBanner(statusBox, `Pengajuan ASDOS #${appId} (${decision}) diproses.`, "success");
                await Promise.all([loadAdminApplications(), loadOpenClasses(), loadMyApplications()]);
            } catch (error) {
                showBanner(statusBox, error.message, "error");
            }
        }

        async function loadAdminClasses() {
            const wrap = document.getElementById("admin-classes-wrap");
            const res = await apiFetch("/api/academic/classes");
            const classes = res.data || [];
            if (!classes.length) {
                wrap.replaceChildren(el("p", { className: "muted-text" }, "Belum ada kelas yang dibuat."));
                return;
            }
            const rows = classes.map((cls) => [
                `${cls.course_code} — ${cls.course_name}`,
                `${cls.program_id} · ${cls.label}`,
                formatSemester(cls.start_year, cls.term),
                cls.registration_open ? statusBadge("Terbuka", "success") : statusBadge("Tertutup", "neutral"),
                el("div", { className: "inline-actions" },
                    el("button", {
                        type: "button",
                        className: "portal-btn portal-btn-secondary portal-btn-sm",
                        onclick: async () => {
                            try {
                                await apiFetch(`/api/academic/classes/${cls.id}/registration`, {
                                    method: "PUT",
                                    body: { open: !cls.registration_open },
                                });
                                showBanner(statusBox, `Pendaftaran kelas ${cls.course_code} (${cls.label}) diperbarui.`, "success");
                                await Promise.all([loadAdminClasses(), loadOpenClasses()]);
                            } catch (err) {
                                showBanner(statusBox, err.message, "error");
                            }
                        },
                    }, cls.registration_open ? "Tutup Pendaftaran" : "Buka Pendaftaran"),
                    el("a", {
                        href: `/kelas.html?id=${encodeURIComponent(cls.id)}&tab=kelola`,
                        className: "portal-btn portal-btn-primary portal-btn-sm",
                    }, "Kelola →")
                ),
            ]);
            wrap.replaceChildren(createTable(["Mata Kuliah", "Prodi & Kelas", "Semester", "Pendaftaran", "Aksi"], rows));
        }

        document.getElementById("enrollment-filter-form").addEventListener("submit", async (event) => {
            event.preventDefault();
            try {
                await loadOpenClasses();
            } catch (error) {
                showBanner(statusBox, error.message, "error");
            }
        });

        if (isAdmin) {
            document.getElementById("admin-academic-panel").hidden = false;
            document.getElementById("class-program").addEventListener("change", () => {
                loadCoursesForSelectedProgram().catch((e) => showBanner(statusBox, e.message, "error"));
            });
            document.getElementById("admin-app-status").addEventListener("change", () => {
                loadAdminApplications().catch((e) => showBanner(statusBox, e.message, "error"));
            });
            document.getElementById("create-semester-form").addEventListener("submit", async (event) => {
                event.preventDefault();
                const startYear = Number(document.getElementById("semester-year").value);
                const term = document.getElementById("semester-term").value;
                try {
                    await apiFetch("/api/academic/semesters", {
                        method: "POST",
                        body: { start_year: startYear, term },
                    });
                    showBanner(statusBox, `Semester ${formatSemester(startYear, term)} berhasil dibuat.`, "success");
                    await loadFiltersAndMetadata();
                } catch (error) {
                    showBanner(statusBox, error.message, "error");
                }
            });
            document.getElementById("create-class-form").addEventListener("submit", async (event) => {
                event.preventDefault();
                const payload = {
                    program_id: document.getElementById("class-program").value,
                    semester_id: Number(document.getElementById("class-semester").value),
                    course_code: document.getElementById("class-course").value,
                    label: document.getElementById("class-label").value.trim(),
                    registration_open: document.getElementById("class-reg-open").checked,
                };
                try {
                    await apiFetch("/api/academic/classes", { method: "POST", body: payload });
                    document.getElementById("class-label").value = "";
                    showBanner(statusBox, `Kelas ${payload.course_code} (${payload.label}) berhasil dibuat.`, "success");
                    await Promise.all([loadAdminClasses(), loadOpenClasses()]);
                } catch (error) {
                    showBanner(statusBox, error.message, "error");
                }
            });
        }

        try {
            await loadFiltersAndMetadata();
            await Promise.all([loadOpenClasses(), loadMyApplications()]);
            if (isAdmin) {
                await Promise.all([
                    loadCoursesForSelectedProgram(),
                    loadAdminApplications(),
                    loadAdminClasses(),
                ]);
            }
        } catch (error) {
            showBanner(statusBox, error.message, "error");
        }
    }

    document.addEventListener("DOMContentLoaded", () => {
        const page = document.body.dataset.page;
        if (page === "materi" || page === "kuis") {
            initClassListPage(page);
        } else if (page === "kelas") {
            initKelasPage();
        } else if (page === "enrollment") {
            initEnrollmentPage();
        }
    });
})();
