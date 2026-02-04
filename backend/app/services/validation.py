from __future__ import annotations

from typing import Dict, List, Any, Tuple
from datetime import datetime
import pandas as pd
import numpy as np


def _to_number(series: pd.Series) -> pd.Series:
    text = series.astype(str).str.strip()
    text = text.replace({"": np.nan, "nan": np.nan, "None": np.nan})

    mask_both = text.str.contains(",", na=False) & text.str.contains(".", na=False)
    if mask_both.any():
        text.loc[mask_both] = (
            text.loc[mask_both]
            .str.replace(".", "", regex=False)
            .str.replace(",", ".", regex=False)
        )

    mask_comma = text.str.contains(",", na=False) & ~mask_both
    if mask_comma.any():
        text.loc[mask_comma] = text.loc[mask_comma].str.replace(",", ".", regex=False)

    return pd.to_numeric(text, errors="coerce")


def _to_date(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series, errors="coerce", dayfirst=True).dt.date


def _normalize_tipo(series: pd.Series) -> pd.Series:
    return (
        series.fillna("")
        .astype(str)
        .str.strip()
        .str.lower()
        .str.replace("ó", "o", regex=False)
    )


def _ensure_columns(df: pd.DataFrame, columns: List[str]) -> pd.DataFrame:
    df = df.copy()
    for col in columns:
        if col not in df.columns:
            df[col] = np.nan
    return df


def _diff(expected: Any, actual: Any) -> float | None:
    if expected is None or actual is None:
        return None
    try:
        return round(float(actual) - float(expected), 2)
    except Exception:
        return None


def _add_incidence(incidences: List[Dict[str, Any]], **payload):
    incidences.append(payload)


def _rule_meta(code: str) -> Dict[str, str]:
    mapping = {
        "R1": {
            "hipotesis": "Cálculo neto inconsistente",
            "accion": "Revisar cálculo neto e impuestos/deducciones",
        },
        "R2": {
            "hipotesis": "Detalle de impuestos incompleto o duplicado",
            "accion": "Revisar impuestos asociados o ejecutar sync",
        },
        "R3": {
            "hipotesis": "Detalle de deducciones incompleto o duplicado",
            "accion": "Revisar deducciones asociadas o ejecutar sync",
        },
        "R4": {
            "hipotesis": "Ventas faltantes/duplicadas o devoluciones cruzadas",
            "accion": "Comparar ventas por Id Liquidación y revisar sync",
        },
        "R4T": {
            "hipotesis": "Totales globales desalineados",
            "accion": "Comparar sumas globales de ventas vs liquidaciones",
        },
        "R5": {
            "hipotesis": "Venta huérfana sin liquidación",
            "accion": "Asignar liquidación correspondiente o sync",
        },
        "R6": {
            "hipotesis": "Liquidación sin ventas",
            "accion": "Revisar liquidación y ejecutar sync",
        },
        "DUP_VENTA": {
            "hipotesis": "Duplicado de venta",
            "accion": "Validar origen del duplicado",
        },
        "DUP_LIQ": {
            "hipotesis": "Duplicado de liquidación",
            "accion": "Revisar export de liquidaciones",
        },
        "SIGNOS": {
            "hipotesis": "Signo invertido",
            "accion": "Revisar tipo y signo de operación",
        },
        "OUTLIER": {
            "hipotesis": "Fee/retenciones inusuales",
            "accion": "Verificar comisiones/devoluciones",
        },
    }
    return mapping.get(code, {"hipotesis": "", "accion": ""})


