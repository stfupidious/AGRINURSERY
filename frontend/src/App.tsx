import { useEffect, useState } from 'react'
import { Activity, BarChart3, Bell, Cpu, Flower2, Gauge, Leaf, Menu, PanelsTopLeft, Settings2, Sprout, X, Timer } from 'lucide-react'
import { api } from './api'
import { useResource } from './hooks'
import { Dashboard, LiveMonitoring, Nursery3D, BatchManagement, GrowthRecords, AiPredictions, AlertsPage, HistoryPage, DeviceNetwork, SettingsPage, CropsPage, GerminationEstimation } from './views'
import { Breadcrumb } from './components/ui'

type PageId = 'dashboard' | 'live' | 'nursery3d' | 'crops' | 'batches' | 'growth' | 'germination' | 'ai' | 'alerts' | 'history' | 'device' | 'settings'
type NavItem = { id: PageId; label: string; icon: typeof Leaf }
const groups: { label?: string; items: NavItem[] }[] = [
  { label: 'WORKSPACE', items: [{ id: 'dashboard', label: 'Overview', icon: PanelsTopLeft }] },
  { label: 'MONITOR', items: [{ id: 'live', label: 'Live environment', icon: Activity }, { id: 'alerts', label: 'Alerts', icon: Bell }] },
  { label: 'SEEDS & CROPS', items: [{ id: 'batches', label: 'Seedlings & batches', icon: Sprout }, { id: 'growth', label: 'Growth records', icon: BarChart3 }, { id: 'crops', label: 'Crop catalogue', icon: Leaf }] },
  { label: 'GERMINATION', items: [{ id: 'germination', label: 'Crop germination', icon: Timer }, { id: 'ai', label: 'Batch predictions', icon: Flower2 }] },
  { label: 'RECORDS & SYSTEM', items: [{ id: 'history', label: 'Monitoring history', icon: Activity }, { id: 'device', label: 'Device status', icon: Cpu }, { id: 'settings', label: 'Nursery settings', icon: Settings2 }, { id: 'nursery3d', label: '3D nursery view', icon: Gauge }] },
]
const pageNames: Record<PageId, string> = { dashboard: 'Overview', live: 'Live environment', nursery3d: 'Interactive 3D nursery', crops: 'Crop catalogue', batches: 'Seedlings & batches', growth: 'Growth records', germination: 'Crop germination', ai: 'Batch estimates', alerts: 'Alerts & notifications', history: 'Monitoring history', device: 'Device status', settings: 'Settings' }
function pageFromHash(): PageId {
  const id = window.location.hash.replace(/^#\/?/, '')
  return Object.prototype.hasOwnProperty.call(pageNames, id) ? id as PageId : 'dashboard'
}

export default function App() {
  const [page, setPage] = useState<PageId>(pageFromHash)
  const [mobileOpen, setMobileOpen] = useState(false)
  const health = useResource(() => api.health(), 30000)
  const site = useResource(() => api.settings(), 60000)
  const healthState = health.data?.status === 'ok' ? 'online' : health.error ? 'offline' : 'checking'
  useEffect(() => { document.title = `${pageNames[page]} · AgriNursery AI` }, [page])
  useEffect(() => {
    const syncPage = () => { setPage(pageFromHash()); setMobileOpen(false) }
    window.addEventListener('hashchange', syncPage)
    return () => window.removeEventListener('hashchange', syncPage)
  }, [])
  useEffect(() => {
    if (!mobileOpen) return
    const closeOnEscape = (event: KeyboardEvent) => { if (event.key === 'Escape') setMobileOpen(false) }
    window.addEventListener('keydown', closeOnEscape)
    return () => window.removeEventListener('keydown', closeOnEscape)
  }, [mobileOpen])
  const navigate = (id: string) => {
    if (!Object.prototype.hasOwnProperty.call(pageNames, id)) return
    const target = id as PageId
    setPage(target)
    setMobileOpen(false)
    if (window.location.hash !== `#/${target}`) window.location.hash = `/${target}`
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }
  const pageTitle = pageNames[page]
  const currentGroup = groups.find(group => group.items.some(item => item.id === page))?.label || 'WORKSPACE'
  return <div className="app-shell">
    {mobileOpen && <button className="mobile-scrim" aria-label="Close navigation" onClick={() => setMobileOpen(false)} />}
    <aside className={`sidebar ${mobileOpen ? 'sidebar-open' : ''}`}>
      <div className="brand"><span className="brand-mark"><Sprout size={23} /></span><div><strong>AgriNursery<span> AI</span></strong><small>SMART NURSERY SYSTEM</small></div><button className="mobile-close icon-button" onClick={() => setMobileOpen(false)} aria-label="Close menu"><X size={18} /></button></div>
      <div className="site-select"><span className="site-avatar" aria-hidden="true">AN</span><span><small>MONITORING AREA</small><strong>{site.data?.monitoring_area || (site.error ? "Area unavailable" : site.data ? "No area configured" : "Loading area...")}</strong></span></div>
      <nav className="side-nav" id="primary-navigation" aria-label="Main navigation">{groups.map(group => <div className="nav-group" key={group.label}><span className="nav-label">{group.label}</span>{group.items.map(item => { const Icon = item.icon; return <button key={item.id} className={`nav-item ${page === item.id ? "nav-active" : ""}`} aria-current={page === item.id ? "page" : undefined} onClick={() => navigate(item.id)}><Icon size={17} strokeWidth={1.8} /><span>{item.label}</span></button> })}</div>)}</nav>
      <div className="sidebar-bottom"><div className="side-status"><span className={`side-status-dot ${healthState}`} /><div><strong>{health.data?.status === "ok" ? "Backend available" : health.error ? "Backend unavailable" : "Connecting to backend"}</strong><small>{health.data?.status === "ok" ? "Database service is responding" : "Sensor status is shown on the monitoring pages"}</small></div></div><div className="sidebar-footer"><span>AGRINURSERY</span><span>v1.0</span></div></div>
    </aside>
    <div className="main-shell">
      <header className="topbar"><div className="topbar-left"><button className="mobile-menu icon-button" aria-label="Open navigation" aria-expanded={mobileOpen} aria-controls="primary-navigation" onClick={() => setMobileOpen(true)}><Menu size={19} /></button><Breadcrumb items={["AgriNursery", currentGroup.toLowerCase(), pageTitle]} /></div><div className="topbar-right"><span className="today-date">{new Intl.DateTimeFormat("en-PH", { timeZone: "Asia/Manila", weekday: "short", month: "short", day: "numeric" }).format(new Date())}</span><span className={`top-health health-${healthState}`} aria-label={health.data?.status === "ok" ? "Backend service available" : health.error ? "Backend service unavailable" : "Connecting to backend"}><i />{health.data?.status === "ok" ? "Backend available" : health.error ? "Backend unavailable" : "Connecting"}</span><span className="avatar-small" aria-label="AgriNursery">AN</span></div></header>
      <main className="main-content">
        {page === 'dashboard' && <Dashboard onNavigate={navigate} />}
        {page === 'live' && <LiveMonitoring onNavigate={navigate} />}
        {page === 'nursery3d' && <Nursery3D />}
        {page === 'crops' && <CropsPage />}
        {page === 'batches' && <BatchManagement />}
        {page === 'growth' && <GrowthRecords />}
        {page === 'germination' && <GerminationEstimation />}
        {page === 'ai' && <AiPredictions />}
        {page === 'alerts' && <AlertsPage />}
        {page === 'history' && <HistoryPage />}
        {page === 'device' && <DeviceNetwork />}
        {page === 'settings' && <SettingsPage />}
        <footer className="app-footer"><span>AgriNursery <i>·</i> nursery monitoring</span><span>Measurements appear after a device update.</span></footer>
      </main>
    </div>
  </div>
}
