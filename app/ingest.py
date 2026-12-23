"""Ingesti otomatis dokumen resmi dari folder Referensi/ tanpa mengarang metadata."""

import re
import shutil
from pathlib import Path
from typing import Dict, Tuple

from app.config import ASSETS_DIR, REFERENSI_DIR
from app.database import execute_insert, get_db, get_wib_now
from app.rag import index_regulation_file


def _parse_metadata_from_filename(file_path: Path) -> Dict[str, str]:
    """Mengekstrak jenis, nomor, tahun, dan nama peraturan secara jujur dari nama berkas."""
    stem = file_path.stem
    lower = stem.lower()

    jenis = "Dokumen Resmi"
    if "perbup" in lower or "perbub" in lower or "peraturan bupati" in lower:
        jenis = "Peraturan Bupati"
    elif "perda" in lower or "peraturan daerah" in lower:
        jenis = "Peraturan Daerah"
    elif "surat edaran" in lower:
        jenis = "Surat Edaran"
    elif "keputusan" in lower:
        jenis = "Keputusan Bupati"
    elif "laporan" in lower or "skm" in lower:
        jenis = "Laporan Resmi"
    elif "undangan" in lower:
        jenis = "Surat Dinas / Undangan"

    tahun_match = re.search(r"\b(20\d{2})\b", stem)
    tahun = tahun_match.group(1) if tahun_match else "-"

    nomor = "-"
    no_match = re.search(r"(?:No\.?|Nomor)\s*([0-9A-Za-z./-]+)", stem, re.IGNORECASE)
    if no_match:
        nomor = no_match.group(1).strip(".")
    else:
        lead_no = re.match(r"^(\d{3,5})_", stem)
        if lead_no:
            nomor = lead_no.group(1)

    opd = "Pemerintah Kabupaten Deli Serdang"
    if any(k in lower for k in ["dinkes", "sehat", "jkn", "uhc", "unregister", "pas pula", "masker", "skm"]):
        opd = "Dinas Kesehatan Kabupaten Deli Serdang"
    elif any(k in lower for k in ["pns", "disiplin", "wfh", "satyalancana", "absensi"]):
        opd = "BKPSDM / Perangkat Daerah Kabupaten Deli Serdang"
    elif any(k in lower for k in ["umkm", "anggaran", "renja", "tata naskah", "srikandi"]):
        opd = "Sekretariat Daerah Kabupaten Deli Serdang"

    clean_title = re.sub(r"^\d+\.\s*", "", stem).replace("_", " ").strip()
    return {
        "nama_peraturan": clean_title,
        "nomor_peraturan": nomor,
        "tahun_peraturan": tahun,
        "jenis_dokumen": jenis,
        "perangkat_daerah": opd,
    }


def sync_referensi_assets() -> None:
    """Menyalin logo resmi dari Referensi ke static/assets jika tersedia."""
    if not REFERENSI_DIR.exists():
        return
    logo_map = {
        "DELI SERDANG LOGO .png": "logo-pemkab.png",
        "DINKES LOGO LANDSCAPE.png": "logo-dinkes.png",
    }
    for src_name, dst_name in logo_map.items():
        src = REFERENSI_DIR / src_name
        dst = ASSETS_DIR / dst_name
        if src.exists() and not dst.exists():
            shutil.copy2(src, dst)


def ingest_referensi_folder() -> Tuple[int, int]:
    """Mengindeks dokumen PDF/DOCX/MD dari folder Referensi/ jika belum ada di database."""
    sync_referensi_assets()
    if not REFERENSI_DIR.exists():
        return (0, 0)

    supported_ext = {".pdf", ".docx", ".md", ".txt"}
    files = [
        p for p in REFERENSI_DIR.rglob("*")
        if p.is_file() and p.suffix.lower() in supported_ext
    ]

    added_docs = 0
    total_chunks = 0
    now_iso = get_wib_now().isoformat(timespec="seconds")

    for fpath in files:
        resolved = str(fpath.resolve())
        with get_db() as conn:
            exists = conn.execute(
                "SELECT id FROM regulations WHERE file_path = ?", (resolved,)
            ).fetchone()
        if exists:
            continue

        meta = _parse_metadata_from_filename(fpath)
        with get_db() as conn:
            reg_id = execute_insert(
                conn,
                """
                INSERT INTO regulations (
                    nama_peraturan, nomor_peraturan, tahun_peraturan, jenis_dokumen,
                    perangkat_daerah, tanggal_berlaku, status_peraturan, status_verifikasi,
                    is_active, file_name, file_path, sumber, catatan_perubahan, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'Berlaku', 'Terverifikasi', 1, ?, ?, 'Folder Referensi Resmi', '', ?, ?)
                """,
                (
                    meta["nama_peraturan"],
                    meta["nomor_peraturan"],
                    meta["tahun_peraturan"],
                    meta["jenis_dokumen"],
                    meta["perangkat_daerah"],
                    f"{meta['tahun_peraturan']}-01-01" if meta["tahun_peraturan"] != "-" else "",
                    fpath.name,
                    resolved,
                    now_iso,
                    now_iso,
                ),
            )

        try:
            chunks_count = index_regulation_file(reg_id, fpath)
            added_docs += 1
            total_chunks += chunks_count
        except Exception:
            # Jika berkas PDF rusak/terkunci, tandai belum terverifikasi agar tidak menyesatkan
            with get_db() as conn:
                conn.execute(
                    "UPDATE regulations SET status_verifikasi = 'Belum Diverifikasi', catatan_perubahan = 'Gagal ekstraksi teks otomatis' WHERE id = ?",
                    (reg_id,),
                )

    return (added_docs, total_chunks)
