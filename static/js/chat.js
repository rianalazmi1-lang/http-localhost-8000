const chatMessages = document.getElementById("chatMessages");
const chatForm = document.getElementById("chatForm");
const questionInput = document.getElementById("questionInput");
const sendBtn = document.getElementById("sendBtn");
const faqList = document.getElementById("faqList");
const namaPenanya = document.getElementById("namaPenanya");
const kanalPertanyaan = document.getElementById("kanalPertanyaan");
const verifiedBadge = document.getElementById("verifiedBadge");
const disclaimerBox = document.getElementById("disclaimerBox");

const sessionId = crypto.randomUUID ? crypto.randomUUID() : String(Date.now());
const history = [];

if (window.innerWidth <= 768) {
  kanalPertanyaan.value = "Mobile Web";
}

function appendMessage(role, text, meta = null) {
  const div = document.createElement("div");
  div.className = `msg ${role === "user" ? "msg-user" : "msg-bot"}`;
  div.textContent = text;

  if (meta && role === "assistant") {
    const metaDiv = document.createElement("div");
    metaDiv.className = "msg-meta";

    const catSpan = document.createElement("span");
    catSpan.className = "meta-pill";
    catSpan.textContent = `Kategori: ${meta.category}`;
    metaDiv.appendChild(catSpan);

    if (meta.opd_tujuan) {
      const opdDiv = document.createElement("div");
      opdDiv.style.marginTop = "6px";
      opdDiv.textContent = `OPD Terkait: ${meta.opd_tujuan}`;
      metaDiv.appendChild(opdDiv);
    }

    if (meta.citations && meta.citations.length > 0) {
      meta.citations.forEach((c) => {
        const badge = document.createElement("div");
        badge.className = "citation-badge";
        badge.textContent = `Sumber: ${c.nama_peraturan} | No. ${c.nomor} Thn ${c.tahun} | ${c.pasal_ayat} | Status: ${c.status_keberlakuan}`;
        metaDiv.appendChild(badge);
      });
    }

    div.appendChild(metaDiv);
  }

  chatMessages.appendChild(div);
  chatMessages.scrollTop = chatMessages.scrollHeight;
}

async function loadPublicInfo() {
  try {
    const res = await fetch("/api/public/info");
    if (!res.ok) return;
    const data = await res.json();

    verifiedBadge.textContent = `${data.verified_documents_count} Dokumen Resmi Terverifikasi`;
    if (data.disclaimer) {
      disclaimerBox.innerHTML = `<strong>Perhatian:</strong> ${data.disclaimer}`;
    }
    if (data.logo_pemkab) document.getElementById("logoPemkab").src = data.logo_pemkab;
    if (data.logo_dinkes) document.getElementById("logoDinkes").src = data.logo_dinkes;

    faqList.innerHTML = "";
    (data.faqs || []).forEach((q) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "faq-btn";
      btn.textContent = q;
      btn.addEventListener("click", () => {
        questionInput.value = q;
        chatForm.dispatchEvent(new Event("submit"));
      });
      faqList.appendChild(btn);
    });
  } catch (err) {
    verifiedBadge.textContent = "Terhubung";
  }
}

chatForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const question = questionInput.value.trim();
  if (!question) return;

  appendMessage("user", question);
  questionInput.value = "";
  sendBtn.disabled = true;
  sendBtn.textContent = "Memproses...";

  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question,
        session_id: sessionId,
        nama_penanya: namaPenanya.value.trim(),
        kanal_pertanyaan: kanalPertanyaan.value,
        history: history.slice(-6),
      }),
    });

    const data = await res.json();
    if (!res.ok) {
      appendMessage("assistant", data.detail || "Terjadi kesalahan saat memproses pertanyaan.");
      return;
    }

    history.push({ role: "user", content: question });
    history.push({ role: "assistant", content: data.answer });

    appendMessage("assistant", data.answer, data);
  } catch (err) {
    appendMessage("assistant", "Gagal terhubung ke server. Silakan coba kembali.");
  } finally {
    sendBtn.disabled = false;
    sendBtn.textContent = "Kirim";
    questionInput.focus();
  }
});

loadPublicInfo();
