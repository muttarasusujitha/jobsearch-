import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, NavLink, Route, Routes, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import {
  Activity, ArrowDownUp, ArrowLeft, ArrowRight, ArrowUpRight, BadgeCheck, Bell,
  BriefcaseBusiness, Building2, CalendarDays, Check, CheckCircle2, ChevronDown,
  ChevronRight, CircleHelp, Clock3, ExternalLink, FileText, Filter, GraduationCap,
  LayoutDashboard, Link2, LoaderCircle, LogIn, MapPin, Menu, Plus, RefreshCw,
  Search, Settings2, ShieldCheck, SlidersHorizontal, Sparkles, Target, Upload,
  UserRound, UsersRound, X,
} from 'lucide-react'

const API_BASE = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000'
const DEMO = import.meta.env.VITE_DEMO === '1'
const SOURCE_AUTO_FETCH_COOLDOWN_MS = 30 * 60 * 1000

async function api(path, options = {}) {
  const response = await fetch(`${API_BASE}/api/v1${path}`, {
    ...options,
    headers: { ...(options.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }), ...options.headers },
  })
  if (!response.ok) {
    let message = `Request failed (${response.status})`
    try { message = (await response.json()).detail || message } catch { /* keep status text */ }
    throw new Error(message)
  }
  return response.json()
}

const SOURCE_OPTIONS = [
  ['linkedin', 'LinkedIn', 'Sign in once; fetch matching openings into your dashboard.'],
  ['naukri', 'Naukri', 'Sign in once; fetch matching openings into your dashboard.'],
  ['amazon', 'Amazon Jobs', 'Public career site feed.'],
  ['oracle', 'Oracle career sites', 'Public career site feed.'],
  ['smartrecruiters', 'SmartRecruiters', 'Public employer career boards.'],
  ['workday', 'Workday', 'Public employer career boards.'],
  ['successfactors', 'SuccessFactors', 'Public employer career boards.'],
  ['greenhouse', 'Greenhouse', 'Public employer career boards.'],
  ['lever', 'Lever', 'Public employer career boards.'],
  ['ashby', 'Ashby', 'Public employer career boards.'],
  ['wellfound', 'Wellfound', 'Sign in and search startup roles.'],
]

const PORTALS = [
  { name: 'Indeed', caption: 'Search by role and location', href: (role, location) => `https://in.indeed.com/jobs?${new URLSearchParams({ q: role, l: location })}`, mark: 'in', color: 'bg-blue-50 text-blue-700' },
  { name: 'Foundit', caption: 'Search by role and location', href: (role, location) => `https://www.foundit.in/srp/results?${new URLSearchParams({ query: role, locations: location })}`, mark: 'f', color: 'bg-orange-50 text-orange-700' },
  { name: 'Instahyre', caption: 'Open your profile-matched jobs', href: () => 'https://www.instahyre.com/', mark: 'i', color: 'bg-violet-50 text-violet-700' },
  { name: 'Cutshort', caption: 'Open the job search page', href: () => 'https://cutshort.io/search-jobs', mark: 'c', color: 'bg-emerald-50 text-emerald-700' },
]

const NAV = [
  { title: 'Workspace', links: [
    { to: '/', label: 'Overview', icon: LayoutDashboard, end: true },
    { to: '/openings', label: 'Job openings', icon: BriefcaseBusiness },
    { to: '/companies', label: 'Companies', icon: Building2 },
    { to: '/pipeline', label: 'Application tracker', icon: Activity },
  ] },
  { title: 'My job search', links: [
    { to: '/sources', label: 'Job sources', icon: Link2 },
    { to: '/linkedin-search', label: 'LinkedIn search', icon: Search },
    { to: '/naukri-search', label: 'Naukri search', icon: Search },
    { to: '/settings', label: 'Profile & preferences', icon: Settings2 },
  ] },
]

function slug(value = '') {
  return value.toLowerCase().normalize('NFKD').replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')
}

function experienceInfo(job) {
  const text = `${job.title || ''} ${job.description || ''}`.replace(/[–—]/g, '-').toLowerCase()
  const range = text.match(/(\d{1,2})\s*(?:-|to)\s*(\d{1,2})\s*(?:years?|yrs?)/)
  if (range) return { label: `${range[1]}-${range[2]} years`, entry: Number(range[2]) <= 1 }
  if (/\b(fresher|freshers|entry[- ]level|new grad|graduate trainee|junior)\b/.test(text)) return { label: 'Fresher / entry level', entry: true }
  const plus = text.match(/(\d{1,2})\s*\+\s*(?:years?|yrs?)/)
  if (plus) return { label: `${plus[1]}+ years`, entry: Number(plus[1]) <= 1 }
  const single = text.match(/(?:minimum|min\.?|at least)\s*(\d{1,2})\s*(?:years?|yrs?)/)
  if (single) return { label: `${single[1]}+ years`, entry: Number(single[1]) <= 1 }
  return { label: 'Not listed', entry: false }
}

