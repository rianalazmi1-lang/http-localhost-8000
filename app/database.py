"""Manajemen database dual-backend (PostgreSQL untuk produksi/Vercel & SQLite untuk lokal)."""

import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator, Sequence

from app.config import DATABASE_URL, DB_PATH, IS_POSTGRES, SEED_DB_PATH


def get_wib_now() -> datetime:
    """Mengembalikan waktu saat ini dalam WIB (UTC+7)."""
    return datetime.now(timezone(timedelta(hours=7)))


class CompatConnection:
    """Pembungkus koneksi agar query ber-placeholder '?' berjalan di SQLite maupun PostgreSQL."""

    def __init__(self, raw_conn: Any, is_postgres: bool) -> None:
        self._conn = raw_conn
        self.is_postgres = is_postgres

    def _adapt_sql(self, sql: str) -> str:
        if not self.is_postgres:
            return sql
        return sql.replace("?", "%s")

    def execute(self, sql: str, params: Sequence[Any] = ()) -> Any:
        adapted = self._adapt_sql(sql)
        if self.is_postgres:
            return self._conn.execute(adapted, params)
        return self._conn.execute(adapted, params)

    def executescript(self, script: str) -> None:
        if self.is_postgres:
            for stmt in script.split(";"):
                s = stmt.strip()
                if s:
                    self._conn.execute(s)
        else:
            self._conn.executescript(script)


def execute_insert(conn: CompatConnection, sql: str, params: Sequence[Any] = ()) -> int:
    """Menjalankan INSERT dan mengembalikan ID baris yang baru dibuat."""
    if conn.is_postgres:
        adapted = conn._adapt_sql(sql.rstrip().rstrip(";")) + " RETURNING id"
        row = conn._conn.execute(adapted, params).fetchone()
        return int(row["id"])
    cur = conn.execute(sql, params)
    return int(cur.lastrowid)


@contextmanager
def get_db() -> Iterator[CompatConnection]:
    """Context manager koneksi database (PostgreSQL jika DATABASE_URL tersedia, selain itu SQLite)."""
    if IS_POSTGRES:
        import psycopg
        from psycopg.rows import dict_row

        raw = psycopg.connect(DATABASE_URL, row_factory=dict_row)
        conn = CompatConnection(raw, is_postgres=True)
        try:
            yield conn
            raw.commit()
        except Exception:
            raw.rollback()
            raise
        finally:
            raw.close()
    else:
        raw = sqlite3.connect(str(DB_PATH), check_same_thread=False)
        raw.row_factory = sqlite3.Row
        raw.execute("PRAGMA foreign_keys = ON;")
        conn = CompatConnection(raw, is_postgres=False)
        try:
            yield conn
            raw.commit()
        except Exception:
            raw.rollback()
            raise
        finally:
            raw.close()


_SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS regulations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nama_peraturan TEXT NOT NULL,
    nomor_peraturan TEXT NOT NULL DEFAULT '-',
    tahun_peraturan TEXT NOT NULL DEFAULT '-',
    jenis_dokumen TEXT NOT NULL DEFAULT 'Peraturan',
    perangkat_daerah TEXT NOT NULL DEFAULT 'Pemerintah Kabupaten Deli Serdang',
    tanggal_berlaku TEXT DEFAULT '',
    status_peraturan TEXT NOT NULL DEFAULT 'Berlaku',
    status_verifikasi TEXT NOT NULL DEFAULT 'Belum Diverifikasi',
    is_active INTEGER NOT NULL DEFAULT 1,
    file_name TEXT NOT NULL,
    file_path TEXT NOT NULL,
    sumber TEXT NOT NULL DEFAULT 'Unggahan Admin',
    catatan_perubahan TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS regulation_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    regulation_id INTEGER NOT NULL,
    chunk_index INTEGER NOT NULL,
    page_number INTEGER DEFAULT 1,
    pasal_ref TEXT DEFAULT '',
    content TEXT NOT NULL,
    FOREIGN KEY (regulation_id) REFERENCES regulations(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_chunks_reg_id ON regulation_chunks(regulation_id);

CREATE TABLE IF NOT EXISTS questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question_uid TEXT NOT NULL UNIQUE,
    session_id TEXT NOT NULL,
    tanggal TEXT NOT NULL,
    waktu TEXT NOT NULL,
    created_at TEXT NOT NULL,
    nama_penanya TEXT DEFAULT '',
    kanal_pertanyaan TEXT NOT NULL DEFAULT 'Web',
    kategori_pertanyaan TEXT NOT NULL DEFAULT 'Lainnya',
    isi_pertanyaan TEXT NOT NULL,
    jawaban_chatbot TEXT NOT NULL,
    dasar_hukum TEXT DEFAULT '',
    status_verifikasi TEXT NOT NULL DEFAULT 'Belum Diverifikasi',
    belum_terjawab INTEGER NOT NULL DEFAULT 0,
    perlu_tindak_lanjut INTEGER NOT NULL DEFAULT 0,
    perangkat_daerah_tujuan TEXT DEFAULT '',
    petugas_verifikator TEXT DEFAULT '',
    catatan TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_questions_tanggal ON questions(tanggal);
CREATE INDEX IF NOT EXISTS idx_questions_kategori ON questions(kategori_pertanyaan);

CREATE TABLE IF NOT EXISTS activity_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL,
    action TEXT NOT NULL,
    target_type TEXT DEFAULT '',
    target_id TEXT DEFAULT '',
    detail TEXT DEFAULT '',
    ip_address TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

_POSTGRES_SCHEMA = """
CREATE TABLE IF NOT EXISTS regulations (
    id SERIAL PRIMARY KEY,
    nama_peraturan TEXT NOT NULL,
    nomor_peraturan TEXT NOT NULL DEFAULT '-',
    tahun_peraturan TEXT NOT NULL DEFAULT '-',
    jenis_dokumen TEXT NOT NULL DEFAULT 'Peraturan',
    perangkat_daerah TEXT NOT NULL DEFAULT 'Pemerintah Kabupaten Deli Serdang',
    tanggal_berlaku TEXT DEFAULT '',
    status_peraturan TEXT NOT NULL DEFAULT 'Berlaku',
    status_verifikasi TEXT NOT NULL DEFAULT 'Belum Diverifikasi',
    is_active INTEGER NOT NULL DEFAULT 1,
    file_name TEXT NOT NULL,
    file_path TEXT NOT NULL,
    sumber TEXT NOT NULL DEFAULT 'Unggahan Admin',
    catatan_perubahan TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS regulation_chunks (
    id SERIAL PRIMARY KEY,
    regulation_id INTEGER NOT NULL REFERENCES regulations(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    page_number INTEGER DEFAULT 1,
    pasal_ref TEXT DEFAULT '',
    content TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chunks_reg_id ON regulation_chunks(regulation_id);

CREATE TABLE IF NOT EXISTS questions (
    id SERIAL PRIMARY KEY,
    question_uid TEXT NOT NULL UNIQUE,
    session_id TEXT NOT NULL,
    tanggal TEXT NOT NULL,
    waktu TEXT NOT NULL,
    created_at TEXT NOT NULL,
    nama_penanya TEXT DEFAULT '',
    kanal_pertanyaan TEXT NOT NULL DEFAULT 'Web',
    kategori_pertanyaan TEXT NOT NULL DEFAULT 'Lainnya',
    isi_pertanyaan TEXT NOT NULL,
    jawaban_chatbot TEXT NOT NULL,
    dasar_hukum TEXT DEFAULT '',
    status_verifikasi TEXT NOT NULL DEFAULT 'Belum Diverifikasi',
    belum_terjawab INTEGER NOT NULL DEFAULT 0,
    perlu_tindak_lanjut INTEGER NOT NULL DEFAULT 0,
    perangkat_daerah_tujuan TEXT DEFAULT '',
    petugas_verifikator TEXT DEFAULT '',
    catatan TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_questions_tanggal ON questions(tanggal);
CREATE INDEX IF NOT EXISTS idx_questions_kategori ON questions(kategori_pertanyaan);

CREATE TABLE IF NOT EXISTS activity_logs (
    id SERIAL PRIMARY KEY,
    username TEXT NOT NULL,
    action TEXT NOT NULL,
    target_type TEXT DEFAULT '',
    target_id TEXT DEFAULT '',
    detail TEXT DEFAULT '',
    ip_address TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def _seed_postgres_from_local_seed(conn: CompatConnection) -> None:
    """Menyalin regulasi & chunk dari seed_sobat_dinkes.db ke PostgreSQL jika masih kosong."""
    if not SEED_DB_PATH.exists():
        return
    count = conn.execute("SELECT COUNT(*) AS c FROM regulations").fetchone()["c"]
    if count > 0:
        return

    src = sqlite3.connect(str(SEED_DB_PATH))
    src.row_factory = sqlite3.Row
    try:
        regs = src.execute("SELECT * FROM regulations ORDER BY id ASC").fetchall()
        id_map: dict[int, int] = {}
        for r in regs:
            new_id = execute_insert(
                conn,
                """
                INSERT INTO regulations (
                    nama_peraturan, nomor_peraturan, tahun_peraturan, jenis_dokumen,
                    perangkat_daerah, tanggal_berlaku, status_peraturan, status_verifikasi,
                    is_active, file_name, file_path, sumber, catatan_perubahan, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    r["nama_peraturan"],
                    r["nomor_peraturan"],
                    r["tahun_peraturan"],
                    r["jenis_dokumen"],
                    r["perangkat_daerah"],
                    r["tanggal_berlaku"],
                    r["status_peraturan"],
                    r["status_verifikasi"],
                    r["is_active"],
                    r["file_name"],
                    r["file_path"],
                    r["sumber"],
                    r["catatan_perubahan"],
                    r["created_at"],
                    r["updated_at"],
                ),
            )
            id_map[int(r["id"])] = new_id

        chunks = src.execute("SELECT * FROM regulation_chunks ORDER BY id ASC").fetchall()
        for ch in chunks:
            mapped_reg_id = id_map.get(int(ch["regulation_id"]))
            if not mapped_reg_id:
                continue
            conn.execute(
                """
                INSERT INTO regulation_chunks (regulation_id, chunk_index, page_number, pasal_ref, content)
                VALUES (?, ?, ?, ?, ?)
                """,
                (mapped_reg_id, ch["chunk_index"], ch["page_number"], ch["pasal_ref"], ch["content"]),
            )
    finally:
        src.close()


