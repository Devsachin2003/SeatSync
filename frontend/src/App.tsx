import { useEffect, useState } from "react"
import {
  ArrowRight, Box, ChartNoAxesCombined, Check, ChevronRight, CircleAlert,
  CircleCheck, Clock3, CreditCard, FileQuestion, FlaskConical,
  Layers, Monitor, RefreshCw, Search, ShieldAlert, X,
} from "lucide-react"

const statuses = {
  paid_but_missing: { title: "Paid but missing", icon: CircleAlert },
  insufficient_evidence: { title: "Insufficient evidence", icon: FileQuestion },
  review_only: { title: "Review only", icon: ShieldAlert },
  matched: { title: "Matched", icon: CircleCheck },
}

type Source = "billing" | "provisioning"
type Snapshot = { event_id: string; revision: number; observed_at: string }
export type Case = {
  id: number
  account_id: string
  feature_key: "advanced_reports"
  status: keyof typeof statuses
  reasons: string[]
  evaluated_at: string
  freshness_seconds: number
  billing: (Snapshot & { entitled: boolean }) | null
  provisioning: (Snapshot & { enabled: boolean }) | null
}

const time = (date: string) => new Date(date).toISOString().slice(11, 19) + " UTC"
const name = (id: string) => id.replace(/[-_]/g, " ").replace(/\b\w/g, c => c.toUpperCase())
const number = (id: number) => "CS-" + String(id).padStart(4, "0")

function Status({ status }: Pick<Case, "status">) {
  const { icon: Icon, title } = statuses[status]
  return <span className={"badge " + status}><Icon size={14}/>{title}</span>
}

function Evidence({ item, source }: { item: Case; source: Source }) {
  const snapshot = item[source]
  const billing = source === "billing"
  const Icon = billing ? CreditCard : Box
  const positive = billing ? item.billing?.entitled : item.provisioning?.enabled
  const label = billing ? (positive ? "Entitled" : "Not entitled") : (positive ? "Enabled" : "Disabled")
  const stale = item.reasons.includes(source + "_stale")
  const minutes = snapshot && Math.floor((Date.parse(item.evaluated_at) - Date.parse(snapshot.observed_at)) / 60000)
  return <section className="source" id={source} tabIndex={-1}>
    <header><Icon size={18}/>{billing ? "Billing" : "Provisioning"}
      <span>Simulated</span></header>
    {snapshot ? <>
      <div className="value">
        {positive ? <Check size={20}/> : <X size={20}/>} {label}
        <small className={stale ? "stale" : ""}><Clock3 size={13}/>
          {stale ? "Stale" : "Fresh"} · {minutes ? minutes + "m ago" : "<1m ago"}
        </small>
      </div>
      <dl>
        <dt>Revision</dt><dd>r{snapshot.revision}</dd>
        <dt>Observed</dt><dd>{snapshot.observed_at.slice(0,10)} {time(snapshot.observed_at)}</dd>
        <dt>Event ID</dt><dd>{snapshot.event_id}</dd>
      </dl>
    </> : <p className="missing">No observation received</p>}
  </section>
}

function Detail({ item }: { item: Case }) {
  let explanation: string, next: string
  switch (item.status) {
    case "paid_but_missing":
      explanation = "Billing includes Advanced Reports, but provisioning has it disabled."
      next = "Confirm the account and both revisions with a sandbox reviewer."
      break
    case "matched":
      explanation = item.billing?.entitled
        ? "Billing includes Advanced Reports and provisioning has it enabled."
        : "Billing excludes Advanced Reports and provisioning has it disabled."
      next = "No change needed."
      break
    case "review_only":
      explanation = "Provisioning has Advanced Reports enabled without a billing entitlement."
      next = "Ask a reviewer to investigate the unexpected access. Leave access unchanged."
      break
    case "insufficient_evidence":
      explanation = "There is not enough current evidence to compare access."
      next = "Request fresh observations from " + item.reasons.map(r => r.split("_")[0]).join(" and ") + "."
  }
  return <article className="panel detail">
    <div className="line"><code>{number(item.id)}</code><Status status={item.status}/></div>
    <h2>{name(item.account_id)}</h2>
    <div className="subtitle"><ChartNoAxesCombined size={16}/> Advanced Reports <span>·</span>
      <code>{item.account_id}</code></div>
    <div className="summary">
      <strong>{explanation}</strong>
      <div className="codes">{item.reasons.map(reason => <code key={reason}>{reason}</code>)}</div>
    </div>
    <div className="line section-title"><h3>Source evidence</h3>
      <span>{item.freshness_seconds / 60} min freshness window</span>
    </div>
    <div className="sources">
      <Evidence source="billing" item={item}/>
      <Evidence source="provisioning" item={item}/>
    </div>
    <div className="next"><ArrowRight size={18}/><div><h3>Next step</h3>{next}</div></div>
  </article>
}

export function App() {
  const [rows, setRows] = useState<Case[] | null>(null)
  const [selected, select] = useState<number>()
  const [search, setSearch] = useState("")
  const [error, setError] = useState(false)
  const [loading, setLoading] = useState(false)
  const [refreshId, refresh] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    async function fetchCases() {
      setLoading(true)
      try {
        const response = await fetch("/api/cases", { signal: controller.signal })
        if (!response.ok) throw Error()
        setRows(await response.json())
        setError(false)
      } catch {
        if (!controller.signal.aborted) setError(true)
      } finally {
        setLoading(false)
      }
    }
    fetchCases()
    const timer = setInterval(fetchCases, 30000)
    return () => { controller.abort(); clearInterval(timer) }
  }, [refreshId])

  const filtered = rows?.filter(item =>
    [item.account_id, name(item.account_id), number(item.id), statuses[item.status].title]
      .some(field => field.toLowerCase().includes(search.trim().toLowerCase())))
  const active = filtered?.find(item => item.id === selected) ?? filtered?.[0]
  return <>
    <nav><div className="wrap line">
      <div className="brand"><Layers/> SeatSync</div>
      <div className="modes"><span><FlaskConical/> Synthetic data</span><span><Monitor/> Local sandbox</span></div>
    </div></nav>
    <main className="wrap">
      <div className="line heading">
        <h1>Entitlement cases</h1>
        <div className="actions">{active && !error && <span>Checked {time(active.evaluated_at)}</span>}
          <button disabled={loading} onClick={() => refresh(refreshId + 1)}><RefreshCw size={15}/> Refresh</button>
        </div>
      </div>
      {error ? <p role="alert">Couldn’t load cases. Refresh to try again.</p>
        : !rows ? <p role="status">Loading cases…</p>
        : !rows.length ? <p role="status">No cases yet. Ingest demo events to populate the queue.</p>
        : <div className="workspace">
          <aside className="panel">
            <div className="queue-title"><h3>Case queue</h3><span>{filtered?.length}</span></div>
            <label><Search size={16}/><input type="search" placeholder="Search account or status"
              aria-label="Search cases" value={search} onChange={e => setSearch(e.target.value)}/></label>
            {filtered?.map(item => <button key={item.id} className="row"
              aria-pressed={item.id === active?.id} onClick={() => select(item.id)}>
              <div><strong>{name(item.account_id)}</strong><code>{number(item.id)}</code></div>
              <Status status={item.status}/><ChevronRight size={17}/>
            </button>)}
          </aside>
          {active ? <Detail item={active}/> : <p role="status">No cases match your search.</p>}
        </div>}
    </main>
  </>
}
