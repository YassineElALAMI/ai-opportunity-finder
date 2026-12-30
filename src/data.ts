import { useState } from 'react'

export type Opportunity = {
  id: string; title: string; organization: string | null; original_url: string
  source_id: string; source_name: string; source_url: string; country: string | null; location: string | null
  opportunity_type: string; categories: string[]; matched_keywords: string[]; description_snippet: string | null
  published_at: string | null; deadline: string | null; first_seen_at: string; last_seen_at: string
  remote: boolean | null; remote_eligibility: string | null; visa_sponsorship: boolean | null
  relocation_assistance: boolean | null; experience_level: string | null; funding_status: string | null
  salary: string | number | null; currency: string | null; relevance_score: number; status: string
}

export type Source = {
  id: string; name: string; homepage: string; search_url: string; enabled: boolean; method: string
  source_type: string; status: string; coverage: string; last_success?: string; collected?: number; last_error?: string
}

export function useStored<T>(key: string, fallback: T) {
  const name = 'opportunity-finder:' + key
  const [value, change] = useState<T>(() => {
    try { const current = localStorage.getItem(name); return current ? JSON.parse(current) as T : fallback }
    catch { return fallback }
  })
  function set(valueOrUpdater: T | ((prev: T) => T)) {
    change(valueOrUpdater)
    try { const resolved = typeof valueOrUpdater === 'function' ? (valueOrUpdater as (prev: T) => T)(value) : valueOrUpdater; localStorage.setItem(name, JSON.stringify(resolved)) } catch { /* Preference remains available for this session. */ }
  }
  return [value, set] as const
}

export function ageIsNew(job: Opportunity) {
  return Date.now() - Date.parse(job.first_seen_at) < 86_400_000
}

export function dateLabel(value?: string | null) {
  if (!value || Number.isNaN(Date.parse(value))) return 'Unknown'
  return new Intl.DateTimeFormat('en', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'Africa/Casablanca' }).format(new Date(value))
}

export function safeLink(value: string) {
  try { const url = new URL(value); return ['http:', 'https:'].includes(url.protocol) ? url.href : undefined }
  catch { return undefined }
}

export function download(jobs: Opportunity[], format: 'json' | 'csv') {
  const fields: (keyof Opportunity)[] = [
    'id', 'title', 'organization', 'original_url', 'source_id', 'source_name', 'source_url', 'country', 'location',
    'opportunity_type', 'categories', 'matched_keywords', 'description_snippet', 'published_at', 'deadline',
    'first_seen_at', 'last_seen_at', 'remote', 'remote_eligibility', 'visa_sponsorship', 'relocation_assistance',
    'experience_level', 'funding_status', 'salary', 'currency', 'relevance_score', 'status',
  ]
  function cell(value: Opportunity[keyof Opportunity]) {
    let content = Array.isArray(value) ? value.join('; ') : String(value ?? '')
    if (/^[\s]*[=+\-@]/.test(content) || /^[\t\r\n]/.test(content)) content = "'" + content
    return '"' + content.replaceAll('"', '""') + '"'
  }
  const output = format === 'json' ? JSON.stringify(jobs, null, 2) : '\uFEFF' + [
    fields.join(','), ...jobs.map(job => fields.map(key => cell(job[key])).join(',')),
  ].join('\r\n')
  const url = URL.createObjectURL(new Blob([output], {type: format === 'json' ? 'application/json' : 'text/csv;charset=utf-8'}))
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = 'opportunities.' + format
  anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
