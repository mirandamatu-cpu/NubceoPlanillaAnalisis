from __future__ import annotations

from typing import List, Dict, Any
from io import BytesIO
import hashlib
import json
import time
from collections import OrderedDict
import pandas as pd
from fastapi import APIRouter, File, UploadFile, HTTPException, Form, Depends
from fastapi.responses import PlainTextResponse, Response

from ..services.parser import load_nubceo, load_platform
from ..services.auth import verify_credentials, issue_token, require_auth, revoke_token
from ..services.excel_exporter import build_investigation_workbook
from ..services.validation import run_step1, run_step2, build_sync_recommendation
from ..services.report_builder import build_ticket_report
from ..schemas.export import ExportIncidencesRequest, ExportReportRequest

router = APIRouter()
MAX_ANALYZE_CACHE = 5
_ANALYZE_CACHE: "OrderedDict[tuple, dict]" = OrderedDict()


def _hash_file(file_obj) -> str:
    hasher = hashlib.sha256()
    try:
        file_obj.seek(0)
    except Exception:
        pass
    while True:
        chunk = file_obj.read(1024 * 1024)
        if not chunk:
            break
        hasher.update(chunk)
    try:
        file_obj.seek(0)
    except Exception:
        pass
    return hasher.hexdigest()


def _cache_get(key: tuple) -> dict | None:
    cached = _ANALYZE_CACHE.get(key)
    if cached is None:
        return None
    _ANALYZE_CACHE.move_to_end(key)
    return cached


def _cache_set(key: tuple, value: dict) -> None:
    _ANALYZE_CACHE[key] = value
    _ANALYZE_CACHE.move_to_end(key)
    while len(_ANALYZE_CACHE) > MAX_ANALYZE_CACHE:
        _ANALYZE_CACHE.popitem(last=False)


def build_color_groups_from_incidences(step1_report: Dict[str, Any], nubceo: Dict[str, pd.DataFrame]) -> Dict[str, Any]:
    incidences = step1_report.get("incidences", []) or []
    liquidaciones = nubceo.get("Liquidaciones")
    ventas = nubceo.get("Ventas")

    if liquidaciones is None or ventas is None or liquidaciones.empty or ventas.empty:
        return {"color_groups": [], "overlaps": [], "reference_conflicts": []}

    liq_id_col = "Id Liquidación"
    liq_ref_col = "Referencia"
    ven_liq_id_col = "Liquidación - ID"
    ven_ref_col = "Liquidación - Referencia"

    if liq_id_col not in liquidaciones.columns or liq_ref_col not in liquidaciones.columns:
        return {"color_groups": [], "overlaps": [], "reference_conflicts": []}
    if ven_liq_id_col not in ventas.columns or ven_ref_col not in ventas.columns:
        return {"color_groups": [], "overlaps": [], "reference_conflicts": []}

    liq_id_to_ref: Dict[str, str | None] = {}
    for _, row in liquidaciones.iterrows():
        liq_id = str(row.get(liq_id_col))
        if liq_id in liq_id_to_ref:
            continue
        ref_val = row.get(liq_ref_col)
        ref = None if pd.isna(ref_val) or str(ref_val).strip() == "" else str(ref_val)
        liq_id_to_ref[liq_id] = ref

    ref_to_liq_ids: Dict[str, set] = {}
    for _, row in liquidaciones.iterrows():
        ref_val = row.get(liq_ref_col)
        ref = None if pd.isna(ref_val) or str(ref_val).strip() == "" else str(ref_val)
        if not ref:
            continue
        liq_id = str(row.get(liq_id_col))
        ref_to_liq_ids.setdefault(ref, set()).add(liq_id)

    unique_liq_ids: List[str] = []
    seen = set()
    for inc in incidences:
        liq_id = inc.get("id_liquidacion")
        if not liq_id:
            continue
        for part in str(liq_id).split(","):
            part = part.strip()
            if not part or part in seen:
                continue
            seen.add(part)
            unique_liq_ids.append(part)

    color_groups = []
    for idx, liq_id in enumerate(unique_liq_ids):
        ref_err = liq_id_to_ref.get(liq_id)
        liquidaciones_ids = [liq_id]
        if ref_err:
            liquidaciones_ids = sorted(ref_to_liq_ids.get(ref_err, {liq_id}))
        color_groups.append({
            "group_id": f"G{idx + 1}",
            "color_key": f"G{idx + 1}",
            "id_liquidacion_origen": liq_id,
            "referencia_origen": ref_err,
            "liquidaciones_ids": liquidaciones_ids,
            "ventas_match_id": liq_id,
            "ventas_match_ref": ref_err,
        })

    return {
        "color_groups": color_groups,
        "overlaps": [],
        "reference_conflicts": [],
    }


