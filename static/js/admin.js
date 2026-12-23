const TOKEN_KEY = "sobat_dinkes_admin_token";

const loginSection = document.getElementById("loginSection");
const dashboardSection = document.getElementById("dashboardSection");
const logoutBtn = document.getElementById("logoutBtn");
const loginForm = document.getElementById("loginForm");
const loginError = document.getElementById("loginError");

function getToken() {
  return localStorage.getItem(TOKEN_KEY) || "";
}

async function apiFetch(url, options = {}) {
  const headers = options.headers || {};
  const token = getToken();
  if (token) headers["Authorization"] = `Bearer ${token}`;
  const res = await fetch(url, { ...options, headers });
  if (res.status === 401) {
    localStorage.removeItem(TOKEN_KEY);
    showLogin();
    throw new Error("Sesi berakhir, silakan login ulang.");
  }
  return res;
}

function showLogin() {
  loginSection.classList.remove("hidden");
  dashboardSection.classList.add("hidden");
  logoutBtn.classList.add("hidden");
}

function showDashboard() {
  loginSection.classList.add("hidden");
  dashboardSection.classList.remove("hidden");
  logoutBtn.classList.remove("hidden");
  loadAllDashboardData();
}

logoutBtn.addEventListener("click", () => {
  localStorage.removeItem(TOKEN_KEY);
  showLogin();
});

loginForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  loginError.textContent = "";
  const username = document.getElementById("loginUser").value.trim();
  const password = document.getElementById("loginPass").value;
  try {
    const res = await fetch("/api/admin/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
    const data = await res.json();
    if (!res.ok) {
      loginError.textContent = data.detail || "Login gagal.";
      return;
    }
    localStorage.setItem(TOKEN_KEY, data.access_token);
    showDashboard();
  } catch (err) {
    loginError.textContent = "Gagal menghubungi server.";
  }
});

// Tabs
document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-pane").forEach((p) => p.classList.add("hidden"));
    btn.classList.add("active");
    document.getElementById(btn.dataset.tab).classList.remove("hidden");
  });
});

function renderBarSvg(containerId, items, labelKey, valueKey) {
  const el = document.getElementById(containerId);
  if (!items || items.length === 0) {
    el.innerHTML = `<div style="color:var(--muted); font-size:0.86rem;">Belum ada data untuk ditampilkan.</div>`;
    return;
  }
  const maxVal = Math.max(...items.map((i) => i[valueKey]), 1);
  el.innerHTML = items
    .map((item) => {
      const pct = Math.round((item[valueKey] / maxVal) * 100);
      return `
        <div style="margin-bottom:9px;">
          <div style="display:flex; justify-content:space-between; font-size:0.82rem; margin-bottom:3px;">
            <span>${escapeHtml(String(item[labelKey]))}</span>
            <strong>${item[valueKey]}</strong>
          </div>
          <div style="background:#e8f1fa; border-radius:6px; height:10px; overflow:hidden;">
            <div style="width:${pct}%; background:var(--primary); height:100%;"></div>
          </div>
        </div>
      `;
    })
    .join("");
}

