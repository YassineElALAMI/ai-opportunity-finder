import { useEffect, useMemo, useState } from 'react'
import { ArrowDownToLine, ArrowUpRight, Bookmark, BriefcaseBusiness, Check, ChevronRight, Compass, Database,
  EyeOff, Globe2, GraduationCap, LayoutDashboard, MapPin, Menu, Radio, Search, SlidersHorizontal, X, Zap } from 'lucide-react'
import { ageIsNew, dateLabel, download, safeLink, useStored, type Opportunity, type Source } from './data'

const pages = [
  {id: 'dashboard', label: 'Dashboard', icon: LayoutDashboard},
  {id: 'all', label: 'All Opportunities', icon: Compass},
  {id: 'morocco', label: 'Jobs in Morocco', icon: MapPin},
  {id: 'france', label: 'Jobs in France', icon: MapPin},
  {id: 'germany', label: 'Jobs in Germany', icon: MapPin},
  {id: 'canada', label: 'Jobs in Canada', icon: MapPin},
  {id: 'international', label: 'International Jobs', icon: Globe2},
  {id: 'remote', label: 'Remote Jobs', icon: Radio},
  {id: 'freelance', label: 'Freelance', icon: BriefcaseBusiness},
  {id: 'research', label: 'PhD and Research', icon: GraduationCap},
  {id: 'saved', label: 'Saved Opportunities', icon: Bookmark},
  {id: 'sources', label: 'Sources', icon: Database},
] as const
type Page = typeof pages[number]['id']
type Mark = 'saved' | 'viewed' | 'applied' | 'hidden'
type Marks = Partial<Record<Mark, boolean>>
const oneMonthAgo = () => {
  const d = new Date()
  d.setMonth(d.getMonth() - 1)
  return d.toISOString().split('T')[0]
}

const defaults = {
  query: '', country: '', source: '', category: '', keyword: '', type: '', published: oneMonthAgo(), deadline: '',
  remote: false, worldwide: false, phd: false, funded: false, visa: false, junior: false, fresh: false,
  hidden: false, sort: 'priority', senior: false, pfe: false,
}
type Filters = typeof defaults
const boolFilters = [
  ['remote', 'Remote only'], ['worldwide', 'Worldwide remote'], ['phd', 'PhD only'], ['funded', 'Funded PhD'],
  ['visa', 'Visa sponsorship'], ['junior', 'Junior roles'], ['senior', 'Senior roles'],
  ['pfe', 'PFE roles'], ['fresh', 'New in 24 hours'], ['hidden', 'Include hidden'],
] as const
const types: Record<string, string> = {job: 'Job', research: 'Research', phd: 'PhD', freelance: 'Freelance', internship: 'Internship'}
const countryPriority = ['Morocco', 'France', 'Germany', 'Canada', 'Netherlands', 'Belgium', 'Switzerland',
  'Luxembourg', 'United Kingdom', 'Ireland', 'Sweden', 'Norway', 'Denmark', 'Finland', 'Austria',
  'Spain', 'Italy', 'Portugal', 'Poland', 'Czechia', 'Qatar', 'United Arab Emirates']
const priority = (country: string | null) => {
  if (!country) return countryPriority.length
  const rank = countryPriority.findIndex(c => c.toLowerCase() === country.toLowerCase())
  return rank < 0 ? countryPriority.length : rank
}
const sortOrder: Record<string, (a: Opportunity, b: Opportunity) => number> = {
  priority: (a, b) => priority(a.country) - priority(b.country) || b.relevance_score - a.relevance_score,
  relevance: (a, b) => b.relevance_score - a.relevance_score,
  newest: (a, b) => (b.published_at ?? '').localeCompare(a.published_at ?? ''),
  discovered: (a, b) => b.first_seen_at.localeCompare(a.first_seen_at),
  deadline: (a, b) => (a.deadline ?? '9999').localeCompare(b.deadline ?? '9999'),
  title: (a, b) => a.title.localeCompare(b.title),
}
const fold = (value: string) => value.normalize('NFD').replace(/\p{Mark}/gu, '').toLowerCase()
const isJob = (job: Opportunity) => ['job', 'internship'].includes(job.opportunity_type)