def _rows_to_csv(rows: List[dict]) -> str:
    if not rows:
        return ""
    headers = list(rows[0].keys())
    lines = [",".join(headers)]
    for row in rows:
        values = []
        for h in headers:
            val = row.get(h, "")
            if val is None:
                val = ""
            text = str(val).replace('"', '""')
            if "," in text or "\n" in text:
                text = f'"{text}"'
            values.append(text)
        lines.append(",".join(values))
    return "\n".join(lines)


@router.post("/api/export/incidences")
def export_incidences(payload: ExportIncidencesRequest, _: str = Depends(require_auth)):
    csv = _rows_to_csv(payload.incidences)
    headers = {"Content-Disposition": "attachment; filename=incidencias.csv"}
    return Response(content=csv, media_type="text/csv", headers=headers)

@router.post("/api/export/incidences-xlsx")
def export_incidences_xlsx(payload: ExportIncidencesRequest, _: str = Depends(require_auth)):
    output = BytesIO()
    df = pd.DataFrame(payload.incidences)
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Incidencias")
    headers = {"Content-Disposition": "attachment; filename=incidencias.xlsx"}
    return Response(
        content=output.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=headers,
    )


@router.post("/api/export/report")
def export_report(payload: ExportReportRequest, _: str = Depends(require_auth)):
    filename = payload.filename or "reporte.txt"
    headers = {"Content-Disposition": f"attachment; filename={filename}"}
    return PlainTextResponse(content=payload.text, headers=headers)


@router.post("/auth/login")
def login(username: str = Form(...), password: str = Form(...)):
    if not verify_credentials(username, password):
        raise HTTPException(status_code=401, detail="Credenciales inválidas")
    token = issue_token(username)
    return {"token": token}

@router.post("/auth/logout")
def logout(token: str = Depends(require_auth)):
    revoke_token(token)
    return {"ok": True}


