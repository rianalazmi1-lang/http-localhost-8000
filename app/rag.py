"""Sistem RAG (Retrieval-Augmented Generation) berbasis dokumen resmi terverifikasi."""

import math
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
from docx import Document as DocxDocument
from pypdf import PdfReader

from app.config import (
    CATEGORY_OPD_MAP,
    FALLBACK_NOT_FOUND_MESSAGE,
    GEMINI_API_KEY,
    GEMINI_MODEL,
    OPENAI_API_KEY,
    OPENAI_BASE_URL,
    OPENAI_MODEL,
)
from app.database import get_db
from app.security import contains_sensitive_pii_request

_STOPWORDS_ID = {
    "yang", "dan", "di", "ke", "dari", "untuk", "pada", "dengan", "atau", "adalah",
    "ini", "itu", "dalam", "tidak", "akan", "juga", "saya", "kami", "kita", "apa",
    "bagaimana", "kapan", "siapa", "mengapa", "kenapa", "berapa", "mana", "apakah",
    "bisakah", "bolehkah", "tolong", "mohon", "tentang", "mengenai", "terkait", "atas",
    "oleh", "sebagai", "agar", "supaya", "jika", "bila", "kalau", "sudah", "belum",
    "bisa", "dapat", "harus", "wajib", "ada", "nya", "kah", "lah", "pun", "ya",
}

_PASAL_RE = re.compile(r"(Pasal\s+\d+[A-Za-z]?)", re.IGNORECASE)


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def tokenize(text: str) -> List[str]:
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    return [t for t in tokens if len(t) >= 2 and t not in _STOPWORDS_ID]


def char_trigrams(text: str) -> Counter:
    cleaned = re.sub(r"[^a-z0-9 ]", "", (text or "").lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) < 3:
        return Counter([cleaned]) if cleaned else Counter()
    return Counter(cleaned[i : i + 3] for i in range(len(cleaned) - 2))


def trigram_similarity(a: str, b: str) -> float:
    ca = char_trigrams(a)
    cb = char_trigrams(b)
    if not ca or not cb:
        return 0.0
    inter = sum((ca & cb).values())
    union = sum((ca | cb).values())
    return inter / union if union else 0.0


def extract_pages_from_file(file_path: Path) -> List[Tuple[int, str]]:
    """Mengekstrak teks per halaman dari PDF, DOCX, MD, atau TXT."""
    suffix = file_path.suffix.lower()
    pages: List[Tuple[int, str]] = []

    if suffix == ".pdf":
        reader = PdfReader(str(file_path))
        for idx, page in enumerate(reader.pages, start=1):
            try:
                txt = normalize_text(page.extract_text() or "")
            except Exception:
                txt = ""
            if txt:
                pages.append((idx, txt))
    elif suffix == ".docx":
        doc = DocxDocument(str(file_path))
        paras = [normalize_text(p.text) for p in doc.paragraphs if normalize_text(p.text)]
        for table in doc.tables:
            for row in table.rows:
                row_txt = " | ".join(normalize_text(c.text) for c in row.cells if normalize_text(c.text))
                if row_txt:
                    paras.append(row_txt)
        full = "\n".join(paras)
        if full:
            pages.append((1, full))
    elif suffix in {".md", ".txt"}:
        txt = file_path.read_text(encoding="utf-8", errors="ignore")
        if normalize_text(txt):
            pages.append((1, txt))

    return pages


def chunk_pages(pages: List[Tuple[int, str]], max_chars: int = 900, overlap: int = 150) -> List[Dict[str, Any]]:
    """Memecah teks halaman menjadi chunk dengan referensi Pasal jika ditemukan."""
    chunks: List[Dict[str, Any]] = []
    idx = 0
    for page_num, raw_text in pages:
        text = normalize_text(raw_text)
        if not text:
            continue
        start = 0
        last_pasal = ""
        while start < len(text):
            end = min(len(text), start + max_chars)
            if end < len(text):
                split_at = text.rfind(". ", start + int(max_chars * 0.5), end)
                if split_at != -1:
                    end = split_at + 1
            segment = text[start:end].strip()
            pasal_matches = _PASAL_RE.findall(segment)
            if pasal_matches:
                last_pasal = pasal_matches[0]
            if len(segment) >= 30:
                chunks.append(
                    {
                        "chunk_index": idx,
                        "page_number": page_num,
                        "pasal_ref": last_pasal,
                        "content": segment,
                    }
                )
                idx += 1
            if end >= len(text):
                break
            start = max(end - overlap, start + 1)
    return chunks