function escapeHtml(str) {
  return str
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

async function loadDashboardStats() {
  const res = await apiFetch("/api/admin/dashboard");
  const data = await res.json();
  const s = data.summary;

  const kpis = [
    { label: "Total Pertanyaan Masuk", val: s.total_pertanyaan },
    { label: "Pertanyaan Hari Ini", val: s.pertanyaan_hari_ini },
    { label: "Pertanyaan Bulan Ini", val: s.pertanyaan_bulan_ini },
    { label: "Belum Terjawab", val: s.belum_terjawab },
    { label: "Perlu Verifikasi", val: s.perlu_verifikasi },
    { label: "Perlu Diteruskan ke OPD", val: s.perlu_diteruskan_opd },
    { label: "Regulasi Terverifikasi Aktif", val: `${s.regulasi_terverifikasi_aktif} / ${s.total_regulasi}` },
  ];

  document.getElementById("kpiGrid").innerHTML = kpis
    .map((k) => `<div class="kpi-card"><div class="label">${k.label}</div><div class="val">${k.val}</div></div>`)
    .join("");

  renderBarSvg("trendChart", data.trend, "tanggal", "jumlah");
  renderBarSvg("categoryChart", data.by_category, "kategori", "jumlah");
}

function buildFilterQuery() {
  const params = new URLSearchParams();
  const search = document.getElementById("fSearch").value.trim();
  const df = document.getElementById("fDateFrom").value;
  const dt = document.getElementById("fDateTo").value;
  const kat = document.getElementById("fKategori").value;
  const st = document.getElementById("fStatus").value;
  const kan = document.getElementById("fKanal").value;
  const sp = document.getElementById("fSpecial").value;

  if (search) params.set("search", search);
  if (df) params.set("date_from", df);
  if (dt) params.set("date_to", dt);
  if (kat) params.set("kategori", kat);
  if (st) params.set("status_verifikasi", st);
  if (kan) params.set("kanal", kan);
  if (sp === "unanswered") params.set("belum_terjawab", "1");
  if (sp === "followup") params.set("perlu_tindak_lanjut", "1");
  return params.toString();
}

async function loadQuestions() {
  const qs = buildFilterQuery();
  const res = await apiFetch(`/api/admin/questions${qs ? "?" + qs : ""}`);
  const data = await res.json();
  const tbody = document.getElementById("questionsBody");

  if (!data.items.length) {
    tbody.innerHTML = `<tr><td colspan="6" style="text-align:center; color:var(--muted);">Belum ada pertanyaan sesuai filter.</td></tr>`;
    return;
  }

  tbody.innerHTML = data.items
    .map((q) => {
      const badgeClass = q.status_verifikasi.includes("Terverifikasi") ? "badge-ok" : "badge-warn";
      return `
        <tr>
          <td><strong>${escapeHtml(q.question_uid)}</strong><br><small>${q.tanggal} ${q.waktu}</small><br><small>${escapeHtml(q.nama_penanya || "Anonim")}</small></td>
          <td><span class="meta-pill">${escapeHtml(q.kategori_pertanyaan)}</span><br><small>Kanal: ${escapeHtml(q.kanal_pertanyaan)}</small></td>
          <td style="max-width:230px;">${escapeHtml(q.isi_pertanyaan)}</td>
          <td style="max-width:300px;">
            <div>${escapeHtml(q.jawaban_chatbot.slice(0, 180))}${q.jawaban_chatbot.length > 180 ? "..." : ""}</div>
            ${q.dasar_hukum ? `<small style="color:var(--primary);">Dasar: ${escapeHtml(q.dasar_hukum.slice(0, 130))}</small>` : ""}
          </td>
          <td>
            <span class="badge ${badgeClass}">${escapeHtml(q.status_verifikasi)}</span><br>
            <small>Tindak lanjut: <strong>${q.perlu_tindak_lanjut ? "Ya" : "Tidak"}</strong></small><br>
            <small>${escapeHtml(q.perangkat_daerah_tujuan || "-")}</small>
          </td>
          <td>
            <button type="button" class="btn btn-secondary btn-sm" onclick='openEditQuestion(${JSON.stringify(q).replace(/'/g, "&#39;")})'>Verifikasi</button>
          </td>
        </tr>
      `;
    })
    .join("");
}

window.openEditQuestion = function (q) {
  document.getElementById("eqId").value = q.id;
  document.getElementById("eqStatus").value = q.status_verifikasi;
  document.getElementById("eqFollowup").value = String(q.perlu_tindak_lanjut);
  document.getElementById("eqOpd").value = q.perangkat_daerah_tujuan || "";
  document.getElementById("eqVerifier").value = q.petugas_verifikator || "";
  document.getElementById("eqNotes").value = q.catatan || "";
  document.getElementById("editQuestionModal").classList.remove("hidden");
};

document.getElementById("closeEqModal").addEventListener("click", () => {
  document.getElementById("editQuestionModal").classList.add("hidden");
});

document.getElementById("editQuestionForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const id = document.getElementById("eqId").value;
  await apiFetch(`/api/admin/questions/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      status_verifikasi: document.getElementById("eqStatus").value,
      perlu_tindak_lanjut: Number(document.getElementById("eqFollowup").value),
      perangkat_daerah_tujuan: document.getElementById("eqOpd").value,
      petugas_verifikator: document.getElementById("eqVerifier").value,
      catatan: document.getElementById("eqNotes").value,
    }),
  });
  document.getElementById("editQuestionModal").classList.add("hidden");
  await loadAllDashboardData();
});

async function downloadExcel(filtered) {
  const qs = filtered ? buildFilterQuery() : "";
  const res = await apiFetch(`/api/admin/export-excel${qs ? "?" + qs : ""}`);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `Rekap_SOBAT_DINKES_${new Date().toISOString().slice(0, 10)}.xlsx`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

document.getElementById("exportFilteredBtn").addEventListener("click", () => downloadExcel(true));
document.getElementById("exportAllBtn").addEventListener("click", () => downloadExcel(false));
document.getElementById("applyFilterBtn").addEventListener("click", loadQuestions);

async function loadRegulations() {
  const res = await apiFetch("/api/admin/regulations");
  const data = await res.json();
  const tbody = document.getElementById("regulationsBody");

  tbody.innerHTML = data.items
    .map((r) => {
      const verifBadge = r.status_verifikasi === "Terverifikasi" ? "badge-ok" : "badge-warn";
      const statBadge = r.status_peraturan === "Berlaku" && r.is_active ? "badge-ok" : "badge-danger";
      return `
        <tr>
          <td><strong>${escapeHtml(r.nama_peraturan)}</strong><br><small>${escapeHtml(r.jenis_dokumen)} | ${escapeHtml(r.file_name)}</small></td>
          <td>No. ${escapeHtml(r.nomor_peraturan)}<br>Thn ${escapeHtml(r.tahun_peraturan)}</td>
          <td>${escapeHtml(r.perangkat_daerah)}<br><small>Berlaku: ${escapeHtml(r.tanggal_berlaku || "-")}</small></td>
          <td><span class="badge ${statBadge}">${escapeHtml(r.status_peraturan)} ${r.is_active ? "" : "(Nonaktif)"}</span></td>
          <td><span class="badge ${verifBadge}">${escapeHtml(r.status_verifikasi)}</span></td>
          <td>${r.chunk_count}</td>
          <td style="white-space:nowrap;">
            <button type="button" class="btn btn-secondary btn-sm" onclick="toggleVerifyReg(${r.id}, '${r.status_verifikasi === "Terverifikasi" ? "Belum Diverifikasi" : "Terverifikasi"}')">
              ${r.status_verifikasi === "Terverifikasi" ? "Batal Verif" : "Verifikasi"}
            </button>
            <button type="button" class="btn btn-secondary btn-sm" onclick="toggleActiveReg(${r.id}, ${r.is_active ? 0 : 1})">
              ${r.is_active ? "Nonaktifkan" : "Aktifkan"}
            </button>
          </td>
        </tr>
      `;
    })
    .join("");
}

window.toggleVerifyReg = async function (id, nextStatus) {
  await apiFetch(`/api/admin/regulations/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status_verifikasi: nextStatus }),
  });
  await loadAllDashboardData();
};

