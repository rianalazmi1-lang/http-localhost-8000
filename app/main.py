"""Backend FastAPI utama untuk SOBAT DINKES Kabupaten Deli Serdang."""

import json
import shutil
import threading
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import (
    ADMIN_USERNAME,
    ASSETS_DIR,
    CATEGORIES,
    DATA_RETENTION_DAYS,
    DISCLAIMER_TEXT,
    IS_VERCEL,
    STATIC_DIR,
    UPLOAD_DIR,
)
from app.database import apply_retention_policy, execute_insert, get_db, get_wib_now, init_db, log_admin_activity
from app.excel_export import build_questions_excel
from app.ingest import ingest_referensi_folder
from app.rag import generate_rag_response, index_regulation_file
from app.security import create_access_token, require_admin, sanitize_pii, verify_password


_init_lock = threading.Lock()
_initialized = False


def ensure_initialized() -> None:
    """Inisialisasi DB & seed data secara aman untuk mode server maupun Vercel Serverless."""
    global _initialized
    if _initialized:
        return
    with _init_lock:
        if _initialized:
            return
        init_db()
        with get_db() as conn:
            reg_count = conn.execute("SELECT COUNT(*) AS c FROM regulations").fetchone()["c"]
        if reg_count == 0:
            ingest_referensi_folder()
        apply_retention_policy(DATA_RETENTION_DAYS)
        _initialized = True


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_initialized()
    yield


app = FastAPI(
    title="SOBAT DINKES – Asisten Informasi Masyarakat Kabupaten Deli Serdang",
    version="1.0.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def init_middleware(request: Request, call_next):
    ensure_initialized()
    return await call_next(request)


# -------------------- Models --------------------
class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=2000)
    session_id: Optional[str] = None
    nama_penanya: Optional[str] = Field(default="", max_length=100)
    kanal_pertanyaan: Optional[str] = Field(default="Web", max_length=50)
    history: Optional[List[ChatMessage]] = None


class LoginRequest(BaseModel):
    username: str
    password: str


class QuestionUpdateRequest(BaseModel):
    status_verifikasi: Optional[str] = None
    perlu_tindak_lanjut: Optional[int] = None
    perangkat_daerah_tujuan: Optional[str] = None
    petugas_verifikator: Optional[str] = None
    catatan: Optional[str] = None


class RegulationUpdateRequest(BaseModel):
    nama_peraturan: Optional[str] = None
    nomor_peraturan: Optional[str] = None
    tahun_peraturan: Optional[str] = None
    jenis_dokumen: Optional[str] = None
    perangkat_daerah: Optional[str] = None
    tanggal_berlaku: Optional[str] = None
    status_peraturan: Optional[str] = None
    status_verifikasi: Optional[str] = None
    is_active: Optional[int] = None
    catatan_perubahan: Optional[str] = None


# -------------------- Public Endpoints --------------------
@app.get("/api/health")
def health_check() -> Dict[str, str]:
    return {"status": "ok", "app": "SOBAT DINKES"}


