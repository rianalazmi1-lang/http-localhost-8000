"""Ekspor rekapitulasi pertanyaan masyarakat ke Microsoft Excel (.xlsx) dengan format rapi & grafik."""

import io
from collections import Counter
from typing import Any, Dict, List

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

EXCEL_HEADERS = [
    "Nomor",
    "ID Pertanyaan",
    "Tanggal",
    "Waktu",
    "Nama Penanya",
    "Kanal Pertanyaan",
    "Kategori Pertanyaan",
    "Isi Pertanyaan",
    "Jawaban Chatbot",
    "Dasar Hukum atau Referensi",
    "Status Verifikasi",
    "Perlu Tindak Lanjut",
    "Perangkat Daerah Tujuan",
    "Petugas Verifikator",
    "Catatan",
]


def build_questions_excel(rows: List[Dict[str, Any]]) -> bytes:
    """Membuat berkas .xlsx dengan 2 sheet: Rekapitulasi Pertanyaan & Ringkasan Grafik."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Rekapitulasi Pertanyaan"

    header_fill = PatternFill(start_color="0F4C81", end_color="0F4C81", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    body_font = Font(name="Calibri", size=10, color="1E293B")
    alt_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    thin_border = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    ws.append(EXCEL_HEADERS)
    ws.row_dimensions[1].height = 28
    for col_idx in range(1, len(EXCEL_HEADERS) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin_border

    for idx, row in enumerate(rows, start=1):
        tindak_lanjut = "Ya" if row.get("perlu_tindak_lanjut") else "Tidak"
        record = [
            idx,
            row.get("question_uid", ""),
            row.get("tanggal", ""),
            row.get("waktu", ""),
            row.get("nama_penanya") or "-",
            row.get("kanal_pertanyaan", "Web"),
            row.get("kategori_pertanyaan", "Lainnya"),
            row.get("isi_pertanyaan", ""),
            row.get("jawaban_chatbot", ""),
            row.get("dasar_hukum") or "-",
            row.get("status_verifikasi", "Belum Diverifikasi"),
            tindak_lanjut,
            row.get("perangkat_daerah_tujuan") or "-",
            row.get("petugas_verifikator") or "-",
            row.get("catatan") or "-",
        ]
        ws.append(record)
        r_num = idx + 1
        ws.row_dimensions[r_num].height = 36
        for c_idx in range(1, len(EXCEL_HEADERS) + 1):
            c = ws.cell(row=r_num, column=c_idx)
            c.font = body_font
            c.border = thin_border
            if idx % 2 == 0:
                c.fill = alt_fill
            horiz = "center" if c_idx in (1, 2, 3, 4, 6, 11, 12) else "left"
            c.alignment = Alignment(horizontal=horiz, vertical="top", wrap_text=True)

    last_row = max(len(rows) + 1, 1)
    ws.auto_filter.ref = f"A1:O{last_row}"
    ws.freeze_panes = "A2"

    col_widths = [8, 18, 13, 10, 20, 16, 22, 42, 52, 42, 18, 18, 30, 22, 28]
    for i, width in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = width

    # Sheet 2: Ringkasan & Grafik Otomatis
    ws_sum = wb.create_sheet(title="Ringkasan & Grafik")
    ws_sum["A1"] = "REKAPITULASI OTOMATIS PERTANYAAN MASYARAKAT"
    ws_sum["A1"].font = Font(name="Calibri", size=13, bold=True, color="0F4C81")

    ws_sum["A3"] = "Kategori Pertanyaan"
    ws_sum["B3"] = "Jumlah"
    for c in (ws_sum["A3"], ws_sum["B3"]):
        c.fill = header_fill
        c.font = header_font
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = thin_border

    cat_counts = Counter(r.get("kategori_pertanyaan", "Lainnya") for r in rows)
    if not cat_counts:
        cat_counts["Belum Ada Data"] = 0

    row_ptr = 4
    for cat, cnt in cat_counts.most_common():
        ws_sum.cell(row=row_ptr, column=1, value=cat).border = thin_border
        ws_sum.cell(row=row_ptr, column=2, value=cnt).border = thin_border
        row_ptr += 1

    # Tabel Status Verifikasi
    ws_sum["D3"] = "Status Verifikasi"
    ws_sum["E3"] = "Jumlah"
    for c in (ws_sum["D3"], ws_sum["E3"]):
        c.fill = header_fill
        c.font = header_font
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = thin_border

    status_counts = Counter(r.get("status_verifikasi", "Belum Diverifikasi") for r in rows)
    if not status_counts:
        status_counts["Belum Ada Data"] = 0
    s_ptr = 4
    for st, cnt in status_counts.most_common():
        ws_sum.cell(row=s_ptr, column=4, value=st).border = thin_border
        ws_sum.cell(row=s_ptr, column=5, value=cnt).border = thin_border
        s_ptr += 1

    ws_sum.column_dimensions["A"].width = 32
    ws_sum.column_dimensions["B"].width = 14
    ws_sum.column_dimensions["D"].width = 26
    ws_sum.column_dimensions["E"].width = 14

    chart = BarChart()
    chart.type = "col"
    chart.style = 10
    chart.title = "Grafik Pertanyaan Berdasarkan Kategori"
    chart.y_axis.title = "Jumlah Pertanyaan"
    chart.x_axis.title = "Kategori"
    data_ref = Reference(ws_sum, min_col=2, min_row=3, max_row=row_ptr - 1)
    cats_ref = Reference(ws_sum, min_col=1, min_row=4, max_row=row_ptr - 1)
    chart.add_data(data_ref, titles_from_data=True)
    chart.set_categories(cats_ref)
    chart.width = 18
    chart.height = 10
    ws_sum.add_chart(chart, "A15")

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()