window.toggleActiveReg = async function (id, nextActive) {
  await apiFetch(`/api/admin/regulations/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      is_active: nextActive,
      status_peraturan: nextActive ? "Berlaku" : "Tidak Berlaku",
    }),
  });
  await loadAllDashboardData();
};

document.getElementById("uploadRegForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const msgEl = document.getElementById("uploadMsg");
  msgEl.textContent = "Mengunggah dan mengindeks dokumen...";
  const fd = new FormData(e.target);
  const res = await apiFetch("/api/admin/regulations", { method: "POST", body: fd });
  const data = await res.json();
  if (res.ok) {
    msgEl.textContent = `Berhasil: ${data.chunk_count} bagian teks diindeks.`;
    e.target.reset();
    await loadAllDashboardData();
  } else {
    msgEl.textContent = data.detail || "Gagal mengunggah dokumen.";
  }
});

document.getElementById("logoForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const res = await apiFetch("/api/admin/logo", { method: "POST", body: fd });
  const data = await res.json();
  if (res.ok) {
    document.getElementById("logoMsg").textContent = "Logo berhasil diperbarui!";
    if (data.target === "logo_pemkab") document.getElementById("adminLogoPemkab").src = data.url + "?t=" + Date.now();
    if (data.target === "logo_dinkes") document.getElementById("adminLogoDinkes").src = data.url + "?t=" + Date.now();
  }
});

document.getElementById("runRetentionBtn").addEventListener("click", async () => {
  const days = document.getElementById("retentionDays").value;
  const res = await apiFetch(`/api/admin/retention-cleanup?days=${days}`, { method: "POST" });
  const data = await res.json();
  document.getElementById("retentionMsg").textContent = `Pembersihan selesai: ${data.deleted_rows} riwayat > ${data.retention_days} hari dihapus.`;
  await loadAllDashboardData();
});

async function loadAuditLogs() {
  const res = await apiFetch("/api/admin/activity-logs?limit=50");
  const data = await res.json();
  document.getElementById("auditBody").innerHTML = data.items
    .map(
      (a) => `
      <tr>
        <td><small>${escapeHtml(a.created_at)}</small></td>
        <td>${escapeHtml(a.username)}</td>
        <td><strong>${escapeHtml(a.action)}</strong></td>
        <td>${escapeHtml(a.target_type)} #${escapeHtml(a.target_id)}</td>
        <td><small>${escapeHtml(a.detail)}</small></td>
      </tr>
    `
    )
    .join("");
}

async function populateCategories() {
  const res = await fetch("/api/public/info");
  const data = await res.json();
  const sel = document.getElementById("fKategori");
  sel.innerHTML = `<option value="">Semua Kategori</option>` +
    (data.categories || []).map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("");
  if (data.logo_pemkab) document.getElementById("adminLogoPemkab").src = data.logo_pemkab;
  if (data.logo_dinkes) document.getElementById("adminLogoDinkes").src = data.logo_dinkes;
}

async function loadAllDashboardData() {
  try {
    await Promise.all([loadDashboardStats(), loadQuestions(), loadRegulations(), loadAuditLogs()]);
  } catch (err) {
    console.error(err);
  }
}

populateCategories();
if (getToken()) {
  showDashboard();
} else {
  showLogin();
}