@app.get("/api/public/info")
def get_public_info() -> Dict[str, Any]:
    """Mengembalikan informasi umum, disclaimer, logo aktif, dan daftar FAQ berbasis dokumen terverifikasi."""
    with get_db() as conn:
        setting_rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
        settings = {r["key"]: r["value"] for r in setting_rows}
        verified_count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM regulations WHERE is_active = 1 AND status_verifikasi = 'Terverifikasi'"
        ).fetchone()["cnt"]

        sample_regs = conn.execute(
            """
            SELECT nama_peraturan, jenis_dokumen
            FROM regulations
            WHERE is_active = 1 AND status_verifikasi = 'Terverifikasi'
              AND status_peraturan NOT IN ('Dicabut', 'Tidak Berlaku')
            ORDER BY id DESC LIMIT 6
            """
        ).fetchall()

    faqs = [
        "Bagaimana ketentuan Program JKN dalam pemenuhan UHC Prioritas?",
        "Apa ketentuan tata naskah dinas elektronik dan tanda tangan elektronik di Deli Serdang?",
        "Bagaimana aturan penerapan Deli Serdang Sehat?",
        "Bagaimana ketentuan pelaksanaan tugas kedinasan secara fleksibel (WFH)?",
        "Apa saja aturan pelayanan unregister di Kabupaten Deli Serdang?",
    ]

    logo_pemkab = settings.get("logo_pemkab", "/static/assets/logo-pemkab.png")
    logo_dinkes = settings.get("logo_dinkes", "/static/assets/logo-dinkes.png")

    return {
        "app_name": "SOBAT DINKES – Asisten Informasi Masyarakat Kabupaten Deli Serdang",
        "disclaimer": DISCLAIMER_TEXT,
        "categories": CATEGORIES,
        "verified_documents_count": verified_count,
        "sample_documents": [dict(r) for r in sample_regs],
        "faqs": faqs,
        "logo_pemkab": logo_pemkab,
        "logo_dinkes": logo_dinkes,
    }