def index_regulation_file(regulation_id: int, file_path: Path) -> int:
    """Mengekstrak dan menyimpan chunk regulasi ke database."""
    pages = extract_pages_from_file(file_path)
    chunks = chunk_pages(pages)
    with get_db() as conn:
        conn.execute("DELETE FROM regulation_chunks WHERE regulation_id = ?", (regulation_id,))
        for ch in chunks:
            conn.execute(
                """
                INSERT INTO regulation_chunks (regulation_id, chunk_index, page_number, pasal_ref, content)
                VALUES (?, ?, ?, ?, ?)
                """,
                (regulation_id, ch["chunk_index"], ch["page_number"], ch["pasal_ref"], ch["content"]),
            )
    return len(chunks)


def classify_question(question: str) -> str:
    """Mengelompokkan pertanyaan masyarakat ke kategori layanan publik."""
    q = (question or "").lower()
    rules = [
        ("Kesehatan", [
            "kesehatan", "dinkes", "puskesmas", "rumah sakit", "rsud", "jkn", "bpjs",
            "uhc", "unregister", "pas pula", "paspula", "masker", "sehat", "imunisasi",
            "stunting", "gizi", "berobat", "ambulans", "posyandu", "surat sehat",
        ]),
        ("Kepegawaian", [
            "pns", "asn", "pppk", "pegawai", "disiplin", "absensi", "wfh", "fleksibel",
            "cuti", "satyalancana", "pangkat", "nip", "bkpsdm", "surat tugas", "kepegawaian",
        ]),
        ("Administrasi Pemerintahan", [
            "tata naskah", "naskah dinas", "surat dinas", "srikandi", "tte", "tanda tangan elektronik",
            "kop surat", "tembusan", "nota dinas", "sekda", "renja", "apbd", "pergeseran anggaran",
            "hiburan", "sampah", "pohon", "tobat ekologis", "gratifikasi", "korupsi",
        ]),
        ("Perizinan", [
            "izin", "perizinan", "oss", "nib", "siup", "dpmptsp", "umkm", "reklame", "imb", "pbg",
        ]),
        ("Pajak Daerah", [
            "pajak", "retribusi", "pbb", "bphtb", "bapenda", "tarif pajak", "npwpd",
        ]),
        ("Pendidikan", [
            "sekolah", "pendidikan", "ppdb", "beasiswa", "guru", "sd", "smp", "paud",
        ]),
        ("Pelayanan Publik", [
            "pelayanan publik", "skm", "survei kepuasan", "pengaduan", "mpp", "mal pelayanan",
            "standar pelayanan", "ktp", "kk", "akta", "dukcapil",
        ]),
        ("Informasi Pemerintahan", [
            "bupati", "wakil bupati", "pemkab", "deli serdang", "peraturan", "perbup", "perda",
            "surat edaran", "informasi", "profil",
        ]),
    ]
    for category, keywords in rules:
        if any(kw in q for kw in keywords):
            return category
    return "Lainnya"


_GENERIC_DOMAIN_WORDS = {
    "deli", "serdang", "kabupaten", "pemerintah", "pemkab", "daerah",
    "peraturan", "perbup", "perda", "surat", "edaran", "keputusan",
    "bupati", "tahun", "nomor", "aturan", "ketentuan", "layanan", "pelayanan",
}


def _doc_priority_bonus(jenis: str) -> float:
    j = (jenis or "").lower()
    if "peraturan daerah" in j or "perda" in j:
        return 1.25
    if "peraturan bupati" in j or "perbup" in j:
        return 1.18
    if "keputusan bupati" in j:
        return 1.12
    if "surat edaran" in j:
        return 1.05
    return 1.0