@router.post("/api/export/excel")
def export_excel(
    file_nubceo: UploadFile = File(...),
    color_groups: str = Form(...),
    reference_conflicts: str = Form(...),
    overlaps: str = Form("[]"),
    _: str = Depends(require_auth),
):
    try:
        color_groups_payload = json.loads(color_groups)
        reference_conflicts_payload = json.loads(reference_conflicts)
        overlaps_payload = json.loads(overlaps) if overlaps else []
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Payload de color inválido")

    try:
        output = build_investigation_workbook(
            file_nubceo.file,
            color_groups=color_groups_payload,
            reference_conflicts=reference_conflicts_payload,
            overlaps=overlaps_payload,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    headers = {"Content-Disposition": "attachment; filename=investigacion.xlsx"}
    return Response(
        content=output.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=headers,
    )


@router.post("/api/analyze")
async def analyze(
    file_nubceo: UploadFile = File(...),
    file_platform: UploadFile | None = File(None),
    platform: str | None = Form(None),
    date_from: str | None = Form(None),
    date_to: str | None = Form(None),
    tenant: str | None = Form(None),
    pec: str | None = Form(None),
    from_customer: bool = Form(False),
    user: str | None = Form(None),
    review_datetime: str | None = Form(None),
    tolerance: float = Form(0.01),
    fee_rate_threshold: float = Form(0.15),
    outliers_n: int = Form(10),
    refunds_n: int = Form(10),
    _: str = Depends(require_auth),
):
    start = time.perf_counter()
    stage = "start analyze"

    def _elapsed() -> float:
        return time.perf_counter() - start

    try:
        print("[analyze] start analyze")
        if not file_nubceo.filename.lower().endswith(".xlsx"):
            raise HTTPException(status_code=400, detail="El archivo de Nubceo debe ser .xlsx")

        stage = "load_nubceo"
        print("[analyze] load_nubceo start")
        try:
            file_nubceo.file.seek(0)
        except Exception:
            pass
        file_hash = _hash_file(file_nubceo.file)
        platform_hash = _hash_file(file_platform.file) if file_platform else None

        cache_key = (
            file_hash,
            platform_hash,
            platform,
            date_from,
            date_to,
            tenant,
            pec,
            from_customer,
            user,
            review_datetime,
            tolerance,
            fee_rate_threshold,
            outliers_n,
            refunds_n,
        )
        cached = _cache_get(cache_key)
        if cached is not None:
            print(f"[analyze] cache hit elapsed={_elapsed():.2f}s")
            return cached

        nubceo = load_nubceo(file_nubceo.file)
        rows_by_sheet = {name: len(df) for name, df in nubceo.items()}
        print(f"[analyze] load_nubceo done { _elapsed():.2f}s rows={rows_by_sheet}")

        platform_df = None
        if file_platform:
            stage = "load_platform"
            print("[analyze] load_platform start")
            try:
                file_platform.file.seek(0)
            except Exception:
                pass
            platform_df = load_platform(file_platform.file, file_platform.filename)
            print(f"[analyze] load_platform done { _elapsed():.2f}s rows={len(platform_df)}")

        stage = "run_step1"
        print("[analyze] run_step1 start")
        step1_report, context = run_step1(
            nubceo,
            tolerance=tolerance,
            fee_rate_threshold=fee_rate_threshold,
            outliers_n=outliers_n,
            refunds_n=refunds_n,
            platform=platform,
            date_from=date_from,
            date_to=date_to,
            max_incidences=200,
            include_investigation=True,
        )
        print(f"[analyze] run_step1 end { _elapsed():.2f}s")

        stage = "run_step2"
        print("[analyze] run_step2 start")
        step2_report = run_step2(
            context["ventas"],
            platform_df=platform_df,
            tolerance=tolerance,
            platform=platform,
            nubceo_neto=step1_report.get("summary", {}).get("total_neto"),
        )
        print(f"[analyze] run_step2 end { _elapsed():.2f}s")

        meta = {
            "platform": platform,
            "date_from": date_from,
            "date_to": date_to,
            "tenant": tenant,
            "pec": pec,
            "from_customer": from_customer,
            "user": user,
            "review_datetime": review_datetime,
            "tolerance": tolerance,
            "fee_rate_threshold": fee_rate_threshold,
            "outliers_n": outliers_n,
            "refunds_n": refunds_n,
        }

        stage = "build_ticket_report"
        sync = build_sync_recommendation(step1_report, step2_report, platform)
        report_texts = build_ticket_report(meta, step1_report, step2_report, sync)
        print(f"[analyze] build_ticket_report done { _elapsed():.2f}s")

        print(f"[analyze] step1 keys={list(step1_report.keys())}")
        print(f"[analyze] incidences len={len(step1_report.get('incidences', []))}")
        print(f"[analyze] incidents len={len(step1_report.get('incidents', []))}")

        if not step1_report.get("color_groups"):
            built = build_color_groups_from_incidences(step1_report, nubceo)
            step1_report["color_groups"] = built["color_groups"]
            step1_report["overlaps"] = built["overlaps"]
            step1_report["reference_conflicts"] = built["reference_conflicts"]

        print(f"[analyze] color_groups len={len(step1_report.get('color_groups', []))}")
        for group in step1_report.get("color_groups", []):
            print(
                "[analyze] group"
                f" id={group.get('id_liquidacion_origen')}"
                f" ref={group.get('referencia_origen')}"
                f" liq_ids={len(group.get('liquidaciones_ids', []))}"
            )

        response = {
            "meta": meta,
            "step1": step1_report,
            "step2": step2_report,
            "step3": sync,
            "step4": report_texts,
            "color_groups": step1_report.get("color_groups", []),
            "overlaps": step1_report.get("overlaps", []),
            "reference_conflicts": step1_report.get("reference_conflicts", []),
        }
        _cache_set(cache_key, response)
        print(f"[analyze] return response { _elapsed():.2f}s")
        return response
    except HTTPException:
        raise
    except Exception as exc:
        elapsed = time.perf_counter() - start
        print(f"[analyze] error stage={stage} elapsed={elapsed:.1f}s error={exc}")
        raise HTTPException(
            status_code=500,
            detail=f"Falló en etapa {stage}",
        ) from exc