@app.post("/api/chat")
async def chat_endpoint(req: ChatRequest) -> Dict[str, Any]:
    """Memproses pertanyaan masyarakat menggunakan RAG dan menyimpannya ke database."""
    clean_question = sanitize_pii(req.question.strip())
    clean_name = sanitize_pii((req.nama_penanya or "").strip())
    session_id = req.session_id or str(uuid.uuid4())
    history_dicts = [{"role": m.role, "content": sanitize_pii(m.content)} for m in (req.history or [])]

    rag_result = await generate_rag_response(clean_question, history=history_dicts)

    now = get_wib_now()
    q_uid = f"Q-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
    tanggal = now.strftime("%Y-%m-%d")
    waktu = now.strftime("%H:%M:%S")
    created_at = now.isoformat(timespec="seconds")

    status_verif = "Terverifikasi Sistem" if rag_result["found"] else "Perlu Verifikasi"

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO questions (
                question_uid, session_id, tanggal, waktu, created_at,
                nama_penanya, kanal_pertanyaan, kategori_pertanyaan,
                isi_pertanyaan, jawaban_chatbot, dasar_hukum,
                status_verifikasi, belum_terjawab, perlu_tindak_lanjut,
                perangkat_daerah_tujuan, petugas_verifikator, catatan
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '')
            """,
            (
                q_uid,
                session_id,
                tanggal,
                waktu,
                created_at,
                clean_name,
                req.kanal_pertanyaan or "Web",
                rag_result["category"],
                clean_question,
                rag_result["answer"],
                rag_result["dasar_hukum"],
                status_verif,
                rag_result["belum_terjawab"],
                rag_result["perlu_tindak_lanjut"],
                rag_result["opd_tujuan"],
            ),
        )

    return {
        "question_uid": q_uid,
        "session_id": session_id,
        "tanggal": tanggal,
        "waktu": waktu,
        "category": rag_result["category"],
        "answer": rag_result["answer"],
        "dasar_hukum": rag_result["dasar_hukum"],
        "citations": rag_result["citations"],
        "opd_tujuan": rag_result["opd_tujuan"],
        "found": rag_result["found"],
        "disclaimer": DISCLAIMER_TEXT,
    }


# -------------------- Admin Auth --------------------
@app.post("/api/admin/login")
def admin_login(req: LoginRequest, request: Request) -> Dict[str, Any]:
    if not verify_password(req.password, ADMIN_USERNAME, req.username):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Username atau password administrator salah.",
        )
    token = create_access_token(req.username)
    client_ip = request.client.host if request.client else ""
    with get_db() as conn:
        log_admin_activity(conn, req.username, "LOGIN", "auth", req.username, "Login admin berhasil", client_ip)
    return {"access_token": token, "token_type": "bearer", "username": req.username}


# -------------------- Admin Dashboard & Questions --------------------
def _build_question_filters(
    date_from: Optional[str],
    date_to: Optional[str],
    kategori: Optional[str],
    status_verifikasi: Optional[str],
    kanal: Optional[str],
    opd: Optional[str],
    belum_terjawab: Optional[int],
    perlu_tindak_lanjut: Optional[int],
    search: Optional[str],
) -> tuple[str, List[Any]]:
    clauses: List[str] = ["1=1"]
    params: List[Any] = []

    if date_from:
        clauses.append("tanggal >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("tanggal <= ?")
        params.append(date_to)
    if kategori:
        clauses.append("kategori_pertanyaan = ?")
        params.append(kategori)
    if status_verifikasi:
        clauses.append("status_verifikasi = ?")
        params.append(status_verifikasi)
    if kanal:
        clauses.append("kanal_pertanyaan = ?")
        params.append(kanal)
    if opd:
        clauses.append("perangkat_daerah_tujuan LIKE ?")
        params.append(f"%{opd}%")
    if belum_terjawab is not None:
        clauses.append("belum_terjawab = ?")
        params.append(belum_terjawab)
    if perlu_tindak_lanjut is not None:
        clauses.append("perlu_tindak_lanjut = ?")
        params.append(perlu_tindak_lanjut)
    if search:
        clauses.append("(isi_pertanyaan LIKE ? OR jawaban_chatbot LIKE ? OR question_uid LIKE ?)")
        like = f"%{search}%"
        params.extend([like, like, like])

    return " AND ".join(clauses), params


@app.get("/api/admin/dashboard")
def get_admin_dashboard(admin: str = Depends(require_admin)) -> Dict[str, Any]:
    now = get_wib_now()
    today_str = now.strftime("%Y-%m-%d")
    month_prefix = now.strftime("%Y-%m")

    with get_db() as conn:
        total = conn.execute("SELECT COUNT(*) AS c FROM questions").fetchone()["c"]
        today = conn.execute("SELECT COUNT(*) AS c FROM questions WHERE tanggal = ?", (today_str,)).fetchone()["c"]
        month = conn.execute(
            "SELECT COUNT(*) AS c FROM questions WHERE tanggal LIKE ?", (f"{month_prefix}%",)
        ).fetchone()["c"]
        unanswered = conn.execute("SELECT COUNT(*) AS c FROM questions WHERE belum_terjawab = 1").fetchone()["c"]
        need_verify = conn.execute(
            "SELECT COUNT(*) AS c FROM questions WHERE status_verifikasi IN ('Belum Diverifikasi', 'Perlu Verifikasi')"
        ).fetchone()["c"]
        need_opd = conn.execute("SELECT COUNT(*) AS c FROM questions WHERE perlu_tindak_lanjut = 1").fetchone()["c"]

        by_category = [
            dict(r)
            for r in conn.execute(
                "SELECT kategori_pertanyaan AS kategori, COUNT(*) AS jumlah FROM questions GROUP BY kategori_pertanyaan ORDER BY jumlah DESC"
            ).fetchall()
        ]
        trend = [
            dict(r)
            for r in conn.execute(
                "SELECT tanggal, COUNT(*) AS jumlah FROM questions GROUP BY tanggal ORDER BY tanggal ASC LIMIT 30"
            ).fetchall()
        ]
        reg_stats = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN status_verifikasi = 'Terverifikasi' AND is_active = 1 THEN 1 ELSE 0 END) AS verified_active
            FROM regulations
            """
        ).fetchone()

    return {
        "admin": admin,
        "summary": {
            "total_pertanyaan": total,
            "pertanyaan_hari_ini": today,
            "pertanyaan_bulan_ini": month,
            "belum_terjawab": unanswered,
            "perlu_verifikasi": need_verify,
            "perlu_diteruskan_opd": need_opd,
            "total_regulasi": reg_stats["total"] or 0,
            "regulasi_terverifikasi_aktif": reg_stats["verified_active"] or 0,
        },
        "by_category": by_category,
        "trend": trend,
    }