const seniorTitle = (title: string | null) => /senior|staff|principal|director|head of|lead|architect/i.test(fold(title ?? ''))
const isPFE = (title: string | null, snippet: string | null) => {
  const text = fold(title ?? '') + ' ' + fold(snippet ?? '')
  return /pfe|projet de fin d.etudes|projet de fin detudes|stage|stagiaire|internship|intern\b/.test(text)
}
const initialPage = (): Page => pages.find(p => '#' + p.id === location.hash)?.id ?? 'dashboard'

function inPage(job: Opportunity, page: Page, marks: Marks) {
  if (page === 'morocco') return job.country === 'Morocco' && isJob(job)
  if (page === 'france') return job.country === 'France' && isJob(job)
  if (page === 'germany') return job.country === 'Germany' && isJob(job)
  if (page === 'canada') return job.country === 'Canada' && isJob(job)
  if (page === 'international') return Boolean(job.country && job.country !== 'Morocco' && isJob(job))
  if (page === 'remote') return job.remote === true
  if (page === 'research') return ['phd', 'research'].includes(job.opportunity_type)
  if (page === 'freelance') return job.opportunity_type === 'freelance'
  if (page === 'saved') return Boolean(marks.saved)
  return true
}

function filtered(job: Opportunity, f: Filters, marks: Marks) {
  const haystack = fold([job.title, job.organization, job.location, job.country, job.description_snippet,
    job.source_name, ...job.categories, ...job.matched_keywords].filter(Boolean).join(' '))
  return (f.hidden || !marks.hidden) && fold(f.query).trim().split(/\s+/).every(term => haystack.includes(term))
    && (!f.country || f.country === (job.country ?? 'Unknown')) && (!f.source || f.source === job.source_name)
    && (!f.category || job.categories.includes(f.category)) && (!f.keyword || job.matched_keywords.includes(f.keyword))
    && (!f.type || f.type === job.opportunity_type)
    && (!f.published || Boolean(job.published_at && job.published_at >= f.published))
    && (!f.deadline || Boolean(job.deadline && job.deadline <= f.deadline))
    && (!f.remote || job.remote) && (!f.worldwide || job.remote_eligibility === 'worldwide')
    && (!f.phd || job.opportunity_type === 'phd')
    && (!f.funded || (job.opportunity_type === 'phd' && job.funding_status === 'funded'))
    && (!f.visa || job.visa_sponsorship)
    && (!f.junior || job.experience_level === 'junior' || job.experience_level === null)
    && (f.senior || (job.experience_level !== 'senior' && !seniorTitle(job.title)))
    && (f.pfe || (job.opportunity_type !== 'internship' && !isPFE(job.title, job.description_snippet)))
    && (!f.fresh || ageIsNew(job))
}

function FilterSelect({label, value, options, change}: {label: string; value: string; options: string[]; change: (value: string) => void}) {
  return <label>{label}<select aria-label={label} value={value} onChange={e => change(e.target.value)}>
    <option value="">Any</option>{options.map(option => <option key={option} value={option}>{label === 'Opportunity type' ? types[option] ?? option : option}</option>)}
  </select></label>
}