function educationInfo(job) {
  const text = `${job.title || ''} ${plainDescription(job.description || '')}`.toLowerCase()
  if (/\b(?:b\.?\s?(?:tech|e|sc|ca)|bachelor(?:'?s)? degree|undergraduate degree)\b/.test(text)) return 'Bachelor\'s degree'
  if (/\b(?:m\.?\s?(?:tech|e|sc|ba|ca)|master(?:'?s)? degree|postgraduate degree)\b/.test(text)) return 'Master\'s degree'
  if (/\b(?:graduate|graduation)\b/.test(text)) return 'Graduate required'
  if (/\b(?:high school|secondary school|12th pass|diploma)\b/.test(text)) return 'School / diploma'
  return 'Not listed'
}

function deadlineInfo(job) {
  const value = job.application_deadline || job.deadline || job.closing_date || job.closingDate
  if (!value) return 'Not listed'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  return date.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
}

function contactInfo(job) {
  const text = plainDescription(job.description || '')
  return {
    email: text.match(/[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/i)?.[0],
    phone: text.match(/(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{2,4}\)?[\s.-]?)?\d{3,5}[\s.-]\d{4}/)?.[0],
  }
}

function sourceSearchUrl(platform, role, location) {
  if (platform === 'linkedin') return `https://www.linkedin.com/jobs/search/?${new URLSearchParams({ keywords: role, location })}`
  return `https://www.naukri.com/${slug(role)}-jobs${location ? `-in-${slug(location)}` : ''}`
}

function relativeDate(value) {
  if (!value) return 'Recently added'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'Recently added'
  const days = Math.max(0, Math.floor((Date.now() - date.getTime()) / 86400000))
  if (days === 0) return 'Today'
  if (days === 1) return 'Yesterday'
  if (days < 30) return `${days} days ago`
  return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

function statusLabel(value = 'discovered') {
  return value.replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function useJobData() {
  const [jobs, setJobs] = useState([])
  const [profile, setProfile] = useState(null)
  const [connections, setConnections] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const reload = useCallback(async () => {
    try {
      const [jobRows, profileRow, connectionRows] = await Promise.all([
        api('/jobs'), api('/profile'), api('/connections'),
      ])
      setJobs(Array.isArray(jobRows) ? jobRows : [])
      setProfile(profileRow)
      setConnections(connectionRows)
      setError('')
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { reload() }, [reload])
  return { jobs, profile, connections, loading, error, reload, setProfile, setConnections }
}

function App() {
  const data = useJobData()
  const [loginTasks, setLoginTasks] = useState(() => {
    try { return JSON.parse(localStorage.getItem('job-agent-login-tasks') || '{}') } catch { return {} }
  })
  const [toast, setToast] = useState('')
  const [agentBusy, setAgentBusy] = useState(false)

  useEffect(() => { localStorage.setItem('job-agent-login-tasks', JSON.stringify(loginTasks)) }, [loginTasks])
  useEffect(() => {
    const running = Object.values(loginTasks).some((task) => task.status === 'running')
    if (!running) return undefined
    const timer = window.setInterval(async () => {
      const updates = {}
      for (const [platform, task] of Object.entries(loginTasks)) {
        if (task.status !== 'running') continue
        try { updates[platform] = await api(`/agents/${task.task_id}`) } catch { /* retry next poll */ }
      }
      if (Object.keys(updates).length) {
        setLoginTasks((current) => {
          const next = { ...current }
          Object.entries(updates).forEach(([platform, result]) => { next[platform] = { ...next[platform], ...result } })
          return next
        })
        Object.entries(updates).forEach(([platform, result]) => {
          if (result.status === 'running') return
          Object.keys(localStorage).forEach((key) => {
            if (key.startsWith(`job-agent-auto-fetch:${platform}:`)) localStorage.removeItem(key)
          })
        })
        if (Object.values(updates).some((task) => task.status !== 'running')) data.reload()
      }
    }, 1400)
    return () => window.clearInterval(timer)
  }, [loginTasks, data.reload])

  useEffect(() => {
    if (!toast) return undefined
    const timer = window.setTimeout(() => setToast(''), 3500)
    return () => window.clearTimeout(timer)
  }, [toast])

  const startLogin = async (platform) => {
    try {
      const task = await api('/agents', { method: 'POST', body: JSON.stringify({ action: 'login', platform }) })
      setLoginTasks((current) => ({ ...current, [platform]: { task_id: task.task_id, status: 'running', finished: false } }))
      setToast(`Sign in to ${platform === 'linkedin' ? 'LinkedIn' : 'Naukri'} in the browser window.`)
    } catch (err) { setToast(err.message) }
  }

  const finishLogin = async (platform) => {
    const task = loginTasks[platform]
    if (!task?.task_id) return
    try {
      await api(`/agents/${task.task_id}/finish-login`, { method: 'POST' })
      setLoginTasks((current) => ({ ...current, [platform]: { ...current[platform], finished: true } }))
      setToast('Checking your sign-in. Keep the browser window open.')
    } catch (err) { setToast(err.message) }
  }

  const runAgent = useCallback(async (action, body = {}) => {
    setAgentBusy(true)
    try {
      const result = await api('/agents', { method: 'POST', body: JSON.stringify({ action, ...body }) })
      setToast(`${action === 'discover' ? 'Job search' : action === 'run' ? 'Find and apply' : 'Update'} started.`)
      const deadline = Date.now() + 15 * 60 * 1000
      while (result.task_id && Date.now() < deadline) {
        await new Promise((resolve) => window.setTimeout(resolve, 1500))
        try {
          const task = await api(`/agents/${result.task_id}`)
          if (task.status === 'running') continue
          await data.reload()
          setToast(task.status === 'completed'
            ? (action === 'discover' ? 'Search complete. Openings are ready in the source cards.' : action === 'run' ? 'Search and application run complete. Check the pipeline and Agent activity.' : 'Update complete.')
            : `${action === 'discover' ? 'Job search' : 'Update'} failed. Check Agent activity.`)
          return { ...result, ...task }
        } catch { /* retry the status check while the task is running */ }
      }
      await data.reload()
      setToast('Search is taking longer. Check Agent activity for progress.')
      return result
    } catch (err) { setToast(err.message); return null }
    finally { setAgentBusy(false) }
  }, [data.reload])

  const experience = data.profile?.preferences?.max_required_experience_years ?? 1
  return (
    <div className="min-h-screen bg-canvas text-ink">
      <div className="flex min-h-screen">
        <Sidebar profile={data.profile} />
        <div className="min-w-0 flex-1 lg:pl-0">
          <Topbar profile={data.profile} />
          <main className="mx-auto max-w-[1500px] px-4 pb-12 pt-6 sm:px-7 lg:px-10 lg:pt-8">
            {data.error && <div className="mb-5 rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">Backend connection issue: {data.error}</div>}
            <Routes>
              <Route path="/" element={<Overview {...data} experience={experience} runAgent={runAgent} agentBusy={agentBusy} />} />
              <Route path="/openings" element={<OpeningsPage jobs={data.jobs} loading={data.loading} />} />
              <Route path="/jobs/:jobId" element={<OpeningPage jobs={data.jobs} reload={data.reload} />} />
              <Route path="/companies" element={<CompaniesPage jobs={data.jobs} />} />
              <Route path="/companies/:companyKey" element={<CompanyPage jobs={data.jobs} />} />
              <Route path="/pipeline" element={<PipelinePage jobs={data.jobs} />} />
              <Route path="/sources" element={<SourcesPage profile={data.profile} connections={data.connections} loginTasks={loginTasks} startLogin={startLogin} finishLogin={finishLogin} />} />
              <Route path="/linkedin-search" element={<BoardSearchPage platform="linkedin" profile={data.profile} connections={data.connections} jobs={data.jobs} runAgent={runAgent} agentBusy={agentBusy} startLogin={startLogin} />} />
              <Route path="/naukri-search" element={<BoardSearchPage platform="naukri" profile={data.profile} connections={data.connections} jobs={data.jobs} runAgent={runAgent} agentBusy={agentBusy} startLogin={startLogin} />} />
              <Route path="/settings" element={<SettingsPage profile={data.profile} setProfile={data.setProfile} reload={data.reload} runAgent={runAgent} />} />
              <Route path="/resume" element={<SetupProfile reload={data.reload} />} />
              <Route path="/activity" element={<ActivityPage />} />
              <Route path="*" element={<NotFound />} />
            </Routes>
          </main>
        </div>
      </div>
      {toast && <div className="fixed bottom-5 right-5 z-50 flex max-w-sm items-start gap-3 rounded-2xl bg-ink px-4 py-3 text-sm text-white shadow-xl"><Sparkles size={17} className="mt-0.5 shrink-0 text-violet-300" />{toast}</div>}
      {agentBusy && <div className="fixed inset-x-0 top-0 z-50 h-1 overflow-hidden bg-violet-100"><div className="h-full w-1/3 animate-pulse bg-brand" /></div>}
    </div>
  )
}

function Sidebar({ profile }) {
  const [mobileOpen, setMobileOpen] = useState(false)
  const name = [profile?.personal?.first_name, profile?.personal?.last_name].filter(Boolean).join(' ') || 'Your profile'
  return (
    <>
      <button className="fixed left-3 top-3 z-50 rounded-xl border border-slate-200 bg-white p-2.5 shadow-sm lg:hidden" onClick={() => setMobileOpen((value) => !value)} aria-label="Toggle menu"><Menu size={20} /></button>
      {mobileOpen && <button className="fixed inset-0 z-30 bg-slate-950/30 lg:hidden" onClick={() => setMobileOpen(false)} aria-label="Close menu" />}
      <aside className={`fixed inset-y-0 left-0 z-40 flex w-[260px] flex-col border-r border-slate-200/80 bg-white px-4 py-5 transition-transform lg:sticky lg:top-0 lg:h-screen lg:translate-x-0 ${mobileOpen ? 'translate-x-0' : '-translate-x-full'}`}>
        <Link to="/" className="mb-9 flex items-center gap-3 px-2" onClick={() => setMobileOpen(false)}>
          <span className="grid size-10 place-items-center rounded-2xl bg-brand text-white shadow-lg shadow-violet-200"><BriefcaseBusiness size={21} /></span>
          <span><span className="block text-[15px] font-extrabold tracking-tight">Job Agent</span><span className="block text-xs text-muted">Your search workspace</span></span>
        </Link>
        <NavLink to="/resume" onClick={() => setMobileOpen(false)} className="mb-6 flex shrink-0 items-center justify-center gap-2 rounded-xl bg-brand px-4 py-3 text-sm font-bold text-white shadow-md shadow-violet-200 hover:bg-brand-dark"><Upload size={18} />Upload resume</NavLink>
        {NAV.map((group) => <div className="mb-7" key={group.title}>
          <p className="mb-2 px-3 text-[10px] font-bold uppercase tracking-[.16em] text-slate-400">{group.title}</p>
          <nav className="space-y-1">
            {group.links.map(({ to, label, icon: Icon, end }) => <NavLink key={to} to={to} end={end} onClick={() => setMobileOpen(false)} className={({ isActive }) => `group flex items-center gap-3 rounded-xl px-3 py-2.5 text-[13px] font-semibold transition ${isActive ? 'bg-lilac text-brand' : 'text-slate-600 hover:bg-slate-50 hover:text-ink'}`}>
              <Icon size={17} strokeWidth={2.1} /><span>{label}</span>
            </NavLink>)}
          </nav>
        </div>)}
        <div className="mt-auto rounded-2xl border border-violet-100 bg-gradient-to-br from-violet-50 to-white p-4">
          <div className="mb-2 flex items-center gap-2 text-xs font-bold text-ink"><Target size={15} className="text-brand" />Current target</div>
          <p className="text-xs leading-5 text-slate-600">{profile?.preferences?.max_required_experience_years === 1 ? 'Fresher and 0–1 year openings' : 'Openings matched to your preferences'}</p>
          <Link to="/settings" className="mt-3 inline-flex items-center gap-1 text-xs font-bold text-brand">Edit preferences <ArrowRight size={13} /></Link>
        </div>
        <div className="mt-4 flex items-center gap-3 rounded-xl px-2 py-2">
          <span className="grid size-9 place-items-center rounded-full bg-slate-100 text-slate-600"><UserRound size={17} /></span>
          <span className="min-w-0"><span className="block truncate text-xs font-bold">{name}</span><span className="block text-[11px] text-muted">Application tracker</span></span>
          <ShieldCheck size={16} className="ml-auto text-emerald-500" />
        </div>
      </aside>
    </>
  )
}

function Topbar({ profile }) {
  const navigate = useNavigate()
  const [query, setQuery] = useState('')
  const name = profile?.personal?.first_name || 'there'
  return (
    <header className="sticky top-0 z-20 border-b border-slate-200/70 bg-white/90 backdrop-blur-xl">
      <div className="mx-auto flex h-[70px] max-w-[1500px] items-center gap-3 px-4 pl-16 sm:px-7 sm:pl-16 lg:px-10">
        <div className="hidden min-w-0 sm:block"><p className="text-[11px] font-semibold uppercase tracking-[.12em] text-muted">Job search</p><p className="truncate text-sm font-bold">Welcome back, {name}</p></div>
        <form className="ml-auto flex w-full max-w-[470px] items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 focus-within:border-violet-300 focus-within:bg-white focus-within:ring-4 focus-within:ring-violet-50" onSubmit={(event) => { event.preventDefault(); navigate(`/openings?q=${encodeURIComponent(query)}`) }}>
          <Search size={17} className="shrink-0 text-slate-400" /><input className="min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-slate-400" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search roles, companies, skills..." /><kbd className="hidden rounded-md border border-slate-200 bg-white px-1.5 py-0.5 text-[10px] text-slate-400 md:inline">ENTER</kbd>
        </form>
        <Link to="/sources" className="grid size-10 shrink-0 place-items-center rounded-xl border border-slate-200 text-slate-500 hover:bg-slate-50" aria-label="Job sources"><Bell size={17} /></Link>
      </div>
    </header>
  )
}

function PageHeading({ eyebrow, title, description, action }) {
  return <div className="mb-6 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between"><div><p className="mb-1 text-[11px] font-bold uppercase tracking-[.14em] text-brand">{eyebrow}</p><h1 className="text-2xl font-extrabold tracking-tight sm:text-[28px]">{title}</h1>{description && <p className="mt-1.5 max-w-2xl text-sm leading-6 text-muted">{description}</p>}</div>{action}</div>
}

function StatCard({ icon: Icon, label, value, foot, accent = 'violet', to }) {
  const styles = { violet: 'bg-violet-50 text-violet-700', blue: 'bg-sky-50 text-sky-700', green: 'bg-emerald-50 text-emerald-700', orange: 'bg-orange-50 text-orange-700' }
  const content = <><div className="flex items-center justify-between"><p className="text-xs font-semibold text-slate-500">{label}</p><span className={`grid size-9 place-items-center rounded-xl ${styles[accent]}`}><Icon size={18} /></span></div><p className="mt-4 text-[28px] font-extrabold tracking-tight">{value}</p><p className="mt-1 text-xs text-muted">{foot}</p>{to && <span className="mt-3 inline-flex items-center gap-1 text-xs font-bold text-brand">View all <ChevronRight size={14} /></span>}</>
  const className = "block rounded-2xl border border-slate-200/80 bg-white p-5 shadow-[0_2px_10px_rgba(30,41,59,.025)] transition hover:border-violet-200 hover:shadow-[0_8px_22px_rgba(65,63,150,.08)]"
  return to ? <Link to={to} className={className} aria-label={`View ${label}`}>{content}</Link> : <div className={className}>{content}</div>
}

function Overview({ jobs, profile, loading, experience, runAgent, agentBusy }) {
  const featured = jobs.filter((job) => job.status !== 'skipped').slice(0, 4)
  const companies = useMemo(() => companyGroups(jobs).slice(0, 4), [jobs])
  const entryLevel = jobs.filter((job) => experienceInfo(job).entry).length
  const review = jobs.filter((job) => ['discovered', 'matched', 'approved'].includes(job.status)).length
  const applied = jobs.filter((job) => ['applied', 'viewed', 'shortlisted', 'interview', 'offer'].includes(job.status)).length
  return <>
    <section className="relative mb-6 overflow-hidden rounded-[26px] bg-gradient-to-r from-[#33328f] via-[#504dde] to-[#716df2] px-6 py-7 text-white shadow-xl shadow-violet-200/60 sm:px-9 sm:py-9">
      <div className="pointer-events-none absolute -right-20 -top-28 size-80 rounded-full border-[42px] border-white/5" /><div className="pointer-events-none absolute right-40 top-28 size-28 rounded-full bg-white/5 blur-xl" />
      <div className="relative flex flex-col gap-7 md:flex-row md:items-end md:justify-between"><div className="max-w-2xl"><div className="mb-3 inline-flex items-center gap-2 rounded-full bg-white/10 px-3 py-1.5 text-[11px] font-semibold text-violet-100"><Sparkles size={14} />Your daily job search</div><h1 className="text-2xl font-extrabold leading-tight tracking-tight sm:text-[32px]">Find the right opening.<br className="hidden sm:block" /> Apply when you’re ready.</h1><p className="mt-3 max-w-xl text-sm leading-6 text-indigo-100">Jobs are scored against your resume and preferences. Choose Find &amp; apply when you want the agent to submit eligible applications.</p></div><button onClick={() => runAgent('discover')} disabled={DEMO || agentBusy || !profile?.configured} className="inline-flex h-11 shrink-0 items-center justify-center gap-2 rounded-xl bg-white px-5 text-sm font-bold text-brand shadow-lg transition hover:bg-violet-50 disabled:cursor-not-allowed disabled:opacity-60"><Search size={16} />Find new openings</button><button onClick={() => runAgent('run')} disabled={DEMO || agentBusy || !profile?.configured} className="inline-flex h-11 shrink-0 items-center justify-center gap-2 rounded-xl border border-white/40 bg-white/15 px-5 text-sm font-bold text-white shadow-lg transition hover:bg-white/25 disabled:cursor-not-allowed disabled:opacity-60"><ShieldCheck size={16} />Find &amp; apply</button></div>
    </section>
    {!profile?.configured && <div className="mb-6 flex flex-col gap-3 rounded-2xl border border-amber-200 bg-amber-50 p-5 sm:flex-row sm:items-center sm:justify-between"><div><p className="font-bold text-amber-950">Set up your resume profile first</p><p className="mt-1 text-sm text-amber-800">Upload your resume and choose roles, locations, and a 0–1 year experience target.</p></div><Link to="/settings" className="inline-flex h-10 items-center justify-center gap-2 rounded-xl bg-amber-900 px-4 text-sm font-bold text-white">Set up profile <ArrowRight size={15} /></Link></div>}
    <div className="mb-7 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <StatCard icon={BriefcaseBusiness} label="Openings found" value={loading ? '—' : jobs.length.toLocaleString()} foot="View all openings from enabled sources" to="/openings?all=1" />
      <StatCard icon={GraduationCap} label="Fresher / 0–1 year" value={loading ? '—' : entryLevel.toLocaleString()} foot="Roles with entry-level experience listed" accent="blue" to="/openings" />
      <StatCard icon={Clock3} label="Ready to review" value={loading ? '—' : review.toLocaleString()} foot="Openings waiting for your decision" accent="orange" to="/openings?view=review" />
      <StatCard icon={CheckCircle2} label="In your pipeline" value={loading ? '—' : applied.toLocaleString()} foot="Applications and follow-ups tracked" accent="green" to="/pipeline" />
    </div>
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1.65fr)_minmax(300px,.8fr)]">
      <section className="rounded-2xl border border-slate-200/80 bg-white p-5 sm:p-6"><div className="mb-5 flex items-center justify-between"><div><h2 className="font-extrabold">Recommended openings</h2><p className="mt-1 text-xs text-muted">Recent matches from your enabled sources</p></div><Link to="/openings?all=1" className="inline-flex items-center gap-1 text-xs font-bold text-brand">All openings <ChevronRight size={15} /></Link></div>{loading ? <Loading /> : featured.length ? <div className="grid gap-3 sm:grid-cols-2">{featured.map((job) => <OpeningCard key={job.id} job={job} compact />)}</div> : <EmptyState icon={BriefcaseBusiness} title="No openings yet" text="Connect a job source or fetch new openings to start your list." action={<Link to="/sources" className="text-sm font-bold text-brand">Connect job sources</Link>} />}</section>
      <section className="rounded-2xl border border-slate-200/80 bg-white p-5 sm:p-6"><div className="mb-4 flex items-center justify-between"><div><h2 className="font-extrabold">Companies hiring</h2><p className="mt-1 text-xs text-muted">Companies with openings in your list</p></div><Link to="/companies" className="grid size-8 place-items-center rounded-lg text-slate-400 hover:bg-slate-50"><ArrowUpRight size={16} /></Link></div>{companies.length ? <div className="space-y-1">{companies.map((company) => <CompanyRow key={company.key} company={company} />)}</div> : <EmptyState icon={Building2} title="Company list will show here" text="Discover openings to see companies with jobs." />}</section>
    </div>
    <div className="mt-6 flex flex-col gap-3 rounded-2xl border border-violet-100 bg-violet-50/80 p-4 sm:flex-row sm:items-center sm:justify-between sm:px-5"><div className="flex items-start gap-3"><span className="grid size-9 shrink-0 place-items-center rounded-xl bg-white text-brand"><ShieldCheck size={18} /></span><div><p className="text-sm font-bold">Automated applications for supported sources</p><p className="mt-0.5 text-xs text-slate-600">Find and apply runs matching jobs within your configured limits. Logins, CAPTCHAs, unanswered questions, and unsupported forms go to Agent activity.</p></div></div><span className="rounded-full bg-white px-3 py-1.5 text-xs font-bold text-brand">Experience target: {experience === 1 ? '0–1 year' : `up to ${experience} years`}</span></div>
  </>
}

function companyGroups(jobs) {
  const map = new Map()
  jobs.forEach((job) => {
    const name = job.company?.trim() || 'Company not listed'
    const key = slug(name)
    const current = map.get(key) || { key, name, count: 0, jobs: [], platforms: new Set() }
    current.count += 1; current.jobs.push(job); current.platforms.add(job.platform)
    map.set(key, current)
  })
  return [...map.values()].sort((a, b) => b.count - a.count || a.name.localeCompare(b.name))
}

function CompanyRow({ company }) {
  return <Link to={`/companies/${company.key}`} className="group flex items-center gap-3 rounded-xl px-2 py-2.5 transition hover:bg-slate-50"><span className="grid size-10 shrink-0 place-items-center rounded-xl bg-slate-100 text-sm font-extrabold text-slate-600">{company.name.slice(0, 1).toUpperCase()}</span><span className="min-w-0 flex-1"><span className="block truncate text-sm font-bold">{company.name}</span><span className="mt-0.5 block text-xs text-muted">{company.count} {company.count === 1 ? 'opening' : 'openings'}</span></span><ChevronRight size={16} className="text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-brand" /></Link>
}

function OpeningsPage({ jobs, loading }) {
  const [searchParams, setSearchParams] = useSearchParams()
  const [query, setQuery] = useState(searchParams.get('q') || '')
  const [source, setSource] = useState('all')
  const [status, setStatus] = useState('all')
  const [entryOnly, setEntryOnly] = useState(searchParams.get('all') !== '1')
  const [includeUnknown, setIncludeUnknown] = useState(false)
  const reviewOnly = searchParams.get('view') === 'review'
  const platforms = useMemo(() => [...new Set(jobs.map((job) => job.platform).filter(Boolean))].sort(), [jobs])
  const filtered = useMemo(() => jobs.filter((job) => {
    const haystack = `${job.title || ''} ${job.company || ''} ${job.location || ''} ${job.description || ''} ${job.platform || ''}`.toLowerCase()
    const info = experienceInfo(job)
    return (!query || haystack.includes(query.toLowerCase()))
      && (source === 'all' || job.platform === source)
      && (status === 'all' || job.status === status)
      && (!reviewOnly || ['discovered', 'matched', 'approved'].includes(job.status))
      && (!entryOnly || info.entry || (includeUnknown && info.label === 'Not listed'))
  }).sort((a, b) => (b.score ?? -1) - (a.score ?? -1)), [jobs, query, source, status, entryOnly, includeUnknown])
  const setSearch = (value) => { setQuery(value); setSearchParams(value ? { q: value } : {}) }
  return <>
    <PageHeading eyebrow="Your job list" title="Job openings" description="Review matched openings, open the original listing, or use Find & apply to submit eligible applications from your saved profile." action={<span className="rounded-full bg-violet-50 px-3 py-2 text-xs font-bold text-brand">{filtered.length} shown</span>} />
    <section className="mb-5 rounded-2xl border border-slate-200/80 bg-white p-4 sm:p-5">
      <div className="grid gap-3 lg:grid-cols-[minmax(220px,1fr)_170px_170px_auto]"><label className="flex h-11 items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 focus-within:border-violet-300 focus-within:bg-white"><Search size={17} className="text-slate-400" /><input className="w-full bg-transparent text-sm outline-none" placeholder="Search title, company, or skill" value={query} onChange={(event) => setSearch(event.target.value)} /></label><select className="h-11 rounded-xl border border-slate-200 bg-white px-3 text-sm outline-none focus:border-brand" value={source} onChange={(event) => setSource(event.target.value)}><option value="all">All sources</option>{platforms.map((name) => <option key={name} value={name}>{sourceName(name)}</option>)}</select><select className="h-11 rounded-xl border border-slate-200 bg-white px-3 text-sm outline-none focus:border-brand" value={status} onChange={(event) => setStatus(event.target.value)}><option value="all">All statuses</option>{['discovered', 'matched', 'approved', 'applied', 'viewed', 'shortlisted', 'interview', 'offer', 'rejected', 'skipped', 'needs_attention'].map((value) => <option key={value} value={value}>{statusLabel(value)}</option>)}</select><button onClick={() => { setEntryOnly((value) => !value); if (entryOnly) setIncludeUnknown(false) }} className={`inline-flex h-11 items-center justify-center gap-2 rounded-xl px-4 text-sm font-bold transition ${entryOnly ? 'bg-brand text-white shadow-md shadow-violet-200' : 'border border-slate-200 bg-white text-slate-600 hover:bg-slate-50'}`}><GraduationCap size={17} />0–1 year</button></div>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-3"><div className="flex items-center gap-2 text-xs text-muted"><Filter size={14} />Fresher and entry-level roles are shown by default.</div><label className={`flex items-center gap-2 text-xs ${entryOnly ? 'text-slate-600' : 'pointer-events-none text-slate-300'}`}><input type="checkbox" checked={includeUnknown} onChange={(event) => setIncludeUnknown(event.target.checked)} disabled={!entryOnly} className="accent-brand" />Include jobs without stated experience</label></div>
    </section>
    {loading ? <Loading /> : filtered.length ? <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">{filtered.map((job) => <OpeningCard key={job.id} job={job} />)}</div> : <EmptyState icon={Search} title="No matching openings" text={entryOnly ? 'Try including jobs without listed experience, or change the role and source filters.' : 'Try another search or fetch fresh openings from your connected sources.'} action={<button onClick={() => { setSearch(''); setSource('all'); setStatus('all'); setEntryOnly(false) }} className="text-sm font-bold text-brand">Clear filters</button>} />}
  </>
}

function sourceName(platform = '') {
  const known = { linkedin: 'LinkedIn', naukri: 'Naukri', amazon: 'Amazon Jobs', oracle: 'Oracle', smartrecruiters: 'SmartRecruiters', workday: 'Workday', successfactors: 'SuccessFactors', greenhouse: 'Greenhouse', lever: 'Lever', ashby: 'Ashby', wellfound: 'Wellfound' }
  return known[platform] || platform.replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function OpeningCard({ job, compact = false }) {
  const exp = experienceInfo(job)
  const education = educationInfo(job)
  const deadline = deadlineInfo(job)
  return <Link to={`/jobs/${job.id}`} className={`group block rounded-2xl border border-slate-200/80 bg-white p-4 shadow-[0_2px_10px_rgba(30,41,59,.025)] transition hover:-translate-y-0.5 hover:border-violet-200 hover:shadow-[0_12px_30px_rgba(65,63,150,.09)] ${compact ? 'p-4' : 'p-5'}`}>
    {job.source_kind === 'hiring_post' && <p className="mb-3 rounded-lg bg-amber-50 px-3 py-2 text-xs font-bold text-amber-800">Recruiter hiring post · review original post</p>}
    <div className="mb-4 flex items-start gap-3"><span className="grid size-11 shrink-0 place-items-center rounded-xl bg-lilac text-base font-extrabold text-brand">{(job.company || '?').trim().slice(0, 1).toUpperCase()}</span><div className="min-w-0 flex-1"><p className="truncate text-xs font-semibold text-slate-500">{job.company || 'Company not listed'}</p><h3 className="mt-1 line-clamp-2 text-[15px] font-extrabold leading-5 tracking-tight group-hover:text-brand">{job.title}</h3></div>{job.score != null && <span className="rounded-lg bg-emerald-50 px-2 py-1 text-xs font-extrabold text-emerald-700">{Math.round(job.score)}%</span>}</div>
    <div className="grid grid-cols-2 gap-x-3 gap-y-2 text-xs text-slate-500"><span className="inline-flex min-w-0 items-center gap-1"><MapPin size={13} className="shrink-0" /><span className="truncate">{job.location || 'Not listed'}</span></span><span className="inline-flex min-w-0 items-center gap-1"><GraduationCap size={14} className="shrink-0" /><span className="truncate">Education: {education}</span></span><span className="inline-flex min-w-0 items-center gap-1"><BriefcaseBusiness size={13} className="shrink-0" /><span className="truncate">Experience: {exp.label}</span></span><span className="inline-flex min-w-0 items-center gap-1"><Clock3 size={13} className="shrink-0" /><span className="truncate">{job.posted_at ? `Posted: ${relativeDate(job.posted_at)}` : `Found: ${relativeDate(job.discovered_at)}`}</span></span><span className="col-span-2 inline-flex min-w-0 items-center gap-1"><CalendarDays size={13} className="shrink-0" /><span className="truncate">Application deadline: {deadline}</span></span></div>
    {!compact && <p className="mt-3 line-clamp-2 text-xs leading-5 text-slate-500">{plainDescription(job.description) || 'Open the listing to see the full role description and application details.'}</p>}
    <div className="mt-4 flex items-center justify-between border-t border-slate-100 pt-3"><div className="flex items-center gap-2"><SourceBadge platform={job.platform} /><StatusPill status={job.status} /></div><span className="inline-flex items-center gap-1 text-[11px] font-medium text-brand">Open job & apply <ChevronRight size={14} className="transition group-hover:translate-x-0.5" /></span></div>
  </Link>
}

function plainDescription(value = '') {
  return value.replace(/<[^>]+>/g, ' ').replace(/&nbsp;/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim()
}

function SourceBadge({ platform }) {
  const colors = { linkedin: 'bg-sky-50 text-sky-700', naukri: 'bg-indigo-50 text-indigo-700', amazon: 'bg-amber-50 text-amber-800', lever: 'bg-emerald-50 text-emerald-700', smartrecruiters: 'bg-blue-50 text-blue-700', workday: 'bg-purple-50 text-purple-700', oracle: 'bg-red-50 text-red-700' }
  return <span className={`rounded-md px-2 py-1 text-[10px] font-bold ${colors[platform] || 'bg-slate-100 text-slate-600'}`}>{sourceName(platform)}</span>
}

function StatusPill({ status }) {
  const color = { discovered: 'bg-blue-50 text-blue-700', matched: 'bg-violet-50 text-violet-700', approved: 'bg-emerald-50 text-emerald-700', applied: 'bg-sky-50 text-sky-700', viewed: 'bg-cyan-50 text-cyan-700', shortlisted: 'bg-amber-50 text-amber-800', interview: 'bg-orange-50 text-orange-700', offer: 'bg-emerald-100 text-emerald-800', rejected: 'bg-slate-100 text-slate-500', skipped: 'bg-slate-100 text-slate-500', needs_attention: 'bg-rose-50 text-rose-700', failed: 'bg-rose-50 text-rose-700' }
  return <span className={`rounded-md px-2 py-1 text-[10px] font-semibold ${color[status] || 'bg-slate-100 text-slate-600'}`}>{statusLabel(status)}</span>
}

function CompaniesPage({ jobs }) {
  const [query, setQuery] = useState('')
  const companies = useMemo(() => companyGroups(jobs).filter((company) => company.name.toLowerCase().includes(query.toLowerCase())), [jobs, query])
  return <>
    <PageHeading eyebrow="Employers" title="Companies" description="Choose a company to see every opening for it in your search results." action={<span className="rounded-full bg-white px-3 py-2 text-xs font-bold text-slate-600 shadow-sm">{companies.length} companies</span>} />
    <label className="mb-5 flex h-11 max-w-lg items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 focus-within:border-violet-300"><Search size={17} className="text-slate-400" /><input className="w-full bg-transparent text-sm outline-none" placeholder="Find a company" value={query} onChange={(event) => setQuery(event.target.value)} /></label>
    {companies.length ? <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">{companies.map((company) => <Link to={`/companies/${company.key}`} key={company.key} className="group rounded-2xl border border-slate-200/80 bg-white p-5 transition hover:-translate-y-0.5 hover:border-violet-200 hover:shadow-lg hover:shadow-violet-100"><div className="flex items-start justify-between"><span className="grid size-12 place-items-center rounded-2xl bg-lilac text-lg font-extrabold text-brand">{company.name.slice(0, 1).toUpperCase()}</span><span className="rounded-lg bg-slate-50 px-2.5 py-1.5 text-xs font-bold text-slate-600">{company.count} {company.count === 1 ? 'opening' : 'openings'}</span></div><h2 className="mt-4 font-extrabold group-hover:text-brand">{company.name}</h2><div className="mt-3 flex flex-wrap gap-1.5">{[...company.platforms].slice(0, 3).map((platform) => <SourceBadge key={platform} platform={platform} />)}</div><div className="mt-5 flex items-center justify-between border-t border-slate-100 pt-3 text-xs font-bold text-brand">See company openings <ArrowRight size={15} /></div></Link>)}</div> : <EmptyState icon={Building2} title="No companies to show" text="Fetch openings to build your company list." />}
  </>
}

function CompanyPage({ jobs }) {
  const { companyKey } = useParams()
  const company = useMemo(() => companyGroups(jobs).find((item) => item.key === companyKey), [jobs, companyKey])
  if (!company) return <EmptyState icon={Building2} title="Company not found" text="This company has no openings in your current job list." action={<Link to="/companies" className="text-sm font-bold text-brand">Back to companies</Link>} />
  return <>
    <Link to="/companies" className="mb-6 inline-flex items-center gap-2 text-sm font-semibold text-slate-500 hover:text-brand"><ArrowLeft size={16} />All companies</Link>
    <div className="mb-6 flex items-center gap-4 rounded-2xl border border-slate-200/80 bg-white p-5 sm:p-6"><span className="grid size-14 shrink-0 place-items-center rounded-2xl bg-lilac text-xl font-extrabold text-brand">{company.name.slice(0, 1).toUpperCase()}</span><div><p className="text-[11px] font-bold uppercase tracking-[.12em] text-brand">Company openings</p><h1 className="mt-1 text-2xl font-extrabold">{company.name}</h1><p className="mt-1 text-sm text-muted">{company.jobs.length} openings found across {[...company.platforms].map(sourceName).join(', ')}</p></div></div>
    <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">{company.jobs.map((job) => <OpeningCard key={job.id} job={job} />)}</div>
  </>
}

function OpeningPage({ jobs, reload }) {
  const { jobId } = useParams()
  const [job, setJob] = useState(jobs.find((item) => String(item.id) === jobId) || null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const navigate = useNavigate()
  useEffect(() => {
    const cached = jobs.find((item) => String(item.id) === jobId)
    if (cached) setJob(cached)
    else api(`/jobs/${jobId}`).then(setJob).catch((err) => setError(err.message))
  }, [jobs, jobId])
  const markApplied = async () => {
    setSaving(true); setError('')
    try { await api(`/jobs/${jobId}/status`, { method: 'POST', body: JSON.stringify({ status: 'applied', note: 'Marked applied manually from the dashboard' }) }); await reload(); navigate('/pipeline') }
    catch (err) { setError(err.message) } finally { setSaving(false) }
  }
  if (!job && !error) return <Loading />
  if (!job) return <EmptyState icon={BriefcaseBusiness} title="Opening not found" text={error} action={<Link to="/openings" className="text-sm font-bold text-brand">Back to openings</Link>} />
  const exp = experienceInfo(job)
  const education = educationInfo(job)
  const deadline = deadlineInfo(job)
  const contact = contactInfo(job)
  return <>
    <button onClick={() => navigate(-1)} className="mb-5 inline-flex items-center gap-2 text-sm font-semibold text-slate-500 hover:text-brand"><ArrowLeft size={16} />Back to results</button>
    <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_320px]">
      <article className="min-w-0 rounded-2xl border border-slate-200/80 bg-white p-5 sm:p-8"><div className="flex flex-wrap items-center gap-2"><SourceBadge platform={job.platform} /><StatusPill status={job.status} /></div><h1 className="mt-4 text-2xl font-extrabold leading-tight tracking-tight sm:text-3xl">{job.title}</h1><Link to={`/companies/${slug(job.company || 'company-not-listed')}`} className="mt-2 inline-block text-base font-bold text-brand hover:underline">{job.company || 'Company not listed'}</Link><div className="mt-5 grid gap-3 text-sm text-slate-600 sm:grid-cols-2"><span className="inline-flex items-center gap-1.5"><MapPin size={16} />Location: {job.location || 'Not listed'}</span><span className="inline-flex items-center gap-1.5"><GraduationCap size={17} />Education: {education}</span><span className="inline-flex items-center gap-1.5"><BriefcaseBusiness size={16} />Experience: {exp.label}</span><span className="inline-flex items-center gap-1.5"><Clock3 size={16} />{job.posted_at ? `Posted: ${relativeDate(job.posted_at)}` : `Found: ${relativeDate(job.discovered_at)}`}</span><span className="inline-flex items-center gap-1.5 sm:col-span-2"><CalendarDays size={16} />Application deadline: {deadline}</span></div><div className="my-7 border-t border-slate-100" /><h2 className="mb-3 text-lg font-extrabold">About this opening</h2><div className="whitespace-pre-line text-sm leading-7 text-slate-600">{plainDescription(job.description) || 'The source did not provide a full description. Open the original listing for role details.'}</div>{(contact.email || contact.phone) && <section className="mt-6 rounded-xl border border-sky-100 bg-sky-50/60 p-4"><h2 className="text-sm font-extrabold text-sky-950">Contact in this listing</h2><div className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-sm text-sky-800">{contact.email && <a href={`mailto:${contact.email}`} className="font-semibold hover:underline">{contact.email}</a>}{contact.phone && <a href={`tel:${contact.phone.replace(/[^+\d]/g, '')}`} className="font-semibold hover:underline">{contact.phone}</a>}</div></section>}{error && <p className="mt-4 text-sm text-rose-700">{error}</p>}</article>
      <aside className="h-fit rounded-2xl border border-slate-200/80 bg-white p-5"><div className="flex items-center gap-3"><span className="grid size-11 place-items-center rounded-xl bg-lilac text-lg font-extrabold text-brand">{(job.company || '?').slice(0, 1).toUpperCase()}</span><div className="min-w-0"><p className="truncate font-extrabold">{job.company || 'Company not listed'}</p><p className="text-xs text-muted">{sourceName(job.platform)}</p></div></div><div className="mt-5 space-y-3 rounded-xl bg-slate-50 p-4"><div className="flex items-center justify-between text-xs"><span className="text-slate-500">Match score</span><span className="font-extrabold text-ink">{job.score == null ? '—' : `${Math.round(job.score)}%`}</span></div><div className="h-1.5 overflow-hidden rounded-full bg-slate-200"><div className="h-full rounded-full bg-brand" style={{ width: `${Math.min(100, job.score || 0)}%` }} /></div><div className="flex items-center justify-between text-xs"><span className="text-slate-500">Experience</span><span className={exp.entry ? 'font-bold text-emerald-700' : 'font-semibold text-slate-600'}>{exp.label}</span></div></div><a href={job.apply_url || job.url} target="_blank" rel="noreferrer" className="mt-5 flex h-11 w-full items-center justify-center gap-2 rounded-xl bg-brand text-sm font-bold text-white shadow-md shadow-violet-200 transition hover:bg-brand-dark">{job.source_kind === 'hiring_post' ? 'Read original hiring post' : `Apply on ${sourceName(job.platform)}`} <ExternalLink size={15} /></a><Link to="/settings" className="mt-2 flex h-10 w-full items-center justify-center gap-2 rounded-xl border border-violet-200 bg-violet-50 text-sm font-bold text-brand transition hover:bg-violet-100"><FileText size={16} />Review resume profile</Link><button disabled={saving || job.status === 'applied'} onClick={markApplied} className="mt-2 flex h-10 w-full items-center justify-center gap-2 rounded-xl border border-slate-200 text-sm font-bold text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"><Check size={16} />{job.status === 'applied' ? 'Marked as applied' : 'I applied manually'}</button><p className="mt-3 text-center text-[11px] leading-5 text-slate-400">Your resume is uploaded only when you choose it on the employer’s application page.</p></aside>
    </div>
  </>
}

function PipelinePage({ jobs }) {
  const stages = [
    ['applied', 'Applied', 'bg-sky-500'], ['viewed', 'Viewed', 'bg-cyan-500'], ['shortlisted', 'Shortlisted', 'bg-amber-500'], ['interview', 'Interview', 'bg-orange-500'], ['offer', 'Offer', 'bg-emerald-500'],
  ]
  const tracked = jobs.filter((job) => stages.some(([status]) => job.status === status))
  return <>
    <PageHeading eyebrow="Your progress" title="Application tracker" description="See outcomes and follow-ups for applications submitted by the agent or by you." action={<span className="rounded-full bg-white px-3 py-2 text-xs font-bold text-slate-600 shadow-sm">{tracked.length} tracked</span>} />
    <div className="grid gap-4 lg:grid-cols-2 2xl:grid-cols-3">{stages.map(([status, label, color]) => {
      const rows = jobs.filter((job) => job.status === status)
      return <section key={status} className="rounded-2xl border border-slate-200/80 bg-white p-4"><div className="mb-3 flex items-center justify-between"><div className="flex items-center gap-2"><span className={`size-2.5 rounded-full ${color}`} /><h2 className="text-sm font-extrabold">{label}</h2></div><span className="rounded-lg bg-slate-50 px-2 py-1 text-xs font-bold text-slate-500">{rows.length}</span></div><div className="space-y-2">{rows.slice(0, 5).map((job) => <Link to={`/jobs/${job.id}`} key={job.id} className="block rounded-xl border border-slate-100 p-3 hover:border-violet-200 hover:bg-violet-50/40"><p className="line-clamp-1 text-sm font-bold">{job.title}</p><p className="mt-1 truncate text-xs text-muted">{job.company} · {job.location || 'Location not listed'}</p></Link>)}{!rows.length && <p className="rounded-xl bg-slate-50 px-3 py-5 text-center text-xs text-slate-400">No {label.toLowerCase()} openings yet.</p>}</div></section>
    })}</div>
  </>
}

function BoardSearchPage({ platform, profile, connections, jobs, runAgent, agentBusy, startLogin }) {
  const [kind, setKind] = useState('all')
  const autoFetchStarted = useRef(false)
  const role = profile?.preferences?.roles?.[0] || 'Software Engineer'
  const location = profile?.preferences?.locations?.[0] || profile?.personal?.city || 'India'
  const label = sourceName(platform)
  const connected = connections.find((item) => item.platform === platform)?.connected
  const sourceJobs = jobs.filter((job) => job.platform === platform && (kind === 'all' || (job.source_kind || 'job_listing') === kind))
  const autoFetchKey = `job-agent-auto-fetch:${platform}:${slug(role)}:${slug(location)}`

  useEffect(() => {
    if (!connected || DEMO || agentBusy || autoFetchStarted.current) return
    autoFetchStarted.current = true
    const lastFetch = Number(localStorage.getItem(autoFetchKey) || 0)
    if (lastFetch && Date.now() - lastFetch < SOURCE_AUTO_FETCH_COOLDOWN_MS) return
    localStorage.setItem(autoFetchKey, String(Date.now()))
    void runAgent('discover', { platform })
  }, [agentBusy, autoFetchKey, connected, platform, runAgent])

  const refreshOpenings = () => {
    autoFetchStarted.current = true
    localStorage.setItem(autoFetchKey, String(Date.now()))
    void runAgent('discover', { platform })
  }

  return <>
    <PageHeading eyebrow="Connected job-board search" title={`${label} search`} description={`Connect ${label}, fetch openings for ${role}, and review matching job cards here.`} />
    {platform === 'linkedin' && <label className="mb-5 flex items-center gap-3 text-sm font-semibold">Show<select value={kind} onChange={(event) => setKind(event.target.value)} className="rounded-xl border border-slate-200 bg-white px-3 py-2"><option value="all">Jobs and hiring posts</option><option value="job_listing">Job listings</option><option value="hiring_post">Recruiter hiring posts</option></select></label>}
    <section className="mb-5 flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-200/80 bg-white p-5"><div><p className="font-extrabold">{connected ? `${label} is connected` : `${label} is not connected`}</p><p className="mt-1 text-xs text-slate-500">{connected ? (agentBusy ? `Searching ${label} for your roles…` : `${sourceJobs.length} openings saved here. This page checks for new jobs automatically.`) : `Connect your ${label} account before fetching openings.`}</p></div>{connected ? <button disabled={agentBusy || DEMO} onClick={refreshOpenings} className="inline-flex h-10 items-center gap-2 rounded-xl bg-brand px-4 text-sm font-bold text-white disabled:opacity-50">{agentBusy ? <LoaderCircle size={16} className="animate-spin" /> : <RefreshCw size={16} />}{agentBusy ? 'Searching…' : 'Refresh openings'}</button> : <button disabled={!profile?.configured || DEMO} onClick={() => startLogin(platform)} className="inline-flex h-10 items-center gap-2 rounded-xl bg-ink px-4 text-sm font-bold text-white disabled:opacity-50"><LogIn size={16} />Connect {label}</button>}</section>
    <section className="max-w-2xl rounded-2xl border border-slate-200/80 bg-white p-6 sm:p-8"><span className={`grid size-12 place-items-center rounded-2xl ${platform === 'linkedin' ? 'bg-sky-50 text-sky-700' : 'bg-indigo-50 text-indigo-700'}`}><Search size={22} /></span><h2 className="mt-5 text-xl font-extrabold">Open {label}</h2><p className="mt-2 text-sm leading-6 text-slate-600">Your current search: <strong>{role}</strong> · <strong>{location}</strong>.</p><a href={sourceSearchUrl(platform, role, location)} target="_blank" rel="noreferrer" className="mt-6 inline-flex h-11 items-center gap-2 rounded-xl bg-brand px-4 text-sm font-bold text-white shadow-md shadow-violet-200 hover:bg-brand-dark">Open {label} search <ExternalLink size={16} /></a><p className="mt-4 text-xs leading-5 text-slate-400">Eligible openings can be submitted from your saved profile. The agent pauses when it needs a login, CAPTCHA, or an answer it cannot safely infer.</p></section>
    {sourceJobs.length ? <section className="mt-7"><div className="mb-4 flex items-center justify-between"><h2 className="text-lg font-extrabold">{label} job cards</h2><span className="rounded-full bg-violet-50 px-3 py-1.5 text-xs font-bold text-brand">{sourceJobs.length} found</span></div><div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">{sourceJobs.map((job) => <OpeningCard key={job.id} job={job} />)}</div></section> : <EmptyState icon={BriefcaseBusiness} title={`No ${label} openings yet`} text={connected ? 'This page will fetch openings automatically when you visit. You can also use Refresh openings.' : `Connect ${label} first, then openings will be fetched automatically.`} />}
  </>
}

function SourcesPage({ profile, connections, loginTasks, startLogin, finishLogin }) {
  const taskFor = (platform) => loginTasks[platform]
  const connectionFor = (platform) => connections.find((item) => item.platform === platform) || { connected: false }
  const role = profile?.preferences?.roles?.[0] || 'Software Engineer'
  const location = profile?.preferences?.locations?.[0] || profile?.personal?.city || 'India'
  return <>
    <PageHeading eyebrow="Search setup" title="Job sources" description="Connect LinkedIn and Naukri for in-app discovery, and open other job boards for direct searches." />
    {!profile?.configured && <div className="mb-5 rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">Upload your resume in Profile & preferences before connecting accounts.</div>}
    <div className="mb-7 grid gap-4 lg:grid-cols-2">
      {['linkedin', 'naukri', 'wellfound', 'workday'].map((platform) => {
        const item = connectionFor(platform); const task = taskFor(platform); const label = sourceName(platform)
        const waiting = task?.status === 'running'
        return <section key={platform} className="rounded-2xl border border-slate-200/80 bg-white p-5 sm:p-6"><div className="flex items-start gap-4"><span className={`grid size-12 shrink-0 place-items-center rounded-2xl ${platform === 'linkedin' ? 'bg-sky-50 text-sky-700' : 'bg-indigo-50 text-indigo-700'}`}><Link2 size={21} /></span><div className="min-w-0 flex-1"><div className="flex flex-wrap items-center gap-2"><h2 className="text-lg font-extrabold">{label}</h2>{item.connected ? <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-1 text-[11px] font-bold text-emerald-700"><CheckCircle2 size={13} />Connected</span> : <span className="rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-semibold text-slate-500">Not connected</span>}</div><p className="mt-1 text-sm leading-6 text-slate-500">Sign in to each opened site tab in the browser. The app saves those browser sessions on this computer.</p></div></div>
          {waiting ? <div className="mt-5 rounded-xl border border-violet-100 bg-violet-50 p-4"><p className="flex items-center gap-2 text-sm font-bold text-violet-900"><LoaderCircle size={16} className="animate-spin" />Sign in to {label} in the opened browser tab or tabs.</p>{task.finished ? <p className="mt-1 text-xs text-violet-700">Checking the session now. Keep the browser window open.</p> : <><p className="mt-1 text-xs leading-5 text-violet-700">Finish the login, then return here and verify it.</p><button onClick={() => finishLogin(platform)} className="mt-3 inline-flex h-9 items-center gap-2 rounded-lg bg-brand px-3 text-xs font-bold text-white"><Check size={14} />I signed in — verify connection</button></>}</div> : <div className="mt-5 flex items-center justify-between gap-4 border-t border-slate-100 pt-4"><span className="text-xs text-slate-400">{item.connected ? `Last verified ${relativeDate(item.verified_at)}` : item.error || 'Your password is entered only on the job site.'}</span><button disabled={!profile?.configured || DEMO} onClick={() => startLogin(platform)} className="inline-flex h-10 shrink-0 items-center gap-2 rounded-xl bg-ink px-4 text-sm font-bold text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-50"><LogIn size={15} />{item.connected ? 'Reconnect' : 'Connect'}</button></div>}
          {task && !waiting && task.status === 'failed' && <p className="mt-3 text-xs text-rose-700">Sign-in was not confirmed. Try again after checking the browser window.</p>}
          <a href={sourceSearchUrl(platform, role, location)} target="_blank" rel="noreferrer" className="mt-3 inline-flex h-9 items-center gap-2 rounded-lg border border-violet-200 bg-violet-50 px-3 text-xs font-bold text-brand hover:bg-violet-100">Search {label} for {role} <ExternalLink size={14} /></a>
        </section>
      })}
    </div>
    <section className="mb-7 rounded-2xl border border-slate-200/80 bg-white p-5 sm:p-6"><div className="mb-4 flex items-center justify-between gap-3"><div><h2 className="font-extrabold">Company career feeds</h2><p className="mt-1 text-xs text-muted">These sources are read from public job boards configured in your profile.</p></div><span className="rounded-full bg-emerald-50 px-3 py-1.5 text-[11px] font-bold text-emerald-700">No sign-in needed</span></div><div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{SOURCE_OPTIONS.filter(([id]) => !['linkedin', 'naukri', 'wellfound', 'workday'].includes(id)).map(([id, name, description]) => <div key={id} className="flex items-start gap-3 rounded-xl border border-slate-100 p-4"><span className="grid size-9 shrink-0 place-items-center rounded-xl bg-slate-50 text-slate-500"><BriefcaseBusiness size={16} /></span><div><p className="text-sm font-bold">{name}</p><p className="mt-1 text-xs leading-5 text-slate-500">{description}</p></div></div>)}</div></section>
    <section className="rounded-2xl border border-slate-200/80 bg-white p-5 sm:p-6"><div className="mb-4"><h2 className="font-extrabold">Search other job apps</h2><p className="mt-1 text-xs text-muted">Your role and location are added where the site supports a search link.</p></div><div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{PORTALS.map((portal) => <a key={portal.name} href={portal.href(role, location)} target="_blank" rel="noreferrer" className="group rounded-xl border border-slate-100 p-4 transition hover:-translate-y-0.5 hover:border-violet-200 hover:shadow-md"><div className="flex items-center justify-between"><span className={`grid size-10 place-items-center rounded-xl text-lg font-extrabold ${portal.color}`}>{portal.mark}</span><ExternalLink size={15} className="text-slate-300 group-hover:text-brand" /></div><p className="mt-3 text-sm font-extrabold">{portal.name}</p><p className="mt-1 text-xs text-slate-500">{portal.caption}</p></a>)}</div><p className="mt-4 text-xs leading-5 text-slate-400">These four boards open in a new tab; their listings are not imported into the dashboard. Submit applications yourself on each site.</p></section>
  </>
}

function SettingsPage({ profile, setProfile, reload, runAgent }) {
  if (!profile?.configured) return <SetupProfile reload={reload} />
  return <PreferencesForm profile={profile} setProfile={setProfile} reload={reload} runAgent={runAgent} />
}

function PreferencesForm({ profile, setProfile, reload, runAgent }) {
  const prefs = profile.preferences || {}
  const [roles, setRoles] = useState((prefs.roles || []).join('\n'))
  const [locations, setLocations] = useState((prefs.locations || []).join(', '))
  const [maxYears, setMaxYears] = useState(prefs.max_required_experience_years ?? 1)
  const [enabled, setEnabled] = useState(profile.enabled_platforms || ['linkedin', 'naukri', 'amazon', 'oracle', 'smartrecruiters', 'workday'])
  const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState('')
  useEffect(() => { setRoles((profile.preferences?.roles || []).join('\n')); setLocations((profile.preferences?.locations || []).join(', ')); setMaxYears(profile.preferences?.max_required_experience_years ?? 1); setEnabled(profile.enabled_platforms || []) }, [profile])
  const toggleSource = (name) => setEnabled((current) => current.includes(name) ? current.filter((value) => value !== name) : [...current, name])
  const save = async (event) => {
    event.preventDefault(); setSaving(true); setMessage('')
    try {
      const next = await api('/preferences', { method: 'PUT', body: JSON.stringify({
        roles: roles.split(/\n|,/).map((value) => value.trim()).filter(Boolean),
        locations: locations.split(',').map((value) => value.trim()).filter(Boolean),
        max_required_experience_years: Number(maxYears), enabled_platforms: enabled,
      }) })
      await reload()
      const result = await runAgent('match', { rescore: true })
      setMessage(result ? 'Preferences saved. Existing openings are being re-scored.' : 'Preferences saved. Re-score openings when the backend is ready.')
      setProfile((current) => current ? { ...current, preferences: { ...current.preferences, ...next }, enabled_platforms: next.enabled_platforms } : current)
    } catch (err) { setMessage(err.message) } finally { setSaving(false) }
  }
  return <>
    <PageHeading eyebrow="Personalize search" title="Profile & preferences" description="Choose roles, locations, experience, and every supported job source. Applications are sent only when you choose Find & apply." />
    <form onSubmit={save} className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_340px]">
      <div className="space-y-5">
        <section className="rounded-2xl border border-slate-200/80 bg-white p-5 sm:p-6"><div className="mb-5 flex items-center gap-3"><span className="grid size-10 place-items-center rounded-xl bg-violet-50 text-brand"><Target size={18} /></span><div><h2 className="font-extrabold">Roles and locations</h2><p className="text-xs text-muted">Add one role per line; separate locations with commas.</p></div></div><label className="mb-4 block"><span className="mb-2 block text-xs font-bold text-slate-600">Job titles</span><textarea required rows={5} value={roles} onChange={(event) => setRoles(event.target.value)} className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-3 text-sm leading-6 outline-none transition focus:border-violet-300 focus:bg-white focus:ring-4 focus:ring-violet-50" placeholder={'Software Engineer\nBackend Developer\nPython Developer'} /></label><label className="block"><span className="mb-2 block text-xs font-bold text-slate-600">Preferred locations</span><input value={locations} onChange={(event) => setLocations(event.target.value)} className="h-11 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 text-sm outline-none focus:border-violet-300 focus:bg-white" placeholder="Bengaluru, Remote" /></label></section>
        <section className="rounded-2xl border border-slate-200/80 bg-white p-5 sm:p-6"><div className="mb-5 flex items-center gap-3"><span className="grid size-10 place-items-center rounded-xl bg-emerald-50 text-emerald-700"><GraduationCap size={19} /></span><div><h2 className="font-extrabold">Experience level</h2><p className="text-xs text-muted">Filter roles by the experience the employer asks for.</p></div></div><div className="flex flex-col gap-4 rounded-xl bg-emerald-50/70 p-4 sm:flex-row sm:items-center sm:justify-between"><div><p className="text-sm font-extrabold text-emerald-950">Fresher / early career</p><p className="mt-1 text-xs leading-5 text-emerald-800">Allow jobs requesting 0–1 year. Jobs that clearly ask for more are excluded from matching.</p></div><label className="flex items-center gap-2 text-sm font-bold text-emerald-950">Max years <input type="number" min="0" max="50" value={maxYears} onChange={(event) => setMaxYears(event.target.value)} className="h-10 w-20 rounded-lg border border-emerald-200 bg-white px-3 text-center outline-none focus:border-emerald-500" /></label></div></section>
        <section className="rounded-2xl border border-slate-200/80 bg-white p-5 sm:p-6"><div className="mb-4 flex items-center gap-3"><span className="grid size-10 place-items-center rounded-xl bg-sky-50 text-sky-700"><Link2 size={18} /></span><div><h2 className="font-extrabold">Sources to search</h2><p className="text-xs text-muted">Select feeds used by “Find new openings”.</p></div></div><div className="grid gap-2 sm:grid-cols-2">{SOURCE_OPTIONS.map(([id, name, description]) => <label key={id} className={`flex cursor-pointer items-start gap-3 rounded-xl border p-3 transition ${enabled.includes(id) ? 'border-violet-200 bg-violet-50/50' : 'border-slate-100 hover:bg-slate-50'}`}><input type="checkbox" checked={enabled.includes(id)} onChange={() => toggleSource(id)} className="mt-0.5 size-4 accent-brand" /><span><span className="block text-sm font-bold">{name}</span><span className="mt-0.5 block text-[11px] leading-4 text-slate-500">{description}</span></span></label>)}</div></section>
      </div>
      <aside className="h-fit rounded-2xl border border-slate-200/80 bg-white p-5"><div className="flex items-center gap-3"><span className="grid size-11 place-items-center rounded-full bg-lilac text-brand"><UserRound size={19} /></span><div><p className="font-extrabold">{profile.personal?.first_name} {profile.personal?.last_name}</p><p className="text-xs text-muted">Resume profile saved</p></div></div><div className="mt-5 space-y-3 border-y border-slate-100 py-4 text-xs"><div className="flex justify-between gap-4"><span className="text-slate-500">Search locations</span><span className="text-right font-semibold">{profile.preferences?.locations?.join(', ') || 'Any'}</span></div><div className="flex justify-between gap-4"><span className="text-slate-500">Max requested experience</span><span className="font-semibold">{maxYears} year{Number(maxYears) === 1 ? '' : 's'}</span></div><div className="flex justify-between gap-4"><span className="text-slate-500">Applications</span><span className="font-semibold text-emerald-700">On request</span></div></div><button type="submit" disabled={saving || !enabled.length || DEMO} className="mt-5 flex h-11 w-full items-center justify-center gap-2 rounded-xl bg-brand text-sm font-bold text-white shadow-md shadow-violet-200 hover:bg-brand-dark disabled:opacity-50">{saving ? <LoaderCircle size={16} className="animate-spin" /> : <Check size={16} />}{saving ? 'Saving…' : 'Save search preferences'}</button>{message && <p className="mt-3 text-xs leading-5 text-slate-600">{message}</p>}<p className="mt-4 text-[11px] leading-5 text-slate-400">Saving re-scores the openings already in your list. It doesn’t send applications.</p></aside>
    </form>
  </>
}

function SetupProfile({ reload }) {
  const [file, setFile] = useState(null)
  const [form, setForm] = useState({ first_name: '', last_name: '', email: '', phone: '', city: 'Bengaluru', country: 'India', roles: 'Software Engineer\nBackend Developer\nPython Developer', locations: 'Bengaluru, Remote', experience_years: 0, skills: '' })
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const set = (key, value) => setForm((current) => ({ ...current, [key]: value }))
  const preview = async (selected) => {
    setFile(selected); if (!selected) return
    setBusy(true); setMessage('Reading resume on this computer…')
    try {
      const body = new FormData(); body.append('file', selected)
      const result = await api('/profile/preview', { method: 'POST', body })
      const suggestion = result.suggestions || {}
      setForm((current) => ({ ...current, email: suggestion.email || current.email, phone: suggestion.phone || current.phone, roles: suggestion.roles?.length ? suggestion.roles.join('\n') : current.roles, skills: suggestion.skills?.join(', ') || current.skills, experience_years: suggestion.experience_years ?? 0 }))
      setMessage('Resume read. Review the suggestions below, then save your profile.')
    } catch (err) { setMessage(err.message) } finally { setBusy(false) }
  }
  const save = async (event) => {
    event.preventDefault()
    if (!file) { setMessage('Choose a PDF, DOCX, or TXT resume first.'); return }
    setBusy(true)
    try {
      const body = new FormData()
      Object.entries(form).forEach(([key, value]) => body.append(key, key === 'roles' ? String(value).split(/[\r\n,]+/).map((role) => role.trim()).filter(Boolean).join(', ') : String(value)))
      body.append('file', file)
      ;['linkedin', 'naukri', 'amazon', 'oracle', 'smartrecruiters', 'workday', 'successfactors', 'greenhouse', 'lever', 'ashby', 'wellfound'].forEach((platform) => body.append('platforms', platform))
      body.append('replace_existing', 'true')
      await api('/profile', { method: 'POST', body })
      await reload()
      setMessage('Profile saved. Your search is set to roles asking for up to one year of experience.')
    } catch (err) { setMessage(err.message) } finally { setBusy(false) }
  }
  return <>
    <PageHeading eyebrow="Get started" title="Build your job search profile" description="Upload your resume, choose the roles you want, and search for fresher / 0–1 year openings." />
    <form onSubmit={save} className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_340px]">
      <div className="space-y-5">
        <section className="rounded-2xl border border-slate-200/80 bg-white p-5 sm:p-6"><div className="mb-4"><h2 className="font-extrabold">Upload your resume</h2><p className="mt-1 text-xs leading-5 text-muted">PDF, DOCX, or TXT · up to 10 MB · parsed locally by the backend.</p></div><label className="flex cursor-pointer flex-col items-center justify-center rounded-2xl border-2 border-dashed border-violet-200 bg-violet-50/40 px-5 py-9 text-center transition hover:border-brand hover:bg-violet-50"><span className="grid size-12 place-items-center rounded-2xl bg-white text-brand shadow-sm"><Upload size={20} /></span><span className="mt-3 text-sm font-bold">{file ? file.name : 'Choose a resume file'}</span><span className="mt-1 text-xs text-muted">Select a file to extract role and skill suggestions</span><input type="file" accept=".pdf,.docx,.txt" className="sr-only" onChange={(event) => preview(event.target.files?.[0])} /></label></section>
        <section className="rounded-2xl border border-slate-200/80 bg-white p-5 sm:p-6"><h2 className="mb-4 font-extrabold">Contact and search details</h2><div className="grid gap-3 sm:grid-cols-2">{[['first_name', 'First name'], ['last_name', 'Last name'], ['email', 'Email'], ['phone', 'Phone'], ['city', 'City'], ['country', 'Country']].map(([key, label]) => <label key={key}><span className="mb-1.5 block text-xs font-bold text-slate-600">{label}</span><input required={['first_name', 'last_name', 'email', 'phone'].includes(key)} value={form[key]} onChange={(event) => set(key, event.target.value)} className="h-10 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 text-sm outline-none focus:border-violet-300 focus:bg-white" /></label>)}</div><div className="mt-4 grid gap-3 sm:grid-cols-2"><label><span className="mb-1.5 block text-xs font-bold text-slate-600">Roles, one per line</span><textarea required rows={4} value={form.roles} onChange={(event) => set('roles', event.target.value)} className="w-full rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm leading-6 outline-none focus:border-violet-300 focus:bg-white" /></label><div className="space-y-3"><label className="block"><span className="mb-1.5 block text-xs font-bold text-slate-600">Locations</span><input value={form.locations} onChange={(event) => set('locations', event.target.value)} className="h-10 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 text-sm outline-none focus:border-violet-300 focus:bg-white" /></label><label className="block"><span className="mb-1.5 block text-xs font-bold text-slate-600">Skills from resume</span><textarea rows={2} value={form.skills} onChange={(event) => set('skills', event.target.value)} className="w-full rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm outline-none focus:border-violet-300 focus:bg-white" /></label><label className="block"><span className="mb-1.5 block text-xs font-bold text-slate-600">Your experience in years</span><input type="number" min="0" max="50" value={form.experience_years} onChange={(event) => set('experience_years', event.target.value)} className="h-10 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 text-sm outline-none focus:border-violet-300 focus:bg-white" /></label></div></div></section>
      </div>
      <aside className="h-fit rounded-2xl border border-violet-100 bg-gradient-to-b from-white to-violet-50/70 p-5"><span className="grid size-11 place-items-center rounded-xl bg-white text-brand shadow-sm"><Target size={19} /></span><h2 className="mt-4 font-extrabold">Your search defaults</h2><ul className="mt-4 space-y-3 text-sm text-slate-600"><li className="flex gap-2"><CheckCircle2 size={16} className="shrink-0 text-emerald-600" />Roles and locations from your profile</li><li className="flex gap-2"><CheckCircle2 size={16} className="shrink-0 text-emerald-600" />Fresher / 0–1 year experience target</li><li className="flex gap-2"><CheckCircle2 size={16} className="shrink-0 text-emerald-600" />All built-in career-page adapters enabled</li><li className="flex gap-2"><CheckCircle2 size={16} className="shrink-0 text-emerald-600" />Applications submitted when you choose Find &amp; apply</li></ul><button disabled={busy || DEMO} className="mt-6 flex h-11 w-full items-center justify-center gap-2 rounded-xl bg-brand text-sm font-bold text-white shadow-md shadow-violet-200 hover:bg-brand-dark disabled:opacity-50">{busy ? <LoaderCircle size={16} className="animate-spin" /> : <Check size={16} />}Save profile</button>{message && <p className="mt-3 text-xs leading-5 text-slate-600">{message}</p>}<p className="mt-4 text-[11px] leading-5 text-slate-400">Your resume isn’t sent to the job-board sites by this profile parser.</p></aside>
    </form>
  </>
}

function ActivityPage() {
  const [lines, setLines] = useState([])
  const [error, setError] = useState('')
  useEffect(() => { api('/agent-log').then((result) => setLines(result.lines || [])).catch((err) => setError(err.message)) }, [])
  return <><PageHeading eyebrow="System status" title="Agent activity" description="Recent search, login, and matching output from the local backend." action={<button onClick={() => api('/agent-log').then((result) => setLines(result.lines || [])).catch((err) => setError(err.message))} className="inline-flex h-10 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-bold"><RefreshCw size={15} />Refresh</button>} />{error && <p className="mb-4 text-sm text-rose-700">{error}</p>}<pre className="max-h-[70vh] overflow-auto rounded-2xl bg-slate-950 p-5 text-xs leading-6 text-slate-200">{lines.length ? lines.join('\n') : 'No agent output yet.'}</pre></>
}

function EmptyState({ icon: Icon, title, text, action }) {
  return <div className="rounded-2xl border border-dashed border-slate-300 bg-white px-6 py-14 text-center"><span className="mx-auto grid size-12 place-items-center rounded-2xl bg-slate-100 text-slate-500"><Icon size={20} /></span><h2 className="mt-4 font-extrabold">{title}</h2><p className="mx-auto mt-1 max-w-md text-sm leading-6 text-muted">{text}</p>{action && <div className="mt-4">{action}</div>}</div>
}

function Loading() {
  return <div className="grid min-h-56 place-items-center rounded-2xl border border-slate-200/80 bg-white"><div className="flex items-center gap-2 text-sm font-semibold text-slate-500"><LoaderCircle size={18} className="animate-spin text-brand" />Loading your job search…</div></div>
}

function NotFound() {
  return <EmptyState icon={CircleHelp} title="Page not found" text="This page isn’t in your job search workspace." action={<Link to="/" className="text-sm font-bold text-brand">Back to overview</Link>} />
}

export default App