@app.get("/api/admin/questions")
def list_questions(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    kategori: Optional[str] = None,
    status_verifikasi: Optional[str] = None,
    kanal: Optional[str] = None,
    opd: Optional[str] = None,
    belum_terjawab: Optional[int] = None,
    perlu_tindak_lanjut: Optional[int] = None,
    search: Optional[str] = None,
    limit: int = Query(default=100, le=500),
    _: str = Depends(require_admin),
) -> Dict[str, Any]:
    where_sql, params = _build_question_filters(
        date_from, date_to, kategori, status_verifikasi, kanal, opd, belum_terjawab, perlu_tindak_lanjut, search
    )
    with get_db() as conn:
        rows = conn.execute(
            f"SELECT * FROM questions WHERE {where_sql} ORDER BY id DESC LIMIT ?",
            [*params, limit],
        ).fetchall()
    return {"items": [dict(r) for r in rows], "count": len(rows)}


@app.patch("/api/admin/questions/{question_id}")
def update_question(
    question_id: int,
    payload: QuestionUpdateRequest,
    request: Request,
    admin: str = Depends(require_admin),
) -> Dict[str, Any]:
    updates: List[str] = []
    params: List[Any] = []
    for field in [
        "status_verifikasi",
        "perlu_tindak_lanjut",
        "perangkat_daerah_tujuan",
        "petugas_verifikator",
        "catatan",
    ]:
        val = getattr(payload, field)
        if val is not None:
            updates.append(f"{field} = ?")
            params.append(val)

    if not updates:
        raise HTTPException(status_code=400, detail="Tidak ada data yang diperbarui.")

    params.append(question_id)
    client_ip = request.client.host if request.client else ""
    with get_db() as conn:
        cur = conn.execute(f"UPDATE questions SET {', '.join(updates)} WHERE id = ?", params)
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Pertanyaan tidak ditemukan.")
        log_admin_activity(conn, admin, "UPDATE_QUESTION", "question", str(question_id), json.dumps(payload.model_dump(exclude_none=True)), client_ip)
        row = conn.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()

    return {"item": dict(row)}