function Card({job, marks, mark, keyword}: {job: Opportunity; marks: Marks; mark: (name: Mark, value: boolean) => void; keyword: (value: string) => void}) {
  return <article className="card">
    <div className="card-top"><div className="company-icon" aria-hidden="true">{(job.organization ?? job.source_name).slice(0, 2).toUpperCase()}</div>
      <div className="card-badges">{job.status === "expired" && <span className="pill warning">Archived</span>}{job.status === "active" && ageIsNew(job) && <span className="pill new">New</span>}<span className="pill">{types[job.opportunity_type] ?? job.opportunity_type}</span></div>
      <button className="icon-button bookmark" type="button" aria-label={marks.saved ? 'Remove bookmark' : 'Save opportunity'}
        aria-pressed={!!marks.saved} onClick={() => mark('saved', !marks.saved)}><Bookmark size={19} fill={marks.saved ? 'currentColor' : 'none'} /></button></div>
    <h3>{job.title}</h3>
    <p className="organization">{job.organization ?? 'Organization unknown'}</p>
    <div className="card-location"><MapPin size={15} />{[job.location, job.country !== job.location ? job.country : null].filter(Boolean).join(' · ') || 'Location unknown'}</div>
    {job.description_snippet && <p className="snippet">{job.description_snippet}</p>}
    <div className="chips">{job.matched_keywords.map(term => <button type="button" className="chip" key={term} onClick={() => keyword(term)}>{term}</button>)}</div>
    <div className="card-details">
      {job.published_at && <span>Published {dateLabel(job.published_at)}</span>}
      {job.deadline && <span>Closes {dateLabel(job.deadline)}</span>}
      {job.remote === true && <span>{job.remote_eligibility === 'worldwide' ? 'Worldwide remote' : job.remote_eligibility === 'restricted' ? 'Restricted remote' : 'Remote · eligibility unknown'}</span>}
      {job.visa_sponsorship === true && <span>Visa sponsorship</span>}
      {job.relocation_assistance === true && <span>Relocation support</span>}
      {job.funding_status && <span>{job.funding_status === 'funded' ? 'Funded' : 'Unfunded'}</span>}
      {job.salary != null && <span>{[job.salary, job.currency].filter(Boolean).join(' ')}</span>}
    </div>
    <div className="source-line"><span>{job.source_name}</span><span title="Keyword relevance score"><Zap size={13} /> {job.relevance_score} relevance</span></div>
    <div className="card-actions">
      <a className="offer-link" href={safeLink(job.original_url)} target="_blank" rel="noopener noreferrer" onClick={() => mark('viewed', true)}>View Original Offer <ArrowUpRight size={16} /></a>
      <button className="icon-button" type="button" aria-label={marks.applied ? 'Clear applied status' : 'Mark as applied'} title={marks.applied ? 'Clear applied status' : 'Mark as applied'} aria-pressed={!!marks.applied} onClick={() => mark('applied', !marks.applied)}><Check size={17} /></button>
      <button className="icon-button" type="button" aria-label={marks.hidden ? 'Restore opportunity' : 'Hide opportunity'} title={marks.hidden ? 'Restore opportunity' : 'Hide opportunity'} aria-pressed={!!marks.hidden} onClick={() => mark('hidden', !marks.hidden)}><EyeOff size={17} /></button>
    </div>
    {marks.viewed && <small className="viewed">{marks.applied ? 'Viewed · Applied' : 'Viewed'}</small>}
  </article>
}

function Sources({sources}: {sources: Source[]}) {
  return <div className="source-grid">{sources.map(source => <article className="card source-card" key={source.id}>
    <div className="card-top"><Database size={20} /><span className={'pill ' + (source.status === 'error' ? 'warning' : source.status === 'healthy' ? 'new' : '')}>{source.status === 'manual' ? 'Manual search' : source.status}</span></div>
    <h3>{source.name}</h3><p>{source.source_type} · {source.method.toUpperCase()} · {source.enabled ? 'Enabled' : 'Disabled'}</p>
    <p>{source.last_success ? 'Last collected ' + dateLabel(source.last_success) + ' · ' + (source.collected ?? 0) + ' matches' : source.coverage}</p>
    {source.last_error && source.status === 'error' && <p className="error-text">{source.last_error}</p>}
    <a className="offer-link" href={safeLink(source.search_url)} target="_blank" rel="noopener noreferrer">Open source <ArrowUpRight size={16} /></a>
  </article>)}</div>
}

async function getData<T>(file: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(import.meta.env.BASE_URL + 'data/' + file + '.json', { cache: 'no-cache', signal })
  if (!response.ok) throw new Error('Could not load ' + file)
  return response.json() as Promise<T>
}

