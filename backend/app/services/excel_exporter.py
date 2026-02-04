from __future__ import annotations

from io import BytesIO
from typing import Dict, List, Tuple

from openpyxl import load_workbook
from openpyxl.styles import PatternFill, Border, Side


PALETTE = [
    "FFF4B3",
    "CDEFFF",
    "E7D4FF",
    "D7FBE8",
    "FFE1CC",
    "FFD6E7",
    "D9F1FF",
    "E6FFCC",
    "FBE4FF",
    "FFF0C9",
]


def _fill(color: str) -> PatternFill:
    return PatternFill(start_color=color, end_color=color, fill_type="solid")


def _apply_row_fill(ws, row_idx: int, fill: PatternFill) -> None:
    for cell in ws[row_idx]:
        cell.fill = fill


def _apply_row_border(ws, row_idx: int, border: Border) -> None:
    for cell in ws[row_idx]:
        cell.border = border


def _ensure_freeze_filter(ws) -> None:
    if ws.freeze_panes is None:
        ws.freeze_panes = "A2"
    if not ws.auto_filter.ref and ws.max_row >= 1 and ws.max_column >= 1:
        ws.auto_filter.ref = ws.dimensions


def _header_map(ws) -> Dict[str, int]:
    header = {}
    for col_idx in range(1, ws.max_column + 1):
        value = ws.cell(row=1, column=col_idx).value
        if value is None:
            continue
        header[str(value).strip()] = col_idx
    return header


def _build_index(
    ws,
    id_col: str,
    ref_col: str | None,
) -> Tuple[Dict[str, List[int]], Dict[str, List[int]], Dict[int, str]]:
    header = _header_map(ws)
    if id_col not in header:
        raise ValueError(f"Falta columna '{id_col}' en hoja '{ws.title}'")
    if ref_col and ref_col not in header:
        raise ValueError(f"Falta columna '{ref_col}' en hoja '{ws.title}'")

    id_idx = header[id_col]
    ref_idx = header.get(ref_col) if ref_col else None

    rows_by_id: Dict[str, List[int]] = {}
    rows_by_ref: Dict[str, List[int]] = {}
    row_to_id: Dict[int, str] = {}
    for row in range(2, ws.max_row + 1):
        id_val = ws.cell(row=row, column=id_idx).value
        if id_val is not None and str(id_val).strip() != "":
            key = str(id_val).strip()
            rows_by_id.setdefault(key, []).append(row)
            row_to_id[row] = key
        if ref_idx:
            ref_val = ws.cell(row=row, column=ref_idx).value
            if ref_val is not None and str(ref_val).strip() != "":
                ref_key = str(ref_val).strip()
                rows_by_ref.setdefault(ref_key, []).append(row)
    return rows_by_id, rows_by_ref, row_to_id


def build_investigation_workbook(
    file_obj,
    color_groups: List[Dict],
    reference_conflicts: List[Dict],
    overlaps: List[Dict] | None = None,
) -> BytesIO:
    wb = load_workbook(file_obj)

    liquidaciones_ws = wb["Liquidaciones"] if "Liquidaciones" in wb.sheetnames else None
    ventas_ws = wb["Ventas"] if "Ventas" in wb.sheetnames else None

    group_fill_map: Dict[str, PatternFill] = {}
    for idx, group in enumerate(color_groups):
        key = group.get("color_key") or group.get("group_id") or f"group_{idx}"
        color = (group.get("color") or "").lstrip("#")
        if not color:
            color = PALETTE[idx % len(PALETTE)]
        group_fill_map[key] = _fill(color)

    mismatch_border = Border(
        left=Side(style="medium", color="FF8C00"),
        right=Side(style="medium", color="FF8C00"),
        top=Side(style="medium", color="FF8C00"),
        bottom=Side(style="medium", color="FF8C00"),
    )
    conflict_border = Border(
        left=Side(style="thick", color="FF0000"),
        right=Side(style="thick", color="FF0000"),
        top=Side(style="thick", color="FF0000"),
        bottom=Side(style="thick", color="FF0000"),
    )

    overlaps = overlaps or []
    overlaps_index = {(o.get("sheet"), o.get("row")): o for o in overlaps}

    if liquidaciones_ws:
        _ensure_freeze_filter(liquidaciones_ws)
        liq_rows_by_id, liq_rows_by_ref, liq_row_to_id = _build_index(
            liquidaciones_ws,
            "Id Liquidación",
            "Referencia",
        )
        painted_liq: Dict[int, str] = {}
        for group in color_groups:
            group_key = group.get("color_key") or group.get("group_id")
            fill = group_fill_map.get(group_key)
            liquidaciones_ids = group.get("liquidaciones_ids") or []
            ref_err = group.get("referencia_origen") or group.get("ventas_match_ref")
            rows = []
            for liq_id in liquidaciones_ids:
                rows.extend(liq_rows_by_id.get(str(liq_id), []))
            if ref_err:
                rows.extend(liq_rows_by_ref.get(str(ref_err), []))
            for row_idx in rows:
                if row_idx in painted_liq and painted_liq[row_idx] != group_key:
                    overlaps_index.setdefault(("Liquidaciones", row_idx), {
                        "sheet": "Liquidaciones",
                        "row": row_idx,
                        "id": liq_row_to_id.get(row_idx),
                        "groups": [painted_liq[row_idx], group_key],
                    })
                    _apply_row_border(liquidaciones_ws, row_idx, conflict_border)
                    continue
                painted_liq[row_idx] = group_key
                _apply_row_fill(liquidaciones_ws, row_idx, fill)

    if ventas_ws:
        _ensure_freeze_filter(ventas_ws)
        ven_rows_by_id, ven_rows_by_ref, ven_row_to_id = _build_index(
            ventas_ws,
            "Liquidación - ID",
            "Liquidación - Referencia",
        )
        painted_ven: Dict[int, str] = {}
        for group in color_groups:
            group_key = group.get("color_key") or group.get("group_id")
            fill = group_fill_map.get(group_key)
            liq_match_id = group.get("ventas_match_id")
            ref_match = group.get("ventas_match_ref")
            rows = []
            if liq_match_id:
                rows.extend(ven_rows_by_id.get(str(liq_match_id), []))
            if ref_match:
                rows.extend(ven_rows_by_ref.get(str(ref_match), []))
            for row_idx in rows:
                if row_idx in painted_ven and painted_ven[row_idx] != group_key:
                    overlaps_index.setdefault(("Ventas", row_idx), {
                        "sheet": "Ventas",
                        "row": row_idx,
                        "id": ven_row_to_id.get(row_idx),
                        "groups": [painted_ven[row_idx], group_key],
                    })
                    _apply_row_border(ventas_ws, row_idx, conflict_border)
                    continue
                painted_ven[row_idx] = group_key
                _apply_row_fill(ventas_ws, row_idx, fill)

        for conflict in reference_conflicts:
            for row_idx in conflict.get("rows_ventas", []):
                _apply_row_border(ventas_ws, row_idx, conflict_border)

    if overlaps_index:
        for overlap in overlaps_index.values():
            if overlap.get("sheet") == "Liquidaciones" and liquidaciones_ws:
                _apply_row_border(liquidaciones_ws, overlap.get("row"), conflict_border)
            if overlap.get("sheet") == "Ventas" and ventas_ws:
                _apply_row_border(ventas_ws, overlap.get("row"), conflict_border)

    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return output
