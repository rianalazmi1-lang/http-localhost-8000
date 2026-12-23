"""Pengujian menyeluruh SOBAT DINKES: RAG anti-halusinasi, keamanan, regulasi, dan ekspor Excel."""

import io
import os
from pathlib import Path

import pytest
from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from openpyxl import load_workbook

# Gunakan database uji terpisah agar tidak mencemari data produksi
TEST_DB = Path("data/test_sobat_dinkes.db")
os.environ["SOBAT_DB_PATH"] = str(TEST_DB)

from app.config import ADMIN_PASSWORD, ADMIN_USERNAME, FALLBACK_NOT_FOUND_MESSAGE  # noqa: E402
from app.excel_export import EXCEL_HEADERS  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    if TEST_DB.exists():
        TEST_DB.unlink()
    with TestClient(app) as c:
        yield c
    if TEST_DB.exists():
        TEST_DB.unlink()


def get_admin_headers(client: TestClient) -> dict:
    resp = client.post("/api/admin/login", json={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD})
    assert resp.status_code == 200
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_public_endpoints_and_referensi_ingested(client: TestClient):
    h = client.get("/api/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"

    info = client.get("/api/public/info")
    assert info.status_code == 200
    data = info.json()
    assert data["verified_documents_count"] >= 1
    assert len(data["faqs"]) >= 3


def test_rag_answers_from_verified_referensi(client: TestClient):
    resp = client.post(
        "/api/chat",
        json={
            "question": "Bagaimana aturan ukuran huruf dan margin kertas pada tata naskah dinas elektronik?",
            "kanal_pertanyaan": "Web",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["found"] is True
    assert data["dasar_hukum"] != ""
    assert len(data["citations"]) >= 1
    assert "Arial" in data["answer"] or "naskah dinas" in data["answer"].lower()


def test_rag_fallback_when_not_found_no_hallucination(client: TestClient):
    resp = client.post(
        "/api/chat",
        json={"question": "Berapa tarif parkir roket luar angkasa di Deli Serdang tahun 2099?"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["found"] is False
    assert data["answer"] == FALLBACK_NOT_FOUND_MESSAGE
    assert data["dasar_hukum"] == ""


def test_pii_protection_sanitizes_nik(client: TestClient):
    resp = client.post(
        "/api/chat",
        json={"question": "Tolong cek NIK saya 1207261234567890 apakah BPJS aktif"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["found"] is False
    assert "privasi" in data["answer"].lower()

    headers = get_admin_headers(client)
    q_resp = client.get("/api/admin/questions", headers=headers)
    assert q_resp.status_code == 200
    questions_text = " ".join(item["isi_pertanyaan"] for item in q_resp.json()["items"])
    assert "1207261234567890" not in questions_text
    assert "[DATA-PRIBADI-DISAMARKAN]" in questions_text


def test_admin_auth_required(client: TestClient):
    assert client.get("/api/admin/dashboard").status_code == 401
    assert client.get("/api/admin/export-excel").status_code == 401
    assert client.get("/api/admin/regulations").status_code == 401


def test_regulation_upload_verify_and_revoke_flow(client: TestClient):
    headers = get_admin_headers(client)

    # Buat berkas Word (.docx) uji
    doc = DocxDocument()
    doc.add_paragraph(
        "Pasal 7 Ayat (1): Layanan Antrean Online Puskesmas Kabupaten Deli Serdang "
        "dibuka setiap hari kerja pukul 07.30 WIB melalui aplikasi resmi Dinas Kesehatan."
    )
    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)

    # 1. Unggah sebagai Belum Diverifikasi -> chatbot TIDAK boleh menjadikannya sumber
    up = client.post(
        "/api/admin/regulations",
        headers=headers,
        data={
            "nama_peraturan": "SOP Antrean Online Puskesmas Uji",
            "nomor_peraturan": "999",
            "tahun_peraturan": "2026",
            "jenis_dokumen": "SOP / Dokumen Resmi",
            "perangkat_daerah": "Dinas Kesehatan Kabupaten Deli Serdang",
            "tanggal_berlaku": "2026-01-10",
            "status_peraturan": "Berlaku",
            "status_verifikasi": "Belum Diverifikasi",
        },
        files={"file": ("sop_antrean_uji.docx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert up.status_code == 200
    reg_id = up.json()["id"]

    c1 = client.post("/api/chat", json={"question": "Jam berapa layanan antrean online puskesmas dibuka?"})
    assert c1.status_code == 200
    assert "SOP Antrean Online Puskesmas Uji" not in c1.json()["dasar_hukum"]

    # 2. Verifikasi regulasi -> chatbot HARUS bisa menjawab dari dokumen tersebut
    ver = client.patch(
        f"/api/admin/regulations/{reg_id}",
        headers=headers,
        json={"status_verifikasi": "Terverifikasi"},
    )
    assert ver.status_code == 200

    c2 = client.post("/api/chat", json={"question": "Jam berapa layanan antrean online puskesmas dibuka?"})
    assert c2.status_code == 200
    assert c2.json()["found"] is True
    assert "07.30" in c2.json()["answer"]
    assert "SOP Antrean Online Puskesmas Uji" in c2.json()["dasar_hukum"]

    # 3. Nonaktifkan / Cabut -> chatbot TIDAK boleh memakainya lagi
    rev = client.patch(
        f"/api/admin/regulations/{reg_id}",
        headers=headers,
        json={"status_peraturan": "Dicabut", "is_active": 0},
    )
    assert rev.status_code == 200

    c3 = client.post("/api/chat", json={"question": "Jam berapa layanan antrean online puskesmas dibuka?"})
    assert c3.status_code == 200
    assert "SOP Antrean Online Puskesmas Uji" not in c3.json()["dasar_hukum"]


def test_excel_export_columns_and_sheets(client: TestClient):
    headers = get_admin_headers(client)
    resp = client.get("/api/admin/export-excel", headers=headers)
    assert resp.status_code == 200
    assert "spreadsheetml.sheet" in resp.headers["content-type"]

    wb = load_workbook(io.BytesIO(resp.content))
    assert "Rekapitulasi Pertanyaan" in wb.sheetnames
    assert "Ringkasan & Grafik" in wb.sheetnames

    ws = wb["Rekapitulasi Pertanyaan"]
    actual_headers = [ws.cell(row=1, column=i).value for i in range(1, 16)]
    assert actual_headers == EXCEL_HEADERS
    assert ws.max_row >= 2