export default function App() {
  const [page, setPage] = useState<Page>(initialPage)
  const [menuOpen, setMenuOpen] = useState(false)
  const [filters, setFilters] = useStored<Filters>('filters', defaults)
  const [marks, setMarks] = useStored<Record<string, Marks>>('marks', {})
  const [jobs, setJobs] = useState<Opportunity[]>([])
  const [archived, setArchived] = useState<Opportunity[]>([])
  const [sources, setSources] = useState<Source[]>([])
  const [lastUpdate, setLastUpdate] = useState<string | null>(null)
  const [seedDate, setSeedDate] = useState<string | null>(null)
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading')
  const [attempt, retry] = useState(0)
  const [expanded, setExpanded] = useState(false)
  const [limit, setLimit] = useState(24)
  const f = {...defaults, ...filters}

  useEffect(() => {
    const handleHash = () => { setPage(initialPage()); setLimit(24); setMenuOpen(false); window.scrollTo(0, 0) }
    window.addEventListener('hashchange', handleHash)
    return () => window.removeEventListener('hashchange', handleHash)
  }, [])
  useEffect(() => {
    if (!menuOpen) return
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') setMenuOpen(false) }
    const previous = document.body.style.overflow
    document.addEventListener('keydown', onKey)
    document.body.style.overflow = 'hidden'
    return () => { document.removeEventListener('keydown', onKey); document.body.style.overflow = previous }
  }, [menuOpen])
  useEffect(() => {
    const controller = new AbortController()
    Promise.all([
      getData<Opportunity[]>('jobs', controller.signal), getData<Opportunity[]>('archived_jobs', controller.signal),
      getData<Source[]>('sources', controller.signal),
      getData<{last_success: string | null; seed_verified_at?: string}>('last_update', controller.signal),
    ]).then(([jobs, archive, sources, update]) => {
      if (!Array.isArray(jobs) || !Array.isArray(archive) || !Array.isArray(sources)) throw new Error('Invalid dashboard data')
      const today = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Africa/Casablanca' }).format(new Date())
      setJobs(jobs.filter(job => !job.deadline || job.deadline >= today))
      setArchived([...archive, ...jobs.filter(job => job.deadline && job.deadline < today).map(job => ({...job, status: 'expired'}))])
      setSources(sources); setLastUpdate(update.last_success); setSeedDate(update.seed_verified_at ?? null); setStatus('ready')
    }).catch(() => { if (!controller.signal.aborted) setStatus('error') })
    return () => controller.abort()
  }, [attempt])

  const totals = useMemo(() => [
    {label: 'Active opportunities', value: jobs.length, icon: BriefcaseBusiness, link: 'all'},
    {label: 'New in 24 hours', value: jobs.filter(ageIsNew).length, icon: Zap, link: 'all', fresh: true},
    {label: 'Remote jobs', value: jobs.filter(j => j.remote).length, icon: Radio, link: 'remote'},
    {label: 'Funded PhDs', value: jobs.filter(j => j.opportunity_type === 'phd' && j.funding_status === 'funded').length, icon: GraduationCap, link: 'research', funded: true},
    {label: 'Morocco jobs', value: jobs.filter(j => inPage(j, 'morocco', {})).length, icon: MapPin, link: 'morocco'},
    {label: 'International jobs', value: jobs.filter(j => inPage(j, 'international', {})).length, icon: Globe2, link: 'international'},
    {label: 'Freelance projects', value: jobs.filter(j => j.opportunity_type === 'freelance').length, icon: Compass, link: 'freelance'},
    {label: 'Active sources', value: sources.filter(s => s.enabled && s.status === 'healthy').length, icon: Database, link: 'sources'},
  ], [jobs, sources])
  const visibleJobs = page === 'saved' ? [...jobs, ...archived] : jobs
  const results = visibleJobs.filter(j => inPage(j, page, marks[j.id] ?? {}) && filtered(j, f, marks[j.id] ?? {}))
    .sort((a,b) => (sortOrder[f.sort] ?? sortOrder.relevance)(a,b) || a.title.localeCompare(b.title))
  const options = (pick: (job: Opportunity) => string[]) => [...new Set(visibleJobs.flatMap(pick))].sort((a, b) => a.localeCompare(b))
  const activeCount = Object.entries(f).filter(([key, value]) => value !== defaults[key as keyof Filters]).length
  const active = activeCount > 0
  const pageJobs = visibleJobs.filter(j => inPage(j, page, marks[j.id] ?? {}) && !marks[j.id]?.hidden)
  const typeCounts = Object.fromEntries(Object.keys(types).map(type => [type, pageJobs.filter(j => j.opportunity_type === type).length]))
  const errorCount = sources.filter(s => s.status === 'error').length
  const update = <K extends keyof Filters>(key: K, value: Filters[K]) => { setFilters({...f, [key]: value}); setLimit(24) }
  const title = pages.find(p => p.id === page)?.label
  return <div className="app">
    <header className="topbar">
      <div className="topbar-left">
        <button className="icon-button menu-toggle" type="button" aria-label={menuOpen ? 'Close menu' : 'Open menu'}
          aria-controls="nav-menu" aria-expanded={menuOpen} onClick={() => setMenuOpen(!menuOpen)}>
          {menuOpen ? <X size={21} /> : <Menu size={21} />}
        </button>
        <a href="#dashboard" className="brand" onClick={() => setMenuOpen(false)}>
          <span className="brand-icon"><Compass size={23} /></span>
          <span>Opportunity<span className="brand-accent">Finder</span><small>AI OPPORTUNITY FINDER</small></span>
        </a>
      </div>
      <div className="topbar-right">
        <div className="breadcrumb">Workspace <ChevronRight size={14} /> <strong>{title}</strong></div>
      </div>
    </header>
    {menuOpen && <div className="backdrop" onClick={() => setMenuOpen(false)} aria-hidden="true" />}
    <nav id="nav-menu" className={'nav-menu' + (menuOpen ? ' open' : '')} aria-label="Main navigation">
      {pages.map(({id,label,icon: Icon}) => <a href={'#' + id}
        key={id} className={page === id ? 'selected' : ''} aria-current={page === id ? 'page' : undefined}
        onClick={() => setMenuOpen(false)}><Icon size={18} />{label}</a>)}
      <div className="menu-foot"><span className="status-dot" /><span>Personal workspace</span></div>
    </nav>
    <main id="main" tabIndex={-1}>
      <div className="content">
        <div className="heading"><div><h1>{page === 'dashboard' ? 'Opportunity dashboard' : title}</h1>
          <p>{page === 'dashboard' ? 'Discover roles in AI, data, software and research.' : page === 'sources' ? 'Collection health and links to original search pages.' : 'Search and organize relevant opportunities.'}</p></div>
          <div className="updated"><span className={'status-dot ' + (lastUpdate ? '' : 'pending')} /><span>{lastUpdate ? 'Updated ' + dateLabel(lastUpdate) : seedDate ? 'Initial listings verified ' + dateLabel(seedDate) : 'Awaiting first successful collection'}</span></div></div>
        {status === 'error' && <div className="notice" role="alert">The dashboard data could not be loaded. <button type="button" onClick={() => {setStatus('loading'); retry(attempt + 1)}}>Retry</button></div>}
        {status === 'ready' && errorCount > 0 && <div className="notice" role="status">{errorCount} {errorCount === 1 ? 'source reported' : 'sources reported'} an error. <a href="#sources">View source health <ArrowUpRight size={14} /></a></div>}
        {status === 'ready' && page !== 'sources' && !lastUpdate && <div className="notice" role="status">Showing saved sample listings. Live collection has not succeeded yet. Run <code>scripts\run_scraper.bat</code> in the VS Code terminal, then refresh this page. <a href="#sources">Check sources <ArrowUpRight size={14} /></a></div>}
        {status === 'loading' && <div className="card-grid" aria-busy="true" aria-label="Loading opportunities">{[0,1,2].map(i => <div className="skeleton" key={i} />)}</div>}
        {status === 'ready' && (page === 'sources' ? <Sources sources={sources} /> : <>
          {page === 'dashboard' && <div className="stats">{totals.map(({label,value,icon: Icon,link,fresh,funded}) => <a href={'#' + link}
            onClick={() => setFilters({...defaults, fresh: !!fresh, funded: !!funded})} className="stat" key={label}>
            <span className="stat-icon"><Icon size={19} /></span><span className="stat-label">{label}</span><strong>{value}</strong></a>)}</div>}
          <div className="results-header"><div><h2>{page === 'saved' ? 'Your bookmarks' : 'Opportunities'}</h2><span aria-live="polite">{results.length.toLocaleString()} {results.length === 1 ? 'result' : 'results'}</span></div>
            <details className="export"><summary><ArrowDownToLine size={16} /> Export</summary><div><button type="button" onClick={() => download(results, 'csv')}>Download CSV</button><button type="button" onClick={() => download(results, 'json')}>Download JSON</button></div></details></div>
          <div className="toolbar"><label className="search"><Search size={20} /><input type="search" placeholder="Search by title, skill or organization" aria-label="Search opportunities" value={f.query} onChange={e => update('query', e.target.value)} /></label>
            <select className="type-select" aria-label="Opportunity type" value={f.type} onChange={e => update('type', e.target.value)}>
              <option value="">All types ({pageJobs.length})</option>{Object.entries(types).map(([type, label]) => <option key={type} value={type}>{label} ({typeCounts[type]})</option>)}
            </select>
            <button type="button" className={`filter-button${active ? ' active' : ''}`} aria-controls="filters" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}><SlidersHorizontal size={17} /> Filters{activeCount > 0 && <span className="filter-count" aria-label={activeCount + ' active filters'}>{activeCount}</span>}</button>
            <select aria-label="Sort by" value={f.sort} onChange={e => update('sort', e.target.value)}>
              <option value="priority">Preferred countries</option><option value="relevance">Most relevant</option><option value="newest">Newest published</option><option value="discovered">Recently discovered</option><option value="deadline">Closest deadline</option><option value="title">Alphabetical</option>
            </select>{active && <button type="button" className="clear-button" onClick={() => {setFilters(defaults); setLimit(24)}}>Clear filters</button>}</div>
          {(page !== 'all' && page !== 'dashboard' || active) && <div className="scope-note">Showing {results.length} of {visibleJobs.length} opportunities{page !== 'all' && page !== 'dashboard' ? ` in ${title}` : ''}{active ? ' with filters applied' : ''}. <a href="#all" onClick={() => setFilters(defaults)}>View all</a>{active && <button type="button" onClick={() => setFilters(defaults)}>Clear filters</button>}</div>}
          {expanded && <section id="filters" className="filters" aria-label="Opportunity filters">
            <div className="filter-selects">
              <FilterSelect label="Country" value={f.country} options={options(j => [j.country ?? 'Unknown'])} change={value => update('country', value)} />
              <FilterSelect label="Source" value={f.source} options={options(j => [j.source_name])} change={value => update('source', value)} />
              <FilterSelect label="Technical category" value={f.category} options={options(j => j.categories)} change={value => update('category', value)} />
              <FilterSelect label="Keyword" value={f.keyword} options={options(j => j.matched_keywords)} change={value => update('keyword', value)} />
              <label>Published on or after<input type="date" value={f.published} onChange={e => update('published', e.target.value)} /></label>
              <label>Deadline on or before<input type="date" value={f.deadline} onChange={e => update('deadline', e.target.value)} /></label></div>
            <div className="toggles">{boolFilters.map(([key,label]) => <label key={key}><input type="checkbox" checked={f[key]} onChange={e => update(key, e.target.checked)} />{label}</label>)}</div>
          </section>}
          {results.length ? <><div className="card-grid">{results.slice(0, limit).map(job => <Card key={job.id} job={job} marks={marks[job.id] ?? {}}
            mark={(name, value) => setMarks(m => ({...m, [job.id]: {...(m[job.id] ?? {}), [name]: value}}))}
            keyword={value => {update('keyword', value); setExpanded(true)}} />)}</div>
            {limit < results.length && <button type="button" className="more" onClick={() => setLimit(limit + 24)}>Load more opportunities</button>}</> :
            <div className="empty"><div className="empty-icon"><Search size={25} /></div><h3>{page === 'saved' && !active ? 'No saved opportunities' : jobs.length && active ? 'No matching opportunities' : 'No opportunities available yet'}</h3>
              <p>{page === 'saved' && !active ? 'Use the bookmark button on any offer to save it here.' : active && jobs.length ? 'Clear filters or try a different search.' : 'Explore the original search pages while automatic collection is unavailable.'}</p>
              {active && jobs.length ? <button type="button" className="clear-button" onClick={() => setFilters(defaults)}>Clear filters</button> : <a className="offer-link" href={page === 'saved' ? '#all' : '#sources'}>{page === 'saved' ? 'Browse opportunities' : 'Browse sources'} <ArrowUpRight size={16} /></a>}</div>}
        </>)}
      </div>
    </main>
  </div>
}
