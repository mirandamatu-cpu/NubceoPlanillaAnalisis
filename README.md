# Conciliación CX (MVP)

App local para automatizar el control preventivo de liquidaciones/ventas/impuestos/comisiones.

## Requisitos
- Python 3.10+
- Node.js 18+

## Estructura
- `backend/` FastAPI + pandas
- `frontend/` React (Vite)

## Ejecutar en local

### Opción rápida (Windows)
```powershell
./run-dev.ps1
```

### 1) Backend
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app
```

### 2) Frontend
```powershell
cd frontend
npm install
npm run dev
```

Abrí `http://localhost:5173` (redirige a `/login`).

## Autenticación (obligatoria)
La app requiere usuario/clave definidos por variables de entorno.

Antes de levantar el backend:
```powershell
$env:ADMIN_USER="usuario@tuempresa.com"
$env:ADMIN_PASS="TU_CLAVE"
```

## Rutas de login
- `POST /auth/login` (Form: username, password) ? token
- `POST /auth/logout` (Bearer token)

## Uso
1. Subí el Excel de Nubceo (.xlsx) con hojas **Liquidaciones** y **Ventas** (Impuestos/Deducciones son opcionales).
2. (Opcional) Subí el archivo de plataforma (.xlsx/.csv).
3. Completá metadata (Plataforma, Período, Tenant, PEC, etc.).
4. Revisá el dashboard por pasos y exportá reportes.

## Endpoints
- `POST /api/analyze` (multipart) ? devuelve el reporte completo
- `POST /api/export/incidences` ? CSV de incidencias
- `POST /api/export/report` ? TXT para Zendesk/Redmine
- `POST /api/export/excel` ? Excel investigable con filas coloreadas

## Ejemplo de JSON consumido por la UI
`backend/example_report.json`

## Notas
- Tolerancia numérica configurable (default 0.01).
- Fee threshold configurable (default 15%).
- El criterio de sync depende de la plataforma; si no está mapeada, se muestra un warning.

