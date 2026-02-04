from __future__ import annotations

from typing import Dict, Any, List
from datetime import datetime


def _safe(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def build_ticket_report(meta: Dict[str, Any], step1: Dict[str, Any], step2: Dict[str, Any], sync: Dict[str, Any]) -> Dict[str, Any]:
    platform = meta.get("platform") or "Plataforma"
    pec = meta.get("pec") or "PEC"
    tenant = meta.get("tenant") or "T-?"
    date_from = meta.get("date_from") or "-"
    date_to = meta.get("date_to") or "-"
    user = meta.get("user") or "-"
    from_customer = "Sí" if meta.get("from_customer") else "No"
    review_time = meta.get("review_datetime") or _now_iso()

    title = f"{pec} - DIFERENCIAS DE CONCILIACION - {platform}"

    incidences = step1.get("incidences", [])
    top_incidences = incidences[:8]
    evidence_lines = []
    for inc in top_incidences:
        evidence_lines.append(
            f"- {inc.get('regla')} | Liq {inc.get('id_liquidacion')} | Venta {inc.get('id_venta')} | {inc.get('campo')} | {inc.get('esperado')} vs {inc.get('actual')}"
        )

    evidence_summary = "\n".join(evidence_lines) if evidence_lines else "- Sin incidencias detalladas."

    compared_against = "Nubceo"
    if step2.get("available"):
        compared_against += f" + Plataforma ({platform})"

    zendesk_text = f"""TITULO: {title}

Descripcion:
Se detectaron diferencias en el control preventivo de liquidaciones.

Periodo analizado:
{date_from} a {date_to}

Comparado contra:
{compared_against}

Fecha/hora de revision:
{review_time}

PEC/Empresa:
{pec}

Tenant:
{tenant}

Usuario que reporta:
{user}

From Customer:
{from_customer}

Evidencia (IDs utiles):
{evidence_summary}

Recomendacion de Sync:
- Recomendado: {sync.get('recomendado')}
- Criterio: {sync.get('criterio')}
- Motivo: {sync.get('motivo')}
{('WARNING: ' + sync.get('warning')) if sync.get('warning') else ''}

Nota interna (no enviar al cliente):
Se sugiere revisar diferencias y adjuntar evidencias.

Adjuntos sugeridos:
- Excel analizado
- Capturas de incidencias
- Comprobantes relevantes
"""

    redmine_text = f"""{title}

Descripcion:
- Periodo: {date_from} a {date_to}
- Plataforma: {platform}
- Tenant: {tenant}
- PEC/Empresa: {pec}
- From Customer: {from_customer}
- Usuario: {user}
- Fecha revision: {review_time}

Evidencia:
{evidence_summary}

Acciones sugeridas:
- {sync.get('motivo')}
"""

    return {
        "title": title,
        "zendesk_text": zendesk_text.strip(),
        "redmine_text": redmine_text.strip(),
        "nota_interna": "No enviar al cliente.",
        "adjuntos_sugeridos": [
            "Excel analizado",
            "Capturas de incidencias",
            "Comprobantes",
        ],
    }