def run_step1(
    dataframes: Dict[str, pd.DataFrame],
    tolerance: float,
    fee_rate_threshold: float,
    outliers_n: int,
    refunds_n: int,
    platform: str | None,
    date_from: str | None,
    date_to: str | None,
    max_incidences: int = 200,
    include_investigation: bool = True,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    liq = dataframes["Liquidaciones"].copy()
    imp = dataframes.get("Impuestos", pd.DataFrame()).copy()
    ded = dataframes.get("Deducciones", pd.DataFrame()).copy()
    ven = dataframes["Ventas"].copy()

    liq = _ensure_columns(liq, ["Total de Impuestos", "Total de Deducciones", "Referencia", "Plataforma"])
    ven = _ensure_columns(ven, ["Referencia", "Liquidación - Referencia"])

    liq["Monto Bruto"] = _to_number(liq["Monto Bruto"])
    liq["Monto Neto"] = _to_number(liq["Monto Neto"])
    liq["Total de Impuestos"] = _to_number(liq["Total de Impuestos"])
    liq["Total de Deducciones"] = _to_number(liq["Total de Deducciones"])
    liq["Liquidación - Fecha"] = _to_date(liq["Liquidación - Fecha"])

    if not imp.empty:
        imp["Monto Neto"] = _to_number(imp["Monto Neto"])

    if not ded.empty:
        ded["Monto Neto"] = _to_number(ded["Monto Neto"])

    ven["Monto Bruto"] = _to_number(ven["Monto Bruto"])
    ven["Tipo"] = _normalize_tipo(ven["Tipo"])
    ventas_ref_col = "Liquidación - Referencia" if "Liquidación - Referencia" in ven.columns else None

    # Filters
    if platform:
        if "Plataforma" in liq.columns:
            liq = liq[liq["Plataforma"].astype(str) == platform]

    if date_from:
        try:
            df = datetime.strptime(date_from, "%Y-%m-%d").date()
            liq = liq[liq["Liquidación - Fecha"] >= df]
        except ValueError:
            pass

    if date_to:
        try:
            dt = datetime.strptime(date_to, "%Y-%m-%d").date()
            liq = liq[liq["Liquidación - Fecha"] <= dt]
        except ValueError:
            pass

    # --- Nuevo análisis validado (sin falsos positivos) ---
    liq["Id Liquidación"] = liq["Id Liquidación"].astype(str).str.strip()
    liq["Referencia"] = liq["Referencia"].astype(str).str.strip()
    ven["Liquidación - ID"] = ven["Liquidación - ID"].astype(str).str.strip()
    if "Liquidación - Referencia" in ven.columns:
        ven["Liquidación - Referencia"] = ven["Liquidación - Referencia"].astype(str).str.strip()

    liq_ids = set(liq["Id Liquidación"].dropna().astype(str))
    if not imp.empty:
        imp = imp[imp["Id Liquidación"].astype(str).isin(liq_ids)]
    if not ded.empty:
        ded = ded[ded["Id Liquidación"].astype(str).isin(liq_ids)]

    ven_in_scope = ven[ven["Liquidación - ID"].astype(str).isin(liq_ids)]

    incidences: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {}

    def _append_from_df(df: pd.DataFrame, build) -> None:
        remaining = max_incidences - len(incidences)
        if remaining <= 0 or df.empty:
            return
        for row in df.head(remaining).to_dict("records"):
            incidences.append(build(row))

    # Check 1: fórmula por fila
    formula_components = liq[["Monto Bruto", "Total de Impuestos", "Total de Deducciones", "Monto Neto"]]
    mask_formula_ready = formula_components.notna().all(axis=1)
    formula_diff = liq["Monto Bruto"] - liq["Total de Impuestos"] - liq["Total de Deducciones"] - liq["Monto Neto"]
    mask_formula_fail = mask_formula_ready & (formula_diff.abs() > tolerance)
    counts["FORMULA_NO_CIERRA"] = int(mask_formula_fail.sum())

    df_formula = liq.loc[mask_formula_fail, ["Id Liquidación", "Referencia", "Monto Bruto", "Monto Neto"]].copy()
    df_formula["diff"] = formula_diff.loc[mask_formula_fail]
    _append_from_df(
        df_formula,
        lambda r: {
            "severidad": "ERROR",
            "regla": "FORMULA_NO_CIERRA",
            "entidad": "Liquidación",
            "plataforma": platform,
            "id_liquidacion": str(r["Id Liquidación"]),
            "referencia": r.get("Referencia"),
            "id_venta": None,
            "campo": "Formula",
            "esperado": 0,
            "actual": round(float(r["diff"]), 2),
            "diferencia": round(float(r["diff"]), 2),
            "hipotesis": "Bruto - Impuestos - Deducciones - Neto != 0",
            "accion_sugerida": "Revisar cálculo neto y cargos",
            "bruto_liq": round(float(r["Monto Bruto"]), 2) if not pd.isna(r["Monto Bruto"]) else None,
            "bruto_ventas_sum": None,
            "diff": round(float(r["diff"]), 2),
        },
    )

    # Check 2: total bruto global (solo info)
    total_bruto_liq = float(liq["Monto Bruto"].sum(skipna=True)) if not liq.empty else 0
    total_bruto_ventas = float(ven_in_scope["Monto Bruto"].sum(skipna=True)) if not ven_in_scope.empty else 0

    # Check 3: por ID (principal)
    ventas_sum = ven_in_scope.groupby("Liquidación - ID")["Monto Bruto"].sum() if not ven_in_scope.empty else pd.Series(dtype=float)
    liq_ventas = liq[["Id Liquidación", "Monto Bruto", "Referencia"]].merge(
        ventas_sum.rename("ventas_sum"),
        left_on="Id Liquidación",
        right_index=True,
        how="left",
    )
    liq_ventas["ventas_sum"] = liq_ventas["ventas_sum"].fillna(0)
    liq_ventas["diff"] = liq_ventas["Monto Bruto"] - liq_ventas["ventas_sum"]
    mask_id_fail = liq_ventas["diff"].abs() > tolerance
    counts["BRUTO_X_ID"] = int(mask_id_fail.sum())

    df_id = liq_ventas.loc[mask_id_fail, ["Id Liquidación", "Referencia", "Monto Bruto", "ventas_sum", "diff"]]
    _append_from_df(
        df_id,
        lambda r: {
            "severidad": "ERROR",
            "regla": "BRUTO_X_ID",
            "entidad": "Liquidación",
            "plataforma": platform,
            "id_liquidacion": str(r["Id Liquidación"]),
            "referencia": r.get("Referencia"),
            "id_venta": None,
            "campo": "Monto Bruto",
            "esperado": round(float(r["ventas_sum"]), 2),
            "actual": round(float(r["Monto Bruto"]), 2) if not pd.isna(r["Monto Bruto"]) else None,
            "diferencia": round(float(r["diff"]), 2),
            "hipotesis": "Liquidación sin ventas" if r["ventas_sum"] == 0 and r["Monto Bruto"] > 0 else "Monto Bruto no coincide",
            "accion_sugerida": "Revisar ventas asociadas",
            "bruto_liq": round(float(r["Monto Bruto"]), 2) if not pd.isna(r["Monto Bruto"]) else None,
            "bruto_ventas_sum": round(float(r["ventas_sum"]), 2),
            "diff": round(float(r["diff"]), 2),
        },
    )

    ok_ids = liq_ventas.loc[~mask_id_fail, ["Id Liquidación", "Referencia", "diff"]]
    print("[step1] incidencias ejemplo:", df_id.head(5).to_dict("records"))
    print("[step1] ok_ids ejemplo:", ok_ids.head(5).to_dict("records"))

    # Outliers fee rate (informativo)
    outliers = []
    for _, row in liq.iterrows():
        bruto = row["Monto Bruto"]
        impuestos = row["Total de Impuestos"]
        deducciones = row["Total de Deducciones"]
        if pd.isna(bruto) or bruto == 0 or pd.isna(impuestos) or pd.isna(deducciones):
            continue
        rate = (impuestos + deducciones) / bruto
        if rate > fee_rate_threshold:
            outliers.append({
                "id_liquidacion": str(row["Id Liquidación"]),
                "monto_bruto": round(bruto, 2),
                "total_impuestos": round(impuestos, 2) if not pd.isna(impuestos) else None,
                "total_deducciones": round(deducciones, 2) if not pd.isna(deducciones) else None,
                "fee_rate": round(rate, 4),
                "causa_probable": "Comisiones altas o devoluciones cruzadas",
            })
    outliers = sorted(outliers, key=lambda x: x["fee_rate"], reverse=True)[:outliers_n]

    liq_dates = liq.set_index("Id Liquidación")["Liquidación - Fecha"].to_dict()
    ven_in_scope = ven_in_scope.copy()
    ven_in_scope["liq_fecha"] = ven_in_scope["Liquidación - ID"].map(liq_dates)
    refunds = ven_in_scope[ven_in_scope["Tipo"] == "devolucion"]

    ratio_rows = []
    if not ven_in_scope.empty:
        grouped = ven_in_scope.groupby("liq_fecha")["Id Venta"].count()
        refund_grouped = refunds.groupby("liq_fecha")["Id Venta"].count()
        for date_key, total in grouped.items():
            ref_count = int(refund_grouped.get(date_key, 0))
            ratio = (ref_count / total) if total else 0
            ratio_rows.append({
                "fecha": str(date_key) if date_key else None,
                "ventas_count": int(total),
                "devoluciones_count": ref_count,
                "ratio": round(ratio, 4),
            })
    ratio_rows = sorted(ratio_rows, key=lambda x: x["ratio"], reverse=True)

    refunds_top = refunds.copy()
    refunds_top["abs_monto"] = refunds_top["Monto Bruto"].abs()
    refunds_top = refunds_top.sort_values("abs_monto", ascending=False).head(refunds_n)
    top_refunds = []
    for _, row in refunds_top.iterrows():
        top_refunds.append({
            "id_venta": str(row["Id Venta"]),
            "id_liquidacion": str(row["Liquidación - ID"]),
            "monto_bruto": round(row["Monto Bruto"], 2) if not pd.isna(row["Monto Bruto"]) else None,
            "referencia": row.get("Liquidación - Referencia"),
        })

    summary = {
        "total_bruto": round(float(liq["Monto Bruto"].sum(skipna=True)), 2),
        "total_neto": round(float(liq["Monto Neto"].sum(skipna=True)), 2),
        "total_impuestos": round(float(liq["Total de Impuestos"].sum(skipna=True)), 2) if "Total de Impuestos" in liq.columns else None,
        "total_deducciones": round(float(liq["Total de Deducciones"].sum(skipna=True)), 2) if "Total de Deducciones" in liq.columns else None,
        "ventas_count": int(ven_in_scope["Id Venta"].count()),
        "devoluciones_count": int(refunds["Id Venta"].count()),
        "total_bruto_ventas": round(total_bruto_ventas, 2),
    }

    checks = []
    rules = [
        ("FORMULA_NO_CIERRA", "Bruto - Impuestos - Deducciones - Neto = 0"),
        ("BRUTO_X_ID", "Bruto liquidación = suma ventas por ID"),
    ]
    for code, name in rules:
        count = counts.get(code, 0)
        status = "OK" if count == 0 else "ERROR"
        checks.append({"codigo": code, "nombre": name, "status": status, "incidencias": count})

    report = {
        "estado": "OK" if sum(1 for c in checks if c["status"] == "ERROR") == 0 else "CON_DIFERENCIAS",
        "summary": summary,
        "checks": checks,
        "incidences": incidences,
        "incidences_count_total": int(sum(counts.values())),
        "incidences_returned": int(len(incidences)),
        "outliers": outliers,
        "refunds_ratio": ratio_rows,
        "top_refunds": top_refunds,
        "color_groups": [],
        "reference_conflicts": [],
        "overlaps": [],
    }

    context = {
        "ventas": ven_in_scope,
        "liquidaciones": liq,
    }

    return report, context

    liq_ids = set(liq["Id Liquidación"].dropna().astype(str))
    if not imp.empty:
        imp = imp[imp["Id Liquidación"].astype(str).isin(liq_ids)]
    if not ded.empty:
        ded = ded[ded["Id Liquidación"].astype(str).isin(liq_ids)]

    ven_liq_id = ven["Liquidación - ID"].astype(str)
    ven_in_scope = ven[ven_liq_id.isin(liq_ids)]
    ven_missing_liq = ven[ven["Liquidación - ID"].isna() | (ven["Liquidación - ID"].astype(str).str.strip() == "")]

    incidences: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {}
    liq_ids_for_groups: List[str] = []

    def _extend_group_ids(ids: pd.Series) -> None:
        if ids is None:
            return
        liq_ids_for_groups.extend(ids.dropna().astype(str).tolist())

    def _append_from_df(df: pd.DataFrame, build) -> None:
        remaining = max_incidences - len(incidences)
        if remaining <= 0 or df.empty:
            return
        for row in df.head(remaining).to_dict("records"):
            incidences.append(build(row))

    # Rule 1: neto = bruto - impuestos - deducciones
    rule_meta = _rule_meta("R1")
    expected_r1 = liq["Monto Bruto"] - liq["Total de Impuestos"] - liq["Total de Deducciones"]
    mask_r1_missing = expected_r1.isna() | liq["Monto Neto"].isna()
    mask_r1_diff = (~mask_r1_missing) & (liq["Monto Neto"] - expected_r1).abs() > tolerance
    counts["R1"] = int(mask_r1_missing.sum() + mask_r1_diff.sum())
    _extend_group_ids(liq.loc[mask_r1_missing | mask_r1_diff, "Id Liquidación"])

    df_r1_missing = liq.loc[mask_r1_missing, ["Id Liquidación", "Referencia", "Monto Neto"]]
    _append_from_df(
        df_r1_missing,
        lambda r: {
            "severidad": "ERROR",
            "regla": "R1",
            "entidad": "Liquidación",
            "plataforma": platform,
            "id_liquidacion": str(r["Id Liquidación"]),
            "referencia": r.get("Referencia"),
            "id_venta": None,
            "campo": "Monto Neto",
            "esperado": "Bruto - Impuestos - Deducciones",
            "actual": str(r["Monto Neto"]),
            "diferencia": None,
            "hipotesis": rule_meta["hipotesis"],
            "accion_sugerida": rule_meta["accion"],
        },
    )

    df_r1_diff = liq.loc[mask_r1_diff, ["Id Liquidación", "Referencia", "Monto Neto"]].copy()
    df_r1_diff["expected"] = expected_r1.loc[mask_r1_diff]
    _append_from_df(
        df_r1_diff,
        lambda r: {
            "severidad": "ERROR",
            "regla": "R1",
            "entidad": "Liquidación",
            "plataforma": platform,
            "id_liquidacion": str(r["Id Liquidación"]),
            "referencia": r.get("Referencia"),
            "id_venta": None,
            "campo": "Monto Neto",
            "esperado": round(float(r["expected"]), 2) if not pd.isna(r["expected"]) else None,
            "actual": round(float(r["Monto Neto"]), 2) if not pd.isna(r["Monto Neto"]) else None,
            "diferencia": _diff(r["expected"], r["Monto Neto"]),
            "hipotesis": rule_meta["hipotesis"],
            "accion_sugerida": rule_meta["accion"],
        },
    )

    # Rule 2: total impuestos
    impuestos_sum = imp.groupby("Id Liquidación")["Monto Neto"].sum() if not imp.empty else pd.Series(dtype=float)
    has_total_imp = "Total de Impuestos" in liq.columns and not liq["Total de Impuestos"].isna().all()
    if has_total_imp and not imp.empty:
        rule_meta = _rule_meta("R2")
        liq_imp = liq[["Id Liquidación", "Total de Impuestos", "Referencia"]].merge(
            impuestos_sum.rename("expected"),
            left_on="Id Liquidación",
            right_index=True,
            how="left",
        )
        liq_imp["expected"] = liq_imp["expected"].fillna(0)
        mask_r2 = liq_imp["Total de Impuestos"].isna() | (liq_imp["Total de Impuestos"] - liq_imp["expected"]).abs() > tolerance
        counts["R2"] = int(mask_r2.sum())
        _extend_group_ids(liq_imp.loc[mask_r2, "Id Liquidación"])
        df_r2 = liq_imp.loc[mask_r2, ["Id Liquidación", "Referencia", "Total de Impuestos", "expected"]]
        _append_from_df(
            df_r2,
            lambda r: {
                "severidad": "ERROR",
                "regla": "R2",
                "entidad": "Liquidación",
                "plataforma": platform,
                "id_liquidacion": str(r["Id Liquidación"]),
                "referencia": r.get("Referencia"),
                "id_venta": None,
                "campo": "Total de Impuestos",
                "esperado": round(float(r["expected"]), 2),
                "actual": round(float(r["Total de Impuestos"]), 2) if not pd.isna(r["Total de Impuestos"]) else None,
                "diferencia": _diff(r["expected"], r["Total de Impuestos"]),
                "hipotesis": rule_meta["hipotesis"],
                "accion_sugerida": rule_meta["accion"],
            },
        )
    else:
        counts["R2"] = 0

    # Rule 3: total deducciones
    deducciones_sum = ded.groupby("Id Liquidación")["Monto Neto"].sum() if not ded.empty else pd.Series(dtype=float)
    has_total_ded = "Total de Deducciones" in liq.columns and not liq["Total de Deducciones"].isna().all()
    if has_total_ded and not ded.empty:
        rule_meta = _rule_meta("R3")
        liq_ded = liq[["Id Liquidación", "Total de Deducciones", "Referencia"]].merge(
            deducciones_sum.rename("expected"),
            left_on="Id Liquidación",
            right_index=True,
            how="left",
        )
        liq_ded["expected"] = liq_ded["expected"].fillna(0)
        mask_r3 = liq_ded["Total de Deducciones"].isna() | (liq_ded["Total de Deducciones"] - liq_ded["expected"]).abs() > tolerance
        counts["R3"] = int(mask_r3.sum())
        _extend_group_ids(liq_ded.loc[mask_r3, "Id Liquidación"])
        df_r3 = liq_ded.loc[mask_r3, ["Id Liquidación", "Referencia", "Total de Deducciones", "expected"]]
        _append_from_df(
            df_r3,
            lambda r: {
                "severidad": "ERROR",
                "regla": "R3",
                "entidad": "Liquidación",
                "plataforma": platform,
                "id_liquidacion": str(r["Id Liquidación"]),
                "referencia": r.get("Referencia"),
                "id_venta": None,
                "campo": "Total de Deducciones",
                "esperado": round(float(r["expected"]), 2),
                "actual": round(float(r["Total de Deducciones"]), 2) if not pd.isna(r["Total de Deducciones"]) else None,
                "diferencia": _diff(r["expected"], r["Total de Deducciones"]),
                "hipotesis": rule_meta["hipotesis"],
                "accion_sugerida": rule_meta["accion"],
            },
        )
    else:
        counts["R3"] = 0

    # Rule 4: bruto liquidacion == sum ventas
    ventas_sum = ven_in_scope.groupby("Liquidación - ID")["Monto Bruto"].sum() if not ven_in_scope.empty else pd.Series(dtype=float)
    rule_meta = _rule_meta("R4")
    liq_ventas = liq[["Id Liquidación", "Monto Bruto", "Referencia"]].merge(
        ventas_sum.rename("expected"),
        left_on="Id Liquidación",
        right_index=True,
        how="left",
    )
    liq_ventas["expected"] = liq_ventas["expected"].fillna(0)
    mask_r4 = liq_ventas["Monto Bruto"].isna() | (liq_ventas["Monto Bruto"] - liq_ventas["expected"]).abs() > tolerance
    counts["R4"] = int(mask_r4.sum())
    _extend_group_ids(liq_ventas.loc[mask_r4, "Id Liquidación"])
    df_r4 = liq_ventas.loc[mask_r4, ["Id Liquidación", "Referencia", "Monto Bruto", "expected"]]
    _append_from_df(
        df_r4,
        lambda r: {
            "severidad": "ERROR",
            "regla": "R4",
            "entidad": "Liquidación",
            "plataforma": platform,
            "id_liquidacion": str(r["Id Liquidación"]),
            "referencia": r.get("Referencia"),
            "id_venta": None,
            "campo": "Monto Bruto",
            "esperado": round(float(r["expected"]), 2),
            "actual": round(float(r["Monto Bruto"]), 2) if not pd.isna(r["Monto Bruto"]) else None,
            "diferencia": _diff(r["expected"], r["Monto Bruto"]),
            "hipotesis": rule_meta["hipotesis"],
            "accion_sugerida": rule_meta["accion"],
        },
    )

    # Rule 4 total: sumas globales
    total_bruto_liq = float(liq["Monto Bruto"].sum(skipna=True)) if not liq.empty else 0
    total_bruto_ventas = float(ven_in_scope["Monto Bruto"].sum(skipna=True)) if not ven_in_scope.empty else 0
    counts["R4T"] = 1 if abs(total_bruto_liq - total_bruto_ventas) > tolerance else 0
    if counts["R4T"] == 1:
        rule_meta = _rule_meta("R4T")
        _append_from_df(
            pd.DataFrame([{
                "esperado": round(total_bruto_ventas, 2),
                "actual": round(total_bruto_liq, 2),
            }]),
            lambda r: {
                "severidad": "ERROR",
                "regla": "R4T",
                "entidad": "Global",
                "plataforma": platform,
                "id_liquidacion": None,
                "referencia": None,
                "id_venta": None,
                "campo": "Suma Monto Bruto",
                "esperado": r["esperado"],
                "actual": r["actual"],
                "diferencia": _diff(r["esperado"], r["actual"]),
                "hipotesis": rule_meta["hipotesis"],
                "accion_sugerida": rule_meta["accion"],
            },
        )

    # Rule 5: ventas sin liquidacion
    counts["R5"] = int(len(ven_missing_liq))
    if not ven_missing_liq.empty:
        rule_meta = _rule_meta("R5")
        df_r5 = ven_missing_liq[["Id Venta", "Referencia"]]
        _append_from_df(
            df_r5,
            lambda r: {
                "severidad": "WARNING",
                "regla": "R5",
                "entidad": "Venta",
                "plataforma": platform,
                "id_liquidacion": None,
                "referencia": r.get("Referencia"),
                "id_venta": str(r["Id Venta"]),
                "campo": "Liquidación - ID",
                "esperado": "No vacío",
                "actual": None,
                "diferencia": None,
                "hipotesis": rule_meta["hipotesis"],
                "accion_sugerida": rule_meta["accion"],
            },
        )

    # Rule 6: liquidaciones sin ventas
    rule_meta = _rule_meta("R6")
    ventas_total = liq_ventas["expected"].fillna(0)
    mask_r6 = (liq["Monto Bruto"].fillna(0) > 0) & (ventas_total == 0)
    counts["R6"] = int(mask_r6.sum())
    _extend_group_ids(liq.loc[mask_r6, "Id Liquidación"])
    df_r6 = liq.loc[mask_r6, ["Id Liquidación", "Referencia"]]
    _append_from_df(
        df_r6,
        lambda r: {
            "severidad": "WARNING",
            "regla": "R6",
            "entidad": "Liquidación",
            "plataforma": platform,
            "id_liquidacion": str(r["Id Liquidación"]),
            "referencia": r.get("Referencia"),
            "id_venta": None,
            "campo": "Ventas asociadas",
            "esperado": "> 0",
            "actual": 0,
            "diferencia": None,
            "hipotesis": rule_meta["hipotesis"],
            "accion_sugerida": rule_meta["accion"],
        },
    )

    # Signs
    signs_weird = ven_in_scope[
        ((ven_in_scope["Tipo"] == "orden") & (ven_in_scope["Monto Bruto"] < 0))
        | ((ven_in_scope["Tipo"] == "devolucion") & (ven_in_scope["Monto Bruto"] > 0))
        | ((ven_in_scope["Tipo"] == "contracargo") & (ven_in_scope["Monto Bruto"] > 0))
    ]
    counts["SIGNOS"] = int(len(signs_weird))
    _extend_group_ids(signs_weird["Liquidación - ID"])
    if not signs_weird.empty:
        rule_meta = _rule_meta("SIGNOS")
        df_signs = signs_weird[["Liquidación - ID", "Id Venta", ventas_ref_col, "Monto Bruto"]]
        _append_from_df(
            df_signs,
            lambda r: {
                "severidad": "WARNING",
                "regla": "SIGNOS",
                "entidad": "Venta",
                "plataforma": platform,
                "id_liquidacion": str(r["Liquidación - ID"]),
                "referencia": r.get(ventas_ref_col),
                "id_venta": str(r["Id Venta"]),
                "campo": "Monto Bruto",
                "esperado": "Signo consistente con Tipo",
                "actual": round(float(r["Monto Bruto"]), 2) if not pd.isna(r["Monto Bruto"]) else None,
                "diferencia": None,
                "hipotesis": rule_meta["hipotesis"],
                "accion_sugerida": rule_meta["accion"],
            },
        )

    # Duplicates
    dup_ven = ven_in_scope[ven_in_scope.duplicated(subset=["Id Venta"], keep=False)]
    counts["DUP_VENTA"] = int(len(dup_ven))
    _extend_group_ids(dup_ven["Liquidación - ID"])
    if not dup_ven.empty:
        rule_meta = _rule_meta("DUP_VENTA")
        df_dup_ven = dup_ven[["Liquidación - ID", "Id Venta", ventas_ref_col]]
        _append_from_df(
            df_dup_ven,
            lambda r: {
                "severidad": "WARNING",
                "regla": "DUP_VENTA",
                "entidad": "Venta",
                "plataforma": platform,
                "id_liquidacion": str(r["Liquidación - ID"]),
                "referencia": r.get(ventas_ref_col),
                "id_venta": str(r["Id Venta"]),
                "campo": "Id Venta",
                "esperado": "Único",
                "actual": str(r["Id Venta"]),
                "diferencia": None,
                "hipotesis": rule_meta["hipotesis"],
                "accion_sugerida": rule_meta["accion"],
            },
        )

    dup_liq = liq[liq.duplicated(subset=["Id Liquidación"], keep=False)]
    counts["DUP_LIQ"] = int(len(dup_liq))
    _extend_group_ids(dup_liq["Id Liquidación"])
    if not dup_liq.empty:
        rule_meta = _rule_meta("DUP_LIQ")
        df_dup_liq = dup_liq[["Id Liquidación", "Referencia"]]
        _append_from_df(
            df_dup_liq,
            lambda r: {
                "severidad": "WARNING",
                "regla": "DUP_LIQ",
                "entidad": "Liquidación",
                "plataforma": platform,
                "id_liquidacion": str(r["Id Liquidación"]),
                "referencia": r.get("Referencia"),
                "id_venta": None,
                "campo": "Id Liquidación",
                "esperado": "Único",
                "actual": str(r["Id Liquidación"]),
                "diferencia": None,
                "hipotesis": rule_meta["hipotesis"],
                "accion_sugerida": rule_meta["accion"],
            },
        )

    # Outliers fee rate
    outliers = []
    for _, row in liq.iterrows():
        bruto = row["Monto Bruto"]
        impuestos = row["Total de Impuestos"]
        deducciones = row["Total de Deducciones"]
        if pd.isna(bruto) or bruto == 0 or pd.isna(impuestos) or pd.isna(deducciones):
            continue
        rate = (impuestos + deducciones) / bruto
        if rate > fee_rate_threshold:
            outliers.append({
                "id_liquidacion": str(row["Id Liquidación"]),
                "monto_bruto": round(bruto, 2),
                "total_impuestos": round(impuestos, 2) if not pd.isna(impuestos) else None,
                "total_deducciones": round(deducciones, 2) if not pd.isna(deducciones) else None,
                "fee_rate": round(rate, 4),
                "causa_probable": "Comisiones altas o devoluciones cruzadas",
            })

    outliers = sorted(outliers, key=lambda x: x["fee_rate"], reverse=True)[:outliers_n]

    # Refund ratio by day
    liq_dates = liq.set_index("Id Liquidación")["Liquidación - Fecha"].to_dict()
    ven_in_scope = ven_in_scope.copy()
    ven_in_scope["liq_fecha"] = ven_in_scope["Liquidación - ID"].map(liq_dates)
    refunds = ven_in_scope[ven_in_scope["Tipo"] == "devolucion"]

    ratio_rows = []
    if not ven_in_scope.empty:
        grouped = ven_in_scope.groupby("liq_fecha")["Id Venta"].count()
        refund_grouped = refunds.groupby("liq_fecha")["Id Venta"].count()
        for date_key, total in grouped.items():
            ref_count = int(refund_grouped.get(date_key, 0))
            ratio = (ref_count / total) if total else 0
            ratio_rows.append({
                "fecha": str(date_key) if date_key else None,
                "ventas_count": int(total),
                "devoluciones_count": ref_count,
                "ratio": round(ratio, 4),
            })

    ratio_rows = sorted(ratio_rows, key=lambda x: x["ratio"], reverse=True)

    # Top refunds
    refunds_top = refunds.copy()
    refunds_top["abs_monto"] = refunds_top["Monto Bruto"].abs()
    refunds_top = refunds_top.sort_values("abs_monto", ascending=False).head(refunds_n)
    top_refunds = []
    for _, row in refunds_top.iterrows():
        top_refunds.append({
            "id_venta": str(row["Id Venta"]),
            "id_liquidacion": str(row["Liquidación - ID"]),
            "monto_bruto": round(row["Monto Bruto"], 2) if not pd.isna(row["Monto Bruto"]) else None,
            "referencia": row.get(ventas_ref_col),
        })

    if include_investigation:
        unique_group_ids: List[str] = []
        seen_group_ids = set()
        for liq_id in liq_ids_for_groups:
            if not liq_id or liq_id in seen_group_ids:
                continue
            seen_group_ids.add(liq_id)
            unique_group_ids.append(liq_id)

        # Color groups + reference checks (investigación) - ordered by incidences
        liq_rows_by_id: Dict[str, List[int]] = {}
        liq_ref_by_id: Dict[str, str | None] = {}
        ref_to_liq_ids: Dict[str, set] = {}
        row_to_liq_id: Dict[int, str] = {}

        for idx, row in liq.iterrows():
            liq_id = str(row["Id Liquidación"])
            liq_rows_by_id.setdefault(liq_id, []).append(int(idx) + 2)
            row_to_liq_id[int(idx) + 2] = liq_id
            ref_val = row.get("Referencia")
            ref = None if pd.isna(ref_val) or str(ref_val).strip() == "" else str(ref_val)
            if ref:
                ref_to_liq_ids.setdefault(ref, set()).add(liq_id)
                if liq_ref_by_id.get(liq_id) is None:
                    liq_ref_by_id[liq_id] = ref
            else:
                liq_ref_by_id.setdefault(liq_id, None)

        ven_rows_by_id: Dict[str, List[int]] = {}
        ven_rows_by_ref: Dict[str, List[int]] = {}
        row_to_venta_id: Dict[int, str] = {}
        row_to_venta_liq_id: Dict[int, str] = {}

        for idx, row in ven_in_scope.iterrows():
            liq_id = str(row["Liquidación - ID"])
            row_idx = int(idx) + 2
            ven_rows_by_id.setdefault(liq_id, []).append(row_idx)
            row_to_venta_id[row_idx] = str(row["Id Venta"])
            row_to_venta_liq_id[row_idx] = liq_id
            if ventas_ref_col:
                ref_val = row.get(ventas_ref_col)
                ref = None if pd.isna(ref_val) or str(ref_val).strip() == "" else str(ref_val)
                if ref:
                    ven_rows_by_ref.setdefault(ref, []).append(row_idx)

        reference_conflicts = []
        if ventas_ref_col and ventas_ref_col in ven_in_scope.columns:
            grouped = ven_in_scope.groupby(ventas_ref_col)["Liquidación - ID"].nunique()
            conflict_refs = [ref for ref, count in grouped.items() if ref and count > 1]
            for ref in conflict_refs:
                ref_rows = ven_in_scope[ven_in_scope[ventas_ref_col] == ref]
                ids = sorted(set(ref_rows["Liquidación - ID"].astype(str)))
                rows = [int(idx) + 2 for idx in ref_rows.index]
                reference_conflicts.append({
                    "referencia": str(ref),
                    "liquidacion_ids": ids,
                    "rows_ventas": rows,
                })
                _add_incidence(
                    incidences,
                    severidad="WARNING",
                    regla="REF_CONFLICT",
                    entidad="Venta",
                    plataforma=platform,
                    id_liquidacion=",".join(ids),
                    referencia=str(ref),
                    id_venta=None,
                    campo="Liquidación - Referencia",
                    esperado="Referencia única por Liquidación - ID",
                    actual=f"{len(ids)} IDs",
                    diferencia=None,
                    hipotesis="Referencia asociada a múltiples Liquidación - ID",
                    accion_sugerida="Revisar ventas con referencia duplicada",
                )

        painted_liq: Dict[int, str] = {}
        painted_ven: Dict[int, str] = {}
        overlaps: List[Dict[str, Any]] = []
        overlaps_index: Dict[tuple, Dict[str, Any]] = {}
        paint_plan: List[Dict[str, Any]] = []

        for idx, liq_id in enumerate(unique_group_ids):
            group_id = f"G{idx + 1}"
            ref_err = liq_ref_by_id.get(liq_id)

            liq_rows = liq_rows_by_id.get(liq_id, [])
            ventas_by_id = ven_rows_by_id.get(liq_id, [])

            extra_liq_ids = set()
            if ref_err:
                extra_liq_ids = ref_to_liq_ids.get(ref_err, set())
            liq_rows_by_ref: List[int] = []
            for extra_id in extra_liq_ids:
                liq_rows_by_ref.extend(liq_rows_by_id.get(extra_id, []))

            ventas_by_ref = ven_rows_by_ref.get(ref_err, []) if ref_err else []

            painted_liq_rows: List[int] = []
            painted_ven_rows: List[int] = []

            for row in liq_rows + liq_rows_by_ref:
                if row in painted_liq and painted_liq[row] != group_id:
                    key = ("Liquidaciones", row)
                    overlap = overlaps_index.get(key)
                    if overlap is None:
                        overlap = {
                            "sheet": "Liquidaciones",
                            "row": row,
                            "id": row_to_liq_id.get(row),
                            "groups": [painted_liq[row], group_id],
                        }
                        overlaps.append(overlap)
                        overlaps_index[key] = overlap
                    else:
                        if group_id not in overlap["groups"]:
                            overlap["groups"].append(group_id)
                    continue
                painted_liq.setdefault(row, group_id)
                painted_liq_rows.append(row)

            for row in ventas_by_id + ventas_by_ref:
                if row in painted_ven and painted_ven[row] != group_id:
                    key = ("Ventas", row)
                    overlap = overlaps_index.get(key)
                    if overlap is None:
                        overlap = {
                            "sheet": "Ventas",
                            "row": row,
                            "id": row_to_venta_id.get(row),
                            "groups": [painted_ven[row], group_id],
                        }
                        overlaps.append(overlap)
                        overlaps_index[key] = overlap
                    else:
                        if group_id not in overlap["groups"]:
                            overlap["groups"].append(group_id)
                    continue
                painted_ven.setdefault(row, group_id)
                painted_ven_rows.append(row)

            paint_plan.append({
                "group_id": group_id,
                "color_key": group_id,
                "id_liquidacion_origen": liq_id,
                "referencia_origen": ref_err,
                "liquidaciones_ids": sorted({str(x) for x in extra_liq_ids} | {liq_id}) if ref_err else [liq_id],
                "ventas_match_id": [liq_id],
                "ventas_match_ref": [ref_err] if ref_err else [],
                "liquidaciones_rows": sorted(set(liq_rows + liq_rows_by_ref)),
                "ventas_rows_by_id": sorted(set(ventas_by_id)),
                "ventas_rows_by_ref": sorted(set(ventas_by_ref)),
            })

        color_groups = paint_plan
    else:
        reference_conflicts = []
        overlaps = []
        color_groups = []

    summary = {
        "total_bruto": round(float(liq["Monto Bruto"].sum(skipna=True)), 2),
        "total_neto": round(float(liq["Monto Neto"].sum(skipna=True)), 2),
        "total_impuestos": round(float(liq["Total de Impuestos"].sum(skipna=True)), 2) if "Total de Impuestos" in liq.columns else None,
        "total_deducciones": round(float(liq["Total de Deducciones"].sum(skipna=True)), 2) if "Total de Deducciones" in liq.columns else None,
        "ventas_count": int(ven_in_scope["Id Venta"].count()),
        "devoluciones_count": int(refunds["Id Venta"].count()),
    }

    checks = []
    rules = [
        ("R1", "Monto Neto = Bruto - Impuestos - Deducciones"),
        ("R2", "Total Impuestos concilia"),
        ("R3", "Total Deducciones concilia"),
        ("R4", "Bruto = suma de ventas"),
        ("R5", "Ventas con Liquidación ID"),
        ("R6", "Liquidaciones sin ventas"),
        ("R4T", "Suma Bruto Liquidaciones = Suma Bruto Ventas"),
    ]

    for code, name in rules:
        count = counts.get(code, sum(1 for i in incidences if i.get("regla") == code))
        if code == "R2" and (imp.empty or not has_total_imp):
            status = "SKIP"
        elif code == "R3" and (ded.empty or not has_total_ded):
            status = "SKIP"
        else:
            status = "OK" if count == 0 else "ERROR"
        checks.append({"codigo": code, "nombre": name, "status": status, "incidencias": count})

    report = {
        "estado": "OK" if sum(1 for c in checks if c["status"] == "ERROR") == 0 else "CON_DIFERENCIAS",
        "summary": summary,
        "checks": checks,
        "incidences": incidences,
        "incidences_count_total": int(sum(counts.values())),
        "incidences_returned": int(len(incidences)),
        "outliers": outliers,
        "refunds_ratio": ratio_rows,
        "top_refunds": top_refunds,
        "color_groups": color_groups,
        "reference_conflicts": reference_conflicts,
        "overlaps": overlaps,
    }

    context = {
        "ventas": ven_in_scope,
        "liquidaciones": liq,
    }

    return report, context


def run_step2(
    ven_in_scope: pd.DataFrame,
    platform_df: pd.DataFrame | None,
    tolerance: float,
    platform: str | None,
    nubceo_neto: float | None = None,
) -> Dict[str, Any]:
    if platform_df is None or platform_df.empty:
        return {"available": False}

    platform_df = platform_df.copy()
    platform_df = _ensure_columns(platform_df, ["Id Liquidación", "Monto Neto", "Fecha", "Tipo", "Referencia"])
    platform_df["Monto Bruto"] = _to_number(platform_df["Monto Bruto"])
    platform_df["Monto Neto"] = _to_number(platform_df["Monto Neto"])

    ven = ven_in_scope.copy()
    ven_ids = set(ven["Id Venta"].dropna().astype(str))
    plat_ids = set(platform_df["Id Venta"].dropna().astype(str))

    matched = ven_ids.intersection(plat_ids)
    missing_in_platform = list(ven_ids - plat_ids)
    missing_in_nubceo = list(plat_ids - ven_ids)

    nub_bruto = float(ven["Monto Bruto"].sum(skipna=True))
    plat_bruto = float(platform_df["Monto Bruto"].sum(skipna=True))
    nub_neto = float(nubceo_neto) if nubceo_neto is not None else float(ven["Monto Bruto"].sum(skipna=True))
    plat_neto = float(platform_df["Monto Neto"].sum(skipna=True)) if "Monto Neto" in platform_df.columns else 0

    evidence = []
    for missing_id in missing_in_platform[:50]:
        evidence.append({
            "id_venta": missing_id,
            "campo": "Id Venta",
            "nubceo": "Presente",
            "plataforma": "No encontrado",
            "diferencia": None,
            "accion": "Revisar faltante o sync",
        })

    for missing_id in missing_in_nubceo[:50]:
        evidence.append({
            "id_venta": missing_id,
            "campo": "Id Venta",
            "nubceo": "No encontrado",
            "plataforma": "Presente",
            "diferencia": None,
            "accion": "Revisar venta en Nubceo",
        })

    sign_mismatches = []
    if matched:
        ven_index = ven.set_index("Id Venta")
        plat_index = platform_df.set_index("Id Venta")
        for vid in list(matched)[:200]:
            try:
                nub_val = ven_index.at[vid, "Monto Bruto"]
                plat_val = plat_index.at[vid, "Monto Bruto"]
            except Exception:
                continue
            if nub_val is None or plat_val is None:
                continue
            if (nub_val >= 0 > plat_val) or (nub_val < 0 <= plat_val):
                sign_mismatches.append({
                    "id_venta": vid,
                    "campo": "Monto Bruto",
                    "nubceo": nub_val,
                    "plataforma": plat_val,
                    "diferencia": _diff(nub_val, plat_val),
                    "accion": "Revisar signos y tipo de operación",
                })

    evidence.extend(sign_mismatches[:50])

    match_rate = round(len(matched) / max(len(ven_ids), 1), 4)

    report = {
        "available": True,
        "platform": platform,
        "match_rate": match_rate,
        "counts": {
            "nubceo_ventas": len(ven_ids),
            "plataforma_ventas": len(plat_ids),
            "matched": len(matched),
            "missing_in_platform": len(missing_in_platform),
            "missing_in_nubceo": len(missing_in_nubceo),
        },
        "totals": {
            "nubceo_bruto": round(nub_bruto, 2),
            "plataforma_bruto": round(plat_bruto, 2),
            "diff_bruto": _diff(nub_bruto, plat_bruto),
            "nubceo_neto": round(nub_neto, 2),
            "plataforma_neto": round(plat_neto, 2),
            "diff_neto": _diff(nub_neto, plat_neto),
        },
        "evidence": evidence,
    }

    return report


def build_sync_recommendation(step1: Dict[str, Any], step2: Dict[str, Any], platform: str | None) -> Dict[str, Any]:
    errors = [c for c in step1["checks"] if c["status"] == "ERROR"]
    step2_diff = step2.get("available") and (step2.get("counts", {}).get("missing_in_platform", 0) > 0 or step2.get("counts", {}).get("missing_in_nubceo", 0) > 0)

    recommended = bool(errors) or bool(step2_diff)

    criteria_map = {
        "MercadoPago": "fecha de venta",
        "Prisma": "fecha de liquidación",
        "PayU": "fecha de venta",
    }
    criterio = criteria_map.get(platform, "fecha de liquidación")
    warning = None
    if platform not in criteria_map and platform:
        warning = "Criterio no confirmado; seleccionar fecha de liquidación o de venta según plataforma."

    motivo = "Sin diferencias relevantes" if not recommended else "Diferencias detectadas en conciliación"

    return {
        "recomendado": recommended,
        "criterio": criterio,
        "motivo": motivo,
        "warning": warning,
    }