def retrieve_verified_chunks(
    query: str,
    history: Optional[List[Dict[str, str]]] = None,
    top_k: int = 5,
) -> List[Dict[str, Any]]:
    """Mencari chunk relevan HANYA dari dokumen berstatus Terverifikasi, Aktif, dan Berlaku/Diubah."""
    combined_query = query
    if history:
        recent_user_msgs = [m.get("content", "") for m in history[-4:] if m.get("role") == "user"]
        if recent_user_msgs and len(tokenize(query)) <= 4:
            combined_query = f"{' '.join(recent_user_msgs[-2:])} {query}"

    q_tokens = tokenize(combined_query)
    if not q_tokens:
        q_tokens = re.findall(r"[a-z0-9]+", combined_query.lower())
    if not q_tokens:
        return []

    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT
                c.id AS chunk_id,
                c.regulation_id,
                c.page_number,
                c.pasal_ref,
                c.content,
                r.nama_peraturan,
                r.nomor_peraturan,
                r.tahun_peraturan,
                r.jenis_dokumen,
                r.perangkat_daerah,
                r.tanggal_berlaku,
                r.status_peraturan,
                r.status_verifikasi,
                r.catatan_perubahan
            FROM regulation_chunks c
            JOIN regulations r ON r.id = c.regulation_id
            WHERE r.is_active = 1
              AND r.status_verifikasi = 'Terverifikasi'
              AND r.status_peraturan NOT IN ('Dicabut', 'Tidak Berlaku')
            """
        ).fetchall()

    if not rows:
        return []

    n_docs = len(rows)
    df: Counter = Counter()
    doc_tokens_list: List[List[str]] = []
    for row in rows:
        meta_text = f"{row['nama_peraturan']} {row['nomor_peraturan']} {row['tahun_peraturan']} {row['pasal_ref']}"
        tokens = tokenize(f"{meta_text} {row['content']}")
        doc_tokens_list.append(tokens)
        for t in set(tokens):
            df[t] += 1

    avg_dl = sum(len(t) for t in doc_tokens_list) / max(n_docs, 1)
    k1, b = 1.5, 0.75

    scored: List[Dict[str, Any]] = []
    q_lower = combined_query.lower()

    for row, d_tokens in zip(rows, doc_tokens_list):
        if not d_tokens:
            continue
        tf = Counter(d_tokens)
        dl = len(d_tokens)
        bm25 = 0.0
        for qt in q_tokens:
            if qt in tf:
                idf = math.log(1 + (n_docs - df[qt] + 0.5) / (df[qt] + 0.5))
                freq = tf[qt]
                bm25 += idf * ((freq * (k1 + 1)) / (freq + k1 * (1 - b + b * (dl / max(avg_dl, 1)))))

        # Fuzzy / typo tolerance on title + snippet
        title_str = f"{row['nama_peraturan']} {row['nomor_peraturan']} {row['tahun_peraturan']}"
        fuzzy_title = trigram_similarity(q_lower, title_str)
        fuzzy_content = trigram_similarity(q_lower, row["content"][:350])

        # Exact phrase / number boost (hanya untuk token spesifik, bukan kata umum daerah)
        specific_q_tokens = [qt for qt in q_tokens if qt not in _GENERIC_DOMAIN_WORDS]
        if not specific_q_tokens:
            specific_q_tokens = q_tokens

        content_lower = row["content"].lower()
        title_lower = title_str.lower()
        matched_specific = sum(
            1 for qt in specific_q_tokens if qt in content_lower or qt in title_lower
        )
        min_required = 1 if len(specific_q_tokens) <= 2 else max(2, math.ceil(len(specific_q_tokens) * 0.35))
        if matched_specific < min_required:
            continue

        exact_boost = 0.0
        if row["nomor_peraturan"] != "-" and row["nomor_peraturan"].lower() in q_lower:
            exact_boost += 3.0
        for qt in specific_q_tokens:
            if len(qt) >= 4 and qt in title_lower:
                exact_boost += 1.2

        raw_score = (bm25 + exact_boost + (fuzzy_title * 3.0) + (fuzzy_content * 2.5)) * _doc_priority_bonus(
            row["jenis_dokumen"]
        )

        if raw_score > 1.8:
            scored.append(
                {
                    "chunk_id": row["chunk_id"],
                    "regulation_id": row["regulation_id"],
                    "page_number": row["page_number"],
                    "pasal_ref": row["pasal_ref"],
                    "content": row["content"],
                    "nama_peraturan": row["nama_peraturan"],
                    "nomor_peraturan": row["nomor_peraturan"],
                    "tahun_peraturan": row["tahun_peraturan"],
                    "jenis_dokumen": row["jenis_dokumen"],
                    "perangkat_daerah": row["perangkat_daerah"],
                    "tanggal_berlaku": row["tanggal_berlaku"],
                    "status_peraturan": row["status_peraturan"],
                    "catatan_perubahan": row["catatan_perubahan"],
                    "score": round(raw_score, 3),
                }
            )

    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:top_k]


def format_legal_citations(chunks: List[Dict[str, Any]]) -> Tuple[str, List[Dict[str, str]]]:
    """Menyusun daftar dasar hukum unik dari chunk yang ditemukan."""
    seen = set()
    citations: List[Dict[str, str]] = []
    lines: List[str] = []

    for ch in chunks:
        key = (ch["regulation_id"], ch["pasal_ref"])
        if key in seen:
            continue
        seen.add(key)
        pasal_info = ch["pasal_ref"] if ch["pasal_ref"] else f"Halaman {ch['page_number']}"
        citation = {
            "nama_peraturan": ch["nama_peraturan"],
            "nomor": ch["nomor_peraturan"],
            "tahun": ch["tahun_peraturan"],
            "pasal_ayat": pasal_info,
            "status_keberlakuan": ch["status_peraturan"],
            "perangkat_daerah": ch["perangkat_daerah"],
        }
        citations.append(citation)
        line = (
            f"{ch['nama_peraturan']} (Nomor {ch['nomor_peraturan']} Tahun {ch['tahun_peraturan']}, "
            f"{pasal_info}, Status: {ch['status_peraturan']})"
        )
        lines.append(line)

    return "; ".join(lines), citations


async def _call_llm_grounded(question: str, chunks: List[Dict[str, Any]]) -> Optional[str]:
    """Memanggil LLM eksternal (jika API key tersedia di backend) dengan grounding ketat."""
    context_blocks = []
    for idx, ch in enumerate(chunks, start=1):
        pasal_info = ch["pasal_ref"] or f"Halaman {ch['page_number']}"
        context_blocks.append(
            f"[Sumber {idx}] {ch['nama_peraturan']} | Nomor: {ch['nomor_peraturan']} | "
            f"Tahun: {ch['tahun_peraturan']} | {pasal_info} | Status: {ch['status_peraturan']}\n"
            f"Kutipan: {ch['content']}"
        )
    context_text = "\n\n".join(context_blocks)

    system_prompt = (
        "Anda adalah SOBAT DINKES, asisten informasi masyarakat resmi Pemerintah Kabupaten Deli Serdang. "
        "ATURAN WAJIB:\n"
        "1. Jawab HANYA berdasarkan kutipan dokumen resmi pada konteks di bawah.\n"
        "2. JANGAN mengarang nomor peraturan, pasal, ayat, tarif, persyaratan, atau prosedur.\n"
        "3. Gunakan bahasa Indonesia yang sederhana, sopan, dan mudah dipahami.\n"
        "4. Jika pertanyaan sederhana, jawab singkat dan jelas. Jika prosedural, jelaskan langkah demi langkah.\n"
        "5. Sebutkan nama peraturan, nomor/tahun, pasal/halaman (jika ada), dan status keberlakuan.\n"
        "6. Jika konteks tidak cukup menjawab pertanyaan, balas persis dengan:\n"
        f'"{FALLBACK_NOT_FOUND_MESSAGE}"'
    )
    user_prompt = f"Pertanyaan masyarakat: {question}\n\nKonteks Dokumen Resmi:\n{context_text}"

    try:
        if GEMINI_API_KEY:
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}"
                f":generateContent?key={GEMINI_API_KEY}"
            )
            payload = {
                "system_instruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                "generationConfig": {"temperature": 0.1, "maxOutputTokens": 700},
            }
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
                data = resp.json()
                return data["candidates"][0]["content"]["parts"][0]["text"].strip()

        if OPENAI_API_KEY:
            url = f"{OPENAI_BASE_URL.rstrip('/')}/chat/completions"
            headers = {"Authorization": f"Bearer {OPENAI_API_KEY}"}
            payload = {
                "model": OPENAI_MODEL,
                "temperature": 0.1,
                "max_tokens": 700,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
                return data["choices"][0]["message"]["content"].strip()
    except Exception:
        return None
    return None


def _build_extractive_answer(question: str, chunks: List[Dict[str, Any]], citations: List[Dict[str, str]]) -> str:
    """Menyusun jawaban ekstraktif terstruktur langsung dari teks dokumen resmi tanpa mengarang."""
    q_tokens = set(tokenize(question))
    top = chunks[0]

    # Pilih kalimat paling relevan dari 2 chunk teratas
    candidate_sentences: List[Tuple[int, str]] = []
    for ch in chunks[:2]:
        sentences = re.split(r"(?<=[.!?])\s+", ch["content"])
        for s in sentences:
            s_clean = s.strip()
            if len(s_clean) < 20:
                continue
            s_tokens = set(tokenize(s_clean))
            overlap = len(q_tokens & s_tokens)
            candidate_sentences.append((overlap, s_clean))

    candidate_sentences.sort(key=lambda x: x[0], reverse=True)
    selected: List[str] = []
    seen_s = set()
    is_simple = len(question.split()) <= 8
    max_sentences = 2 if is_simple else 4

    for _, sent in candidate_sentences:
        if sent not in seen_s:
            seen_s.add(sent)
            selected.append(sent)
        if len(selected) >= max_sentences:
            break

    if not selected:
        selected.append(top["content"][:420].strip() + "...")

    summary_body = "\n".join(f"- {s}" for s in selected) if len(selected) > 1 else selected[0]

    primary = citations[0]
    status_note = primary["status_keberlakuan"]
    if top.get("catatan_perubahan"):
        status_note = f"{status_note} ({top['catatan_perubahan']})"

    return (
        f"Berdasarkan dokumen resmi yang tersedia, berikut informasi terkait pertanyaan Anda:\n\n"
        f"{summary_body}\n\n"
        f"Dasar Hukum: {primary['nama_peraturan']} "
        f"(Nomor {primary['nomor']} Tahun {primary['tahun']}, "
        f"{primary['pasal_ayat']}, Status: {status_note}).\n"
        f"Perangkat Daerah Terkait: {primary['perangkat_daerah']}."
    )


async def generate_rag_response(
    question: str,
    history: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """Pipeline lengkap RAG: klasifikasi, cek PII, retrieval terverifikasi, dan generasi jawaban."""
    category = classify_question(question)
    suggested_opd = CATEGORY_OPD_MAP.get(category, CATEGORY_OPD_MAP["Lainnya"])

    # Jika pertanyaan meminta pemeriksaan data pribadi / keputusan pejabat
    if contains_sensitive_pii_request(question):
        return {
            "answer": (
                "Untuk keamanan dan privasi data Anda, mohon tidak mengirimkan NIK, nomor KK, "
                "atau data pribadi sensitif melalui chatbot ini. Pemeriksaan status kepesertaan "
                "atau dokumen pribadi harus dilakukan langsung oleh petugas yang berwenang di "
                f"{suggested_opd}."
            ),
            "category": category,
            "opd_tujuan": suggested_opd,
            "dasar_hukum": "",
            "citations": [],
            "found": False,
            "belum_terjawab": 0,
            "perlu_tindak_lanjut": 1,
        }

    chunks = retrieve_verified_chunks(question, history=history, top_k=5)
    # Threshold ketat agar tidak mengarang jawaban saat skor lemah
    if not chunks or chunks[0]["score"] < 1.8:
        return {
            "answer": FALLBACK_NOT_FOUND_MESSAGE,
            "category": category,
            "opd_tujuan": suggested_opd,
            "dasar_hukum": "",
            "citations": [],
            "found": False,
            "belum_terjawab": 1,
            "perlu_tindak_lanjut": 1,
        }

    dasar_hukum_str, citations = format_legal_citations(chunks[:3])
    opd_from_doc = chunks[0]["perangkat_daerah"] or suggested_opd

    llm_answer = await _call_llm_grounded(question, chunks[:3])
    if llm_answer:
        is_fallback = FALLBACK_NOT_FOUND_MESSAGE[:40].lower() in llm_answer.lower()
        return {
            "answer": llm_answer,
            "category": category,
            "opd_tujuan": opd_from_doc,
            "dasar_hukum": "" if is_fallback else dasar_hukum_str,
            "citations": [] if is_fallback else citations,
            "found": not is_fallback,
            "belum_terjawab": 1 if is_fallback else 0,
            "perlu_tindak_lanjut": 1 if is_fallback else 0,
        }

    extractive_answer = _build_extractive_answer(question, chunks[:3], citations)
    return {
        "answer": extractive_answer,
        "category": category,
        "opd_tujuan": opd_from_doc,
        "dasar_hukum": dasar_hukum_str,
        "citations": citations,
        "found": True,
        "belum_terjawab": 0,
        "perlu_tindak_lanjut": 0,
    }
