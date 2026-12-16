import { useState } from "react"
import { BookOpen, Link2 } from "lucide-react"
import type { Case } from "./App"

type Evidence = {
  case_id: number; account_id: string; id: string; source: "billing" | "provisioning"
  event_id: string | null; revision: number | null; stale: boolean; missing: boolean
}

type Answer = {
  diagnosis: Case["status"]
  method: "baseline" | "agent" | "fallback"
  evidence: Evidence[]
  summary: string
  action: string
  fallback_reason: string | null
}

function current(answer: Answer, item: Case) {
  return answer.diagnosis === item.status && answer.evidence.length === 2 &&
    answer.evidence.every(row => row.case_id === item.id && row.account_id === item.account_id &&
      row.event_id === (item[row.source]?.event_id ?? null) &&
      row.revision === (item[row.source]?.revision ?? null) &&
      row.stale === item.reasons.includes(row.source + "_stale"))
}

export function Explanation({item, provider}: {item: Case; provider: string}) {
  const [answer, setAnswer] = useState<Answer>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const agent = provider === "llama" ? "Local model" : "Fake agent"
  async function explain(mode: "agent" | "baseline") {
    setBusy(true)
    setAnswer(undefined)
    setError("")
    try {
      const res = await fetch(`/api/cases/${item.id}/explanations?mode=${mode}`, {method: "POST"})
      if (res.status === 409) {
        setError("Evidence changed. Refresh the case.")
        return
      }
      if (!res.ok) throw Error()
      const data = await res.json() as Answer
      if (!current(data, item)) setError("Evidence changed. Refresh the case.")
      else setAnswer(data)
    } catch {
      setError("Explanation unavailable. Check the source cards below.")
    } finally { setBusy(false) }
  }

  return <div className="explanation">
    <div className="explain-buttons">
      <button disabled={busy} onClick={() => explain("baseline")}><BookOpen size={15}/> Explain with rules</button>
      {(provider === "fake" || provider === "llama") &&
        <button disabled={busy} onClick={() => explain("agent")}>{agent}</button>}
      {busy && <span>Checking evidence…</span>}
    </div>
    {error && <p role="alert">{error}</p>}
    {answer && <div className="answer" aria-live="polite">
      <strong>{answer.method === "agent" ? agent + " · Verified" :
        answer.method === "baseline" ? "Rules" : "Rules fallback"}</strong>
      {answer.fallback_reason && <code>{answer.fallback_reason}</code>}
      <p>{answer.summary} {answer.action}</p>
      <div className="citations">
        {answer.evidence.map(row => <a key={row.id} href={"#" + row.source} title={row.id}>
          <Link2 size={14}/>{row.source === "billing" ? "Billing" : "Provisioning"}
          {row.missing ? " missing" : " r" + row.revision}
        </a>)}
      </div>
    </div>}
  </div>
}
