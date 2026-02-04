import { useMemo, useState } from 'react'
import { BrowserRouter, Routes, Route, Navigate, useNavigate } from 'react-router-dom'

const apiAnalyze = async (payload, token) => {
  try {
    const res = await fetch('/api/analyze', {
      method: 'POST',
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      body: payload,
    })
    if (!res.ok) {
      const contentType = res.headers.get('content-type') || ''
      let detail = ''
      try {
        if (contentType.includes('application/json')) {
          const data = await res.json()
          detail = data?.detail || data?.message || JSON.stringify(data)
        } else {
          detail = await res.text()
        }
      } catch {
        detail = ''
      }
      const message = detail ? `(${res.status}) ${detail}` : `(${res.status}) Error al analizar`
      throw new Error(message)
    }
    return res.json()
  } catch (err) {
    throw err
  }
}

const downloadBlob = (blob, filename) => {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

const downloadFile = (content, filename, type) => {
  const blob = new Blob([content], { type })
  downloadBlob(blob, filename)
}

function LoginPage({ auth, setAuth, onLogin, authError, token }) {
  if (token) return <Navigate to="/app" replace />
  return (
    <div className="login-page">
      <div className="login-card">
        <h2>Ingresar</h2>
        <label className="file-label">
          Usuario
          <input
            type="email"
            value={auth.username}
            onChange={(e) => setAuth({ ...auth, username: e.target.value })}
          />
        </label>
        <label className="file-label">
          Contraseña
          <input
            type="password"
            value={auth.password}
            onChange={(e) => setAuth({ ...auth, password: e.target.value })}
          />
        </label>
        <button onClick={onLogin}>Ingresar</button>
        {authError && <div className="error">{authError}</div>}
      </div>
    </div>
  )
}

function RequireAuth({ token, children }) {
  if (!token) return <Navigate to="/login" replace />
  return children
}

function MainApp({ token, onLogout }) {
  const navigate = useNavigate()
  const [fileNubceo, setFileNubceo] = useState(null)
  const [filePlatform, setFilePlatform] = useState(null)
  const [report, setReport] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [downloadingIncidences, setDownloadingIncidences] = useState(false)
  const [downloadingInvestigable, setDownloadingInvestigable] = useState(false)

  const [meta, setMeta] = useState({
    platform: '',
    date_from: '',
    date_to: '',
    tenant: '',
    pec: '',
    from_customer: false,
    user: '',
    review_datetime: new Date().toISOString().slice(0, 16),
    tolerance: 0.01,
    fee_rate_threshold: 0.15,
    outliers_n: 10,
    refunds_n: 10,
    q: '',
  })

  const filteredIncidences = useMemo(() => {
    if (!report) return []
    const q = meta.q.trim().toLowerCase()
    if (!q) return report.step1.incidences
    return report.step1.incidences.filter((i) => {
      return [i.id_liquidacion, i.id_venta, i.referencia]
        .filter(Boolean)
        .some((v) => String(v).toLowerCase().includes(q))
    })
  }, [report, meta.q])

  const onAnalyze = async () => {
    if (!fileNubceo) return
    setLoading(true)
    setError('')
    try {
      const fd = new FormData()
      fd.append('file_nubceo', fileNubceo)
      if (filePlatform) fd.append('file_platform', filePlatform)

      Object.entries(meta).forEach(([k, v]) => {
        if (k === 'q') return
        if (typeof v === 'boolean') {
          fd.append(k, v ? 'true' : 'false')
        } else if (v !== '' && v !== null && v !== undefined) {
          fd.append(k, String(v))
        }
      })

      const data = await apiAnalyze(fd, token)
      setReport(data)
    } catch (err) {
      setError(err.message || 'Error al analizar')
    } finally {
      setLoading(false)
    }
  }

  const onExportJson = () => {
    if (!report) return
    downloadFile(JSON.stringify(report, null, 2), 'reporte.json', 'application/json')
  }

  const onExportIncidences = async () => {
    if (!report) return
    setDownloadingIncidences(true)
    setError('')
    try {
      const res = await fetch('/api/export/incidences-xlsx', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ incidences: filteredIncidences }),
      })
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: 'Error al exportar incidencias' }))
        throw new Error(err.detail || 'Error al exportar incidencias')
      }
      const blob = await res.blob()
      downloadBlob(blob, 'incidencias.xlsx')
    } catch (err) {
      setError(err.message || 'Error al exportar incidencias')
    } finally {
      setDownloadingIncidences(false)
    }
  }

  const onExportInvestigable = async () => {
    if (!report || !fileNubceo) return
    setDownloadingInvestigable(true)
    setError('')
    try {
      const fd = new FormData()
      const colorGroups = report.color_groups || report.step1.color_groups || []
      const referenceConflicts = report.reference_conflicts || report.step1.reference_conflicts || []
      const overlaps = report.overlaps || report.step1.overlaps || []
      console.log('export/excel color_groups', colorGroups.length)
      fd.append('file_nubceo', fileNubceo)
      fd.append('color_groups', JSON.stringify(colorGroups))
      fd.append('reference_conflicts', JSON.stringify(referenceConflicts))
      fd.append('overlaps', JSON.stringify(overlaps))
      const res = await fetch('/api/export/excel', {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
        },
        body: fd,
      })
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: 'Error al exportar Excel investigable' }))
        throw new Error(err.detail || 'Error al exportar Excel investigable')
      }
      const blob = await res.blob()
      downloadBlob(blob, 'investigacion.xlsx')
    } catch (err) {
      setError(err.message || 'Error al exportar Excel investigable')
    } finally {
      setDownloadingInvestigable(false)
    }
  }

  const onExportReport = async (text, filename) => {
    const res = await fetch('/api/export/report', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({ text, filename }),
    })
    const blob = await res.blob()
    downloadBlob(blob, filename)
  }

  const onCopy = async (text) => {
    await navigator.clipboard.writeText(text)
  }

  const handleLogout = async () => {
    await onLogout()
    navigate('/login')
  }

  return (
    <div className="page">
      <header className="hero">
        <div>
          <p className="eyebrow">Nubceo vs Nubceo</p>
          <h1>Control preventivo paso a paso</h1>
          <p className="sub">Subí el Excel de Nubceo y, si corresponde, el archivo de plataforma para comparar.</p>
          <button className="logout" onClick={handleLogout}>Cerrar sesión</button>
        </div>
        <div className="upload">
          <label className="file-label">
            Excel Nubceo (obligatorio)
            <input
              type="file"
              accept=".xlsx"
              onChange={(e) => setFileNubceo(e.target.files[0] || null)}
            />
          </label>
          <label className="file-label">
            Archivo Plataforma (opcional)
            <input
              type="file"
              accept=".xlsx,.csv"
              onChange={(e) => setFilePlatform(e.target.files[0] || null)}
            />
          </label>
          <button onClick={onAnalyze} disabled={!fileNubceo || loading}>
            {loading ? 'Analizando...' : 'Analizar archivo'}
          </button>
          {error && <div className="error">{error}</div>}
        </div>
      </header>

      <section className="filters">
        <div>
          <label>Plataforma</label>
          <input
            placeholder="MercadoPago"
            value={meta.platform}
            onChange={(e) => setMeta({ ...meta, platform: e.target.value })}
          />
        </div>
        <div>
          <label>Fecha desde</label>
          <input
            type="date"
            value={meta.date_from}
            onChange={(e) => setMeta({ ...meta, date_from: e.target.value })}
          />
        </div>
        <div>
          <label>Fecha hasta</label>
          <input
            type="date"
            value={meta.date_to}
            onChange={(e) => setMeta({ ...meta, date_to: e.target.value })}
          />
        </div>
        <div>
          <label>Tenant</label>
          <input
            placeholder="T-123"
            value={meta.tenant}
            onChange={(e) => setMeta({ ...meta, tenant: e.target.value })}
          />
        </div>
        <div>
          <label>PEC / Empresa</label>
          <input
            placeholder="PEC 103"
            value={meta.pec}
            onChange={(e) => setMeta({ ...meta, pec: e.target.value })}
          />
        </div>
        <div>
          <label>Usuario</label>
          <input
            placeholder="Tu nombre"
            value={meta.user}
            onChange={(e) => setMeta({ ...meta, user: e.target.value })}
          />
        </div>
        <div>
          <label>Revisión (fecha/hora)</label>
          <input
            type="datetime-local"
            value={meta.review_datetime}
            onChange={(e) => setMeta({ ...meta, review_datetime: e.target.value })}
          />
        </div>
        <div className="checkbox">
          <label>
            <input
              type="checkbox"
              checked={meta.from_customer}
              onChange={(e) => setMeta({ ...meta, from_customer: e.target.checked })}
            />
            From Customer
          </label>
        </div>
        <div>
          <label>Tolerancia</label>
          <input
            type="number"
            step="0.01"
            value={meta.tolerance}
            onChange={(e) => setMeta({ ...meta, tolerance: Number(e.target.value) })}
          />
        </div>
        <div>
          <label>Fee threshold</label>
          <input
            type="number"
            step="0.01"
            value={meta.fee_rate_threshold}
            onChange={(e) => setMeta({ ...meta, fee_rate_threshold: Number(e.target.value) })}
          />
        </div>
        <div>
          <label>Top outliers</label>
          <input
            type="number"
            min="1"
            value={meta.outliers_n}
            onChange={(e) => setMeta({ ...meta, outliers_n: Number(e.target.value) })}
          />
        </div>
        <div>
          <label>Top devoluciones</label>
          <input
            type="number"
            min="1"
            value={meta.refunds_n}
            onChange={(e) => setMeta({ ...meta, refunds_n: Number(e.target.value) })}
          />
        </div>
        <div>
          <label>Buscar (ID/Ref)</label>
          <input
            placeholder="Id Liquidación o Venta"
            value={meta.q}
            onChange={(e) => setMeta({ ...meta, q: e.target.value })}
          />
        </div>
      </section>

      <section className="card help">
        <h2>¿Cómo funciono?</h2>
        <div className="help-grid">
          <div>
            <h3>Excel a subir</h3>
            <ul>
              <li><strong>Nubceo (.xlsx) obligatorio</strong>: hojas <em>Liquidaciones</em> y <em>Ventas</em>.</li>
              <li><strong>Impuestos</strong> y <strong>Deducciones</strong> son opcionales.</li>
              <li><strong>Plataforma (.xlsx/.csv) opcional</strong>: archivo del conector para comparar.</li>
            </ul>
          </div>
          <div>
            <h3>Qué hace cada paso</h3>
            <ul>
              <li><strong>Paso 1</strong>: Nubceo vs Nubceo (cuadratura interna).</li>
              <li><strong>Paso 2</strong>: Nubceo vs Plataforma (match de ventas y montos).</li>
              <li><strong>Paso 3</strong>: Recomendación de sync (criterio y motivo).</li>
              <li><strong>Paso 4</strong>: Reporte listo para ticket (Zendesk/Redmine).</li>
            </ul>
          </div>
          <div>
            <h3>Resumen general</h3>
            <ul>
              <li><strong>Bruto</strong>: total liquidado.</li>
              <li><strong>Neto</strong>: total luego de impuestos/deducciones.</li>
              <li><strong>Impuestos/Deducciones</strong>: carga fiscal/comisiones.</li>
              <li><strong>Ventas/Devoluciones</strong>: conteos operativos.</li>
            </ul>
          </div>
          <div>
            <h3>Incidencias (tabla)</h3>
            <ul>
              <li><strong>Severidad</strong>: ERROR impacta conciliación, WARNING es alerta.</li>
              <li><strong>Regla</strong>: validación que falló.</li>
              <li><strong>Esperado vs Actual</strong>: comparación exacta.</li>
              <li><strong>Hipótesis/Acción</strong>: causa probable y próximo paso.</li>
            </ul>
          </div>
          <div>
            <h3>Outliers / Devoluciones</h3>
            <ul>
              <li><strong>Outliers fee%</strong>: comisiones/retenciones anómalas.</li>
              <li><strong>Devoluciones por día</strong>: ratio alto de refunds.</li>
              <li><strong>Top devoluciones</strong>: mayores montos para priorizar.</li>
            </ul>
          </div>
          <div>
            <h3>Exportaciones</h3>
            <ul>
              <li><strong>Incidencias XLSX</strong>: para compartir y auditar.</li>
              <li><strong>Reporte TXT</strong>: para pegar en Zendesk/Redmine.</li>
              <li><strong>JSON</strong>: integraciones futuras.</li>
            </ul>
          </div>
        </div>
      </section>

      {report && (
        <main className="content">
          <section className="card">
            <h2>Paso 1 - Nubceo vs Nubceo</h2>
            <div className="summary-grid">
              <div><span>Bruto</span><strong>{report.step1.summary.total_bruto}</strong></div>
              <div><span>Neto</span><strong>{report.step1.summary.total_neto}</strong></div>
              <div><span>Impuestos</span><strong>{report.step1.summary.total_impuestos}</strong></div>
              <div><span>Deducciones</span><strong>{report.step1.summary.total_deducciones}</strong></div>
              <div><span>Ventas</span><strong>{report.step1.summary.ventas_count}</strong></div>
              <div><span>Devoluciones</span><strong>{report.step1.summary.devoluciones_count}</strong></div>
            </div>

            <div className="checks">
              {report.step1.checks.map((c) => (
                <div key={c.codigo} className={`badge ${c.status === 'OK' ? 'ok' : c.status === 'SKIP' ? 'skip' : 'error'}`}>
                  <span>{c.codigo}</span>
                  <strong>{c.status}</strong>
                  <em>{c.nombre}</em>
                </div>
              ))}
            </div>

            <div className="toolbar">
              <button onClick={onExportJson}>Exportar JSON</button>
              <button onClick={onExportIncidences} disabled={downloadingIncidences}>
                {downloadingIncidences ? 'Descargando...' : 'Exportar incidencias XLSX'}
              </button>
              <button onClick={onExportInvestigable} disabled={downloadingInvestigable}>
                {downloadingInvestigable ? 'Descargando...' : 'Descargar Excel investigable'}
              </button>
            </div>

            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Severidad</th>
                    <th>Regla</th>
                    <th>Plataforma</th>
                    <th>Id Liquidación</th>
                    <th>Id Venta</th>
                    <th>Referencia</th>
                    <th>Campo</th>
                    <th>Esperado</th>
                    <th>Actual</th>
                    <th>Diferencia</th>
                    <th>Hipótesis</th>
                    <th>Acción</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredIncidences.map((i, idx) => (
                    <tr key={idx}>
                      <td>
                        <span className={i.severidad === 'ERROR' ? 'pill error' : 'pill warn'}>
                          {i.severidad}
                        </span>
                      </td>
                      <td>{i.regla}</td>
                      <td>{i.plataforma}</td>
                      <td>{i.id_liquidacion}</td>
                      <td>{i.id_venta}</td>
                      <td>{i.referencia}</td>
                      <td>{i.campo}</td>
                      <td>{String(i.esperado)}</td>
                      <td>{String(i.actual)}</td>
                      <td>{String(i.diferencia)}</td>
                      <td>{i.hipotesis}</td>
                      <td>{i.accion_sugerida}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {!filteredIncidences.length && <p className="empty">No hay incidencias para este filtro.</p>}
            </div>
          </section>

          <section className="grid">
            <div className="card">
              <h2>Outliers fee%</h2>
              <ul>
                {report.step1.outliers.map((o) => (
                  <li key={o.id_liquidacion}>
                    <strong>{o.id_liquidacion}</strong> – {o.fee_rate} (Bruto {o.monto_bruto})
                  </li>
                ))}
                {!report.step1.outliers.length && <li>Sin outliers detectados.</li>}
              </ul>
            </div>

            <div className="card">
              <h2>Devoluciones por día</h2>
              <ul>
                {report.step1.refunds_ratio.map((r) => (
                  <li key={r.fecha}>
                    <strong>{r.fecha}</strong> – {r.devoluciones_count}/{r.ventas_count} ({r.ratio})
                  </li>
                ))}
                {!report.step1.refunds_ratio.length && <li>Sin datos de devoluciones.</li>}
              </ul>
            </div>

            <div className="card">
              <h2>Top devoluciones</h2>
              <ul>
                {report.step1.top_refunds.map((r) => (
                  <li key={r.id_venta}>
                    <strong>{r.id_venta}</strong> – {r.monto_bruto} (Liq {r.id_liquidacion})
                  </li>
                ))}
                {!report.step1.top_refunds.length && <li>Sin devoluciones.</li>}
              </ul>
            </div>
          </section>

          <section className="card">
            <h2>Paso 2 - Nubceo vs Plataforma</h2>
            {report.step2.available ? (
              <div className="step2">
                <div className="summary-grid">
                  <div><span>Match rate</span><strong>{report.step2.match_rate}</strong></div>
                  <div><span>Nubceo ventas</span><strong>{report.step2.counts.nubceo_ventas}</strong></div>
                  <div><span>Plataforma ventas</span><strong>{report.step2.counts.plataforma_ventas}</strong></div>
                  <div><span>Faltan en plataforma</span><strong>{report.step2.counts.missing_in_platform}</strong></div>
                  <div><span>Faltan en Nubceo</span><strong>{report.step2.counts.missing_in_nubceo}</strong></div>
                </div>
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Id Venta</th>
                        <th>Campo</th>
                        <th>Nubceo</th>
                        <th>Plataforma</th>
                        <th>Diferencia</th>
                        <th>Acción</th>
                      </tr>
                    </thead>
                    <tbody>
                      {report.step2.evidence.map((e, idx) => (
                        <tr key={idx}>
                          <td>{e.id_venta}</td>
                          <td>{e.campo}</td>
                          <td>{String(e.nubceo)}</td>
                          <td>{String(e.plataforma)}</td>
                          <td>{String(e.diferencia)}</td>
                          <td>{e.accion}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            ) : (
              <p className="empty">No se adjuntó archivo de plataforma.</p>
            )}
          </section>

          <section className="card">
            <h2>Paso 3 - Sugerencia de Sync</h2>
            <div className="summary-grid">
              <div><span>Recomendado</span><strong>{report.step3.recomendado ? 'Sí' : 'No'}</strong></div>
              <div><span>Criterio</span><strong>{report.step3.criterio}</strong></div>
              <div><span>Motivo</span><strong>{report.step3.motivo}</strong></div>
            </div>
            {report.step3.warning && <p className="empty">{report.step3.warning}</p>}
          </section>

          <section className="card">
            <h2>Paso 4 - Reporte listo para ticket</h2>
            <div className="toolbar">
              <button onClick={() => onCopy(report.step4.zendesk_text)}>Copiar Zendesk</button>
              <button onClick={() => onCopy(report.step4.redmine_text)}>Copiar Redmine</button>
              <button onClick={() => onExportReport(report.step4.zendesk_text, 'reporte_zendesk.txt')}>Exportar TXT</button>
            </div>
            <div className="report-text">
              <pre>{report.step4.zendesk_text}</pre>
            </div>
          </section>
        </main>
      )}
    </div>
  )
}

export default function App() {
  const [auth, setAuth] = useState({ username: '', password: '' })
  const [token, setToken] = useState(localStorage.getItem('auth_token') || '')
  const [authError, setAuthError] = useState('')

  const onLogin = async () => {
    setAuthError('')
    try {
      const fd = new FormData()
      fd.append('username', auth.username)
      fd.append('password', auth.password)
      const res = await fetch('/auth/login', { method: 'POST', body: fd })
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: 'Credenciales inválidas' }))
        throw new Error(err.detail || 'Credenciales inválidas')
      }
      const data = await res.json()
      localStorage.setItem('auth_token', data.token)
      setToken(data.token)
      setAuth({ username: '', password: '' })
    } catch (err) {
      setAuthError(err.message || 'Credenciales inválidas')
    }
  }

  const onLogout = async () => {
    try {
      await fetch('/auth/logout', {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      })
    } catch {
      // ignore
    }
    localStorage.removeItem('auth_token')
    setToken('')
  }

  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={
          <LoginPage
            auth={auth}
            setAuth={setAuth}
            onLogin={onLogin}
            authError={authError}
            token={token}
          />
        } />
        <Route path="/app" element={
          <RequireAuth token={token}>
            <MainApp token={token} onLogout={onLogout} />
          </RequireAuth>
        } />
        <Route path="*" element={<Navigate to={token ? '/app' : '/login'} replace />} />
      </Routes>
    </BrowserRouter>
  )
}