@app.get("/api/admin/export-excel")
def export_excel(
    request: Request,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    kategori: Optional[str] = None,
    status_verifikasi: Optional[str] = None,
    kanal: Optional[str] = None,
    opd: Optional[str] = None,
    belum_terjawab: Optional[int] = None,
    perlu_tindak_lanjut: Optional[int] = None,
    search: Optional[str] = None,
    admin: str = Depends(require_admin),
) -> StreamingResponse:
    where_sql, params = _build_question_filters(
        date_from, date_to, kategori, status_verifikasi, kanal, opd, belum_terjawab, perlu_tindak_lanjut, search
    )
    client_ip = request.client.host if request.client else ""
    with get_db() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                f"SELECT * FROM questions WHERE {where_sql} ORDER BY id ASC", params
            ).fetchall()
        ]
        log_admin_activity(conn, admin, "EXPORT_EXCEL", "questions", "all", f"Export {len(rows)} baris", client_ip)

    xlsx_bytes = build_questions_excel(rows)
    filename = f"Rekap_SOBAT_DINKES_{get_wib_now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    return StreamingResponse(
        iter([xlsx_bytes]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# -------------------- Admin Regulation Management --------------------
@app.get("/api/admin/regulations")
def list_regulations(_: str = Depends(require_admin)) -> Dict[str, Any]:
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT r.*, (SELECT COUNT(*) FROM regulation_chunks c WHERE c.regulation_id = r.id) AS chunk_count
            FROM regulations r
            ORDER BY r.id DESC
            """
        ).fetchall()
    return {"items": [dict(r) for r in rows]}


@app.post("/api/admin/regulations")
async def upload_regulation(
    request: Request,
    file: UploadFile = File(...),
    nama_peraturan: str = Form(...),
    nomor_peraturan: str = Form("-"),
    tahun_peraturan: str = Form("-"),
    jenis_dokumen: str = Form("Peraturan Bupati"),
    perangkat_daerah: str = Form("Pemerintah Kabupaten Deli Serdang"),
    tanggal_berlaku: str = Form(""),
    status_peraturan: str = Form("Berlaku"),
    status_verifikasi: str = Form("Belum Diverifikasi"),
    catatan_perubahan: str = Form(""),
    admin: str = Depends(require_admin),
) -> Dict[str, Any]:
    ext = Path(file.filename or "").suffix.lower()
    if ext not in {".pdf", ".docx", ".md", ".txt"}:
        raise HTTPException(
            status_code=400,
            detail="Format berkas tidak didukung. Gunakan PDF (.pdf), Word (.docx), MD, atau TXT.",
        )

    safe_name = f"{uuid.uuid4().hex[:8]}_{Path(file.filename or 'dokumen').name}"
    dest_path = UPLOAD_DIR / safe_name
    content = await file.read()
    dest_path.write_bytes(content)

    now_iso = get_wib_now().isoformat(timespec="seconds")
    client_ip = request.client.host if request.client else ""

    with get_db() as conn:
        reg_id = execute_insert(
            conn,
            """
            INSERT INTO regulations (
                nama_peraturan, nomor_peraturan, tahun_peraturan, jenis_dokumen,
                perangkat_daerah, tanggal_berlaku, status_peraturan, status_verifikasi,
                is_active, file_name, file_path, sumber, catatan_perubahan, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, 'Unggahan Admin', ?, ?, ?)
            """,
            (
                nama_peraturan.strip(),
                nomor_peraturan.strip(),
                tahun_peraturan.strip(),
                jenis_dokumen.strip(),
                perangkat_daerah.strip(),
                tanggal_berlaku.strip(),
                status_peraturan.strip(),
                status_verifikasi.strip(),
                file.filename or safe_name,
                str(dest_path.resolve()),
                catatan_perubahan.strip(),
                now_iso,
                now_iso,
            ),
        )
        log_admin_activity(conn, admin, "UPLOAD_REGULATION", "regulation", str(reg_id), nama_peraturan, client_ip)

    chunk_count = index_regulation_file(reg_id, dest_path)
    return {"id": reg_id, "chunk_count": chunk_count, "message": "Dokumen berhasil diunggah dan diindeks."}


@app.patch("/api/admin/regulations/{reg_id}")
def update_regulation(
    reg_id: int,
    payload: RegulationUpdateRequest,
    request: Request,
    admin: str = Depends(require_admin),
) -> Dict[str, Any]:
    updates: List[str] = []
    params: List[Any] = []
    for field in [
        "nama_peraturan",
        "nomor_peraturan",
        "tahun_peraturan",
        "jenis_dokumen",
        "perangkat_daerah",
        "tanggal_berlaku",
        "status_peraturan",
        "status_verifikasi",
        "is_active",
        "catatan_perubahan",
    ]:
        val = getattr(payload, field)
        if val is not None:
            updates.append(f"{field} = ?")
            params.append(val)

    if not updates:
        raise HTTPException(status_code=400, detail="Tidak ada perubahan yang dikirim.")

    updates.append("updated_at = ?")
    params.append(get_wib_now().isoformat(timespec="seconds"))
    params.append(reg_id)

    client_ip = request.client.host if request.client else ""
    with get_db() as conn:
        cur = conn.execute(f"UPDATE regulations SET {', '.join(updates)} WHERE id = ?", params)
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Dokumen regulasi tidak ditemukan.")
        log_admin_activity(conn, admin, "UPDATE_REGULATION", "regulation", str(reg_id), json.dumps(payload.model_dump(exclude_none=True)), client_ip)
        row = conn.execute("SELECT * FROM regulations WHERE id = ?", (reg_id,)).fetchone()
    return {"item": dict(row)}


@app.post("/api/admin/regulations/{reg_id}/replace-file")
async def replace_regulation_file(
    reg_id: int,
    request: Request,
    file: UploadFile = File(...),
    catatan_perubahan: str = Form("Pembaruan dokumen"),
    admin: str = Depends(require_admin),
) -> Dict[str, Any]:
    ext = Path(file.filename or "").suffix.lower()
    if ext not in {".pdf", ".docx", ".md", ".txt"}:
        raise HTTPException(status_code=400, detail="Format berkas tidak didukung.")

    safe_name = f"{uuid.uuid4().hex[:8]}_{Path(file.filename or 'dokumen').name}"
    dest_path = UPLOAD_DIR / safe_name
    dest_path.write_bytes(await file.read())
    now_iso = get_wib_now().isoformat(timespec="seconds")
    client_ip = request.client.host if request.client else ""

    with get_db() as conn:
        row = conn.execute("SELECT id FROM regulations WHERE id = ?", (reg_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Dokumen regulasi tidak ditemukan.")
        conn.execute(
            """
            UPDATE regulations
            SET file_name = ?, file_path = ?, catatan_perubahan = ?, updated_at = ?
            WHERE id = ?
            """,
            (file.filename or safe_name, str(dest_path.resolve()), catatan_perubahan, now_iso, reg_id),
        )
        log_admin_activity(conn, admin, "REPLACE_REGULATION_FILE", "regulation", str(reg_id), file.filename or safe_name, client_ip)

    chunks = index_regulation_file(reg_id, dest_path)
    return {"id": reg_id, "chunk_count": chunks, "message": "Dokumen berhasil diperbarui dan diindeks ulang."}


@app.post("/api/admin/logo")
async def upload_logo(
    request: Request,
    target: str = Form("logo_pemkab"),
    file: UploadFile = File(...),
    admin: str = Depends(require_admin),
) -> Dict[str, str]:
    if target not in {"logo_pemkab", "logo_dinkes"}:
        raise HTTPException(status_code=400, detail="Target logo harus logo_pemkab atau logo_dinkes.")
    ext = Path(file.filename or "").suffix.lower()
    if ext not in {".png", ".jpg", ".jpeg", ".webp", ".svg"}:
        raise HTTPException(status_code=400, detail="Format logo harus PNG, JPG, WEBP, atau SVG.")

    filename = f"custom_{target}{ext}"
    dest = ASSETS_DIR / filename
    dest.write_bytes(await file.read())
    url_path = f"/api/custom-assets/{filename}" if IS_VERCEL else f"/static/assets/{filename}"
    now_iso = get_wib_now().isoformat(timespec="seconds")
    client_ip = request.client.host if request.client else ""

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (target, url_path, now_iso),
        )
        log_admin_activity(conn, admin, "UPDATE_LOGO", "setting", target, url_path, client_ip)

    return {"target": target, "url": url_path}


@app.get("/api/admin/activity-logs")
def get_activity_logs(limit: int = Query(default=100, le=500), _: str = Depends(require_admin)) -> Dict[str, Any]:
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM activity_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return {"items": [dict(r) for r in rows]}


@app.post("/api/admin/retention-cleanup")
def run_retention_cleanup(
    request: Request,
    days: int = Query(default=DATA_RETENTION_DAYS, ge=1),
    admin: str = Depends(require_admin),
) -> Dict[str, Any]:
    deleted = apply_retention_policy(days)
    client_ip = request.client.host if request.client else ""
    with get_db() as conn:
        log_admin_activity(conn, admin, "RETENTION_CLEANUP", "questions", str(days), f"Hapus {deleted} data > {days} hari", client_ip)
    return {"deleted_rows": deleted, "retention_days": days}


@app.get("/api/custom-assets/{filename}")
def serve_custom_asset(filename: str) -> FileResponse:
    safe_name = Path(filename).name
    target = ASSETS_DIR / safe_name
    if not target.exists():
        raise HTTPException(status_code=404, detail="Aset tidak ditemukan.")
    return FileResponse(str(target))


# -------------------- Static & Frontend --------------------
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def serve_home() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/admin")
def serve_admin() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "admin.html"))
