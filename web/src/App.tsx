import { useEffect, useState, useSyncExternalStore } from 'react'
import LeaderboardsPage from './leaderboards/LeaderboardsPage'
import PlayoffDrafts from './playoff/PlayoffDrafts'

type ApiStatus = 'checking' | 'connected' | 'unreachable'
type Page = 'playoff' | 'leaderboards'

const STATUS_TEXT: Record<ApiStatus, string> = {
  checking: 'Checking API…',
  connected: 'API connected',
  unreachable: 'API unreachable',
}

const PAGES: { page: Page; href: string; label: string }[] = [
  { page: 'playoff', href: '#/playoff', label: 'Playoff drafts' },
  { page: 'leaderboards', href: '#/leaderboards', label: 'Leaderboards' },
]

async function checkApi(): Promise<ApiStatus> {
  try {
    const response = await fetch('/healthz')
    return response.ok ? 'connected' : 'unreachable'
  } catch {
    return 'unreachable'
  }
}

function currentPage(): Page {
  return window.location.hash === '#/leaderboards' ? 'leaderboards' : 'playoff'
}

function onHashChange(callback: () => void): () => void {
  window.addEventListener('hashchange', callback)
  return () => window.removeEventListener('hashchange', callback)
}

function App() {
  const [status, setStatus] = useState<ApiStatus>('checking')
  const page = useSyncExternalStore(onHashChange, currentPage)
  const [visited, setVisited] = useState<ReadonlySet<Page>>(() => new Set([page]))

  if (!visited.has(page)) setVisited(new Set([...visited, page]))

  useEffect(() => {
    let ignore = false
    checkApi().then((result) => {
      if (!ignore) setStatus(result)
    })
    return () => {
      ignore = true
    }
  }, [])

  return (
    <>
      <header className="app-header">
        <h1>Fantasy Agent</h1>
        <nav className="app-nav" aria-label="Main">
          {PAGES.map((entry) => (
            <a
              key={entry.page}
              href={entry.href}
              aria-current={page === entry.page ? 'page' : undefined}
            >
              {entry.label}
            </a>
          ))}
        </nav>
        <p className={`api-status api-${status}`}>{STATUS_TEXT[status]}</p>
      </header>
      <main>
        {visited.has('playoff') && (
          <div hidden={page !== 'playoff'}>
            <PlayoffDrafts />
          </div>
        )}
        {visited.has('leaderboards') && (
          <div hidden={page !== 'leaderboards'}>
            <LeaderboardsPage />
          </div>
        )}
      </main>
    </>
  )
}

export default App
