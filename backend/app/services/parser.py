from __future__ import annotations

from typing import Dict, List
import re
import unicodedata
import pandas as pd
from fastapi import HTTPException

REQUIRED_SHEETS = ["Liquidaciones", "Ventas"]
OPTIONAL_SHEETS = ["Impuestos", "Deducciones"]

REQUIRED_COLUMNS = {
    "Liquidaciones": [
        "Id Liquidación",
        "Monto Bruto",
        "Monto Neto",
        "Liquidación - Fecha",
    ],
    "Impuestos": ["Id Liquidación", "Monto Neto"],
    "Deducciones": ["Id Liquidación", "Monto Neto"],
    "Ventas": [
        "Id Venta",
        "Liquidación - ID",
        "Monto Bruto",
        "Tipo",
    ],
}

OPTIONAL_COLUMNS = {
    "Liquidaciones": [
        "Total de Impuestos",
        "Total de Deducciones",
        "Plataforma",
        "Referencia",
    ],
    "Ventas": [
        "Referencia",
        "Liquidación - Referencia",
    ],
}

ALIASES = {
    "Id Liquidación": [
        "id liquidacion",
        "liquidacion id",
        "id de liquidacion",
        "id_liquidacion",
    ],
    "Liquidación - Fecha": [
        "liquidacion fecha",
        "fecha liquidacion",
        "fecha de liquidacion",
        "fecha",
        "liquidacion - fecha",
    ],
    "Monto Bruto": [
        "monto bruto",
        "bruto",
        "importe bruto",
        "monto_bruto",
    ],
    "Monto Neto": [
        "monto neto",
        "neto",
        "importe neto",
        "monto_neto",
    ],
    "Total de Impuestos": [
        "total impuestos",
        "impuestos",
        "impuestos total",
        "total de impuestos",
    ],
    "Total de Deducciones": [
        "total deducciones",
        "deducciones",
        "deducciones total",
        "total de deducciones",
    ],
    "Id Venta": [
        "id venta",
        "id_venta",
        "venta id",
        "id operacion",
        "id transaccion",
    ],
    "Liquidación - ID": [
        "liquidacion id",
        "liquidacion - id",
        "liquidacion-id",
        "id liquidacion",
        "id de liquidacion",
        "id liquidacion venta",
        "payout id",
        "settlement id",
    ],
    "Tipo": [
        "tipo",
        "tipo venta",
        "movimiento",
        "tipo movimiento",
    ],
    "Referencia": [
        "referencia",
        "nro referencia",
        "nro operacion",
        "numero operacion",
    ],
    "Liquidación - Referencia": [
        "liquidacion referencia",
        "liquidacion - referencia",
        "referencia liquidacion",
    ],
    "Plataforma": [
        "plataforma",
        "conector",
    ],
}

PLATFORM_REQUIRED_COLUMNS = [
    "Id Venta",
    "Monto Bruto",
]

PLATFORM_OPTIONAL_COLUMNS = [
    "Id Liquidación",
    "Monto Neto",
    "Fecha",
    "Tipo",
    "Referencia",
]

PLATFORM_ALIASES = {
    "Id Venta": ALIASES["Id Venta"],
    "Id Liquidación": ALIASES["Liquidación - ID"],
    "Monto Bruto": ALIASES["Monto Bruto"],
    "Monto Neto": ALIASES["Monto Neto"],
    "Fecha": ["fecha", "fecha operacion", "fecha venta", "fecha liquidacion"],
    "Tipo": ALIASES["Tipo"],
    "Referencia": ALIASES["Referencia"],
}


def _normalize_key(value: str) -> str:
    text = str(value).strip().lower()
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^a-z0-9]+", " ", text).strip()
    return text


def _normalize_columns(df: pd.DataFrame, columns: List[str], aliases: Dict[str, List[str]]) -> pd.DataFrame:
    df = df.copy()
    original_cols = list(df.columns)
    normalized = {_normalize_key(c): c for c in original_cols}

    rename_map = {}
    for col in columns:
        candidates = [col] + aliases.get(col, [])
        found = None
        for candidate in candidates:
            key = _normalize_key(candidate)
            if key in normalized:
                found = normalized[key]
                break
        if found and found != col:
            rename_map[found] = col

    df.rename(columns=rename_map, inplace=True)
    df.columns = [str(c).strip() for c in df.columns]
    return df


def _select_usecols(
    available_columns: List[str],
    required: List[str],
    optional: List[str],
    aliases: Dict[str, List[str]],
) -> List[str] | None:
    normalized = {_normalize_key(c): c for c in available_columns}
    usecols = set()
    for col in required + optional:
        candidates = [col] + aliases.get(col, [])
        for candidate in candidates:
            key = _normalize_key(candidate)
            if key in normalized:
                usecols.add(normalized[key])
                break
    return list(usecols) if usecols else None


def _validate_columns(df: pd.DataFrame, required: List[str], sheet: str) -> None:
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Faltan columnas en '{sheet}': {', '.join(missing)}",
        )


def load_nubceo(file_obj) -> Dict[str, pd.DataFrame]:
    try:
        try:
            file_obj.seek(0)
        except Exception:
            pass
        # Use ExcelFile to avoid loading all sheets/columns at once.
        xl = pd.ExcelFile(
            file_obj,
            engine="openpyxl",
            engine_kwargs={"read_only": True, "data_only": True},
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"No se pudo leer el Excel: {exc}")

    for sheet in REQUIRED_SHEETS:
        if sheet not in xl.sheet_names:
            raise HTTPException(status_code=400, detail=f"Falta hoja '{sheet}'")

    normalized = {}
    for sheet in REQUIRED_SHEETS + OPTIONAL_SHEETS:
        if sheet not in xl.sheet_names:
            normalized[sheet] = pd.DataFrame()
            continue

        header = xl.parse(sheet_name=sheet, nrows=0)
        if sheet in REQUIRED_COLUMNS:
            required = REQUIRED_COLUMNS[sheet]
            optional = OPTIONAL_COLUMNS.get(sheet, [])
            usecols = _select_usecols(list(header.columns), required, optional, ALIASES)
            df = xl.parse(sheet_name=sheet, usecols=usecols)
            df = _normalize_columns(df, required + optional, ALIASES)
            _validate_columns(df, required, sheet)
        else:
            df = xl.parse(sheet_name=sheet)
            df.columns = [str(c).strip() for c in df.columns]

        normalized[sheet] = df

    return normalized


def load_platform(file_obj, filename: str | None) -> pd.DataFrame | None:
    if file_obj is None:
        return None

    if filename and filename.lower().endswith(".csv"):
        try:
            df = pd.read_csv(file_obj, sep=None, engine="python")
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"No se pudo leer CSV de plataforma: {exc}")
    else:
        try:
            try:
                file_obj.seek(0)
            except Exception:
                pass
            xl = pd.ExcelFile(
                file_obj,
                engine="openpyxl",
                engine_kwargs={"read_only": True, "data_only": True},
            )
            header = xl.parse(sheet_name=0, nrows=0)
            usecols = _select_usecols(
                list(header.columns),
                PLATFORM_REQUIRED_COLUMNS,
                PLATFORM_OPTIONAL_COLUMNS,
                PLATFORM_ALIASES,
            )
            df = xl.parse(sheet_name=0, usecols=usecols)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"No se pudo leer Excel de plataforma: {exc}")

    df = _normalize_columns(df, PLATFORM_REQUIRED_COLUMNS + PLATFORM_OPTIONAL_COLUMNS, PLATFORM_ALIASES)
    _validate_columns(df, PLATFORM_REQUIRED_COLUMNS, "Plataforma")

    return df