def init_db() -> None:
    """Membuat skema tabel di PostgreSQL atau SQLite, serta menyalin seed data bila kosong."""
    if not IS_POSTGRES:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        if not DB_PATH.exists() and SEED_DB_PATH.exists():
            shutil.copy2(SEED_DB_PATH, DB_PATH)

    with get_db() as conn:
        conn.executescript(_POSTGRES_SCHEMA if IS_POSTGRES else _SQLITE_SCHEMA)
        if IS_POSTGRES:
            _seed_postgres_from_local_seed(conn)


def log_admin_activity(
    conn: CompatConnection,
    username: str,
    action: str,
    target_type: str = "",
    target_id: str = "",
    detail: str = "",
    ip_address: str = "",
) -> None:
    """Mencatat aktivitas administrator ke tabel audit."""
    now_iso = get_wib_now().isoformat(timespec="seconds")
    conn.execute(
        """
        INSERT INTO activity_logs (username, action, target_type, target_id, detail, ip_address, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (username, action, target_type, str(target_id), detail, ip_address, now_iso),
    )


def apply_retention_policy(days: int) -> int:
    """Menghapus riwayat pertanyaan yang lebih tua dari batas retensi (hari)."""
    if days <= 0:
        return 0
    cutoff = (get_wib_now() - timedelta(days=days)).strftime("%Y-%m-%d")
    with get_db() as conn:
        cur = conn.execute("DELETE FROM questions WHERE tanggal < ?", (cutoff,))
        return cur.rowcount
