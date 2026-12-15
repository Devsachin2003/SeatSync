import { useState, type FormEvent } from "react"
import { CheckCircle2, History, ShieldCheck, ShieldX } from "lucide-react"
import type { Case } from "./App"

export type ReviewRecord = {
  reviewed_at: string
  reviewer: string
  result: "enabled" | "rejected"
  reason: "approved" | "revision_changed" | "ineligible" | "revision_limit"
  expected: { billing_revision: number; provisioning_revision: number }
  observed: { billing?: number; provisioning?: number }
  new_revision: number | null
  event_id: string | null
}

type FormProps = {
  item: Case
  close: () => void
  refresh: () => void
}

export function ApprovalForm({item, close, refresh}: FormProps) {
  const [key] = useState(() => crypto.randomUUID())
  const [token, setToken] = useState("")
  const [approved, setApproved] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState("")
  const [blocked, setBlocked] = useState(false)
  const billing = item.billing!.revision
  const provisioning = item.provisioning!.revision

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!approved || !token.trim() || busy || blocked) return
    setBusy(true)
    setMessage("")
    try {
      const response = await fetch(`/api/cases/${item.id}/repairs`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json", Authorization: "Bearer " + token.trim(),
          "Idempotency-Key": key,
        },
        body: JSON.stringify({approved, billing_revision: billing, provisioning_revision: provisioning}),
        signal: AbortSignal.timeout(10000),
      })
      if (response.ok) {
        refresh()
        return
      }
      if (response.status === 401) {
        setToken("")
        setMessage("Invalid reviewer token. Get the current token from the local container.")
      } else if (response.status === 409 || response.status === 403) {
        setBlocked(true)
        setToken("")
        setApproved(false)
        setMessage(response.status === 409
          ? "Approval rejected. Refresh the case and review both sources before approving again."
          : "This demo is read-only. Refresh to see the current mode.")
      } else {
        setMessage("Couldn’t confirm the outcome. Retry this approval or refresh the case.")
      }
    } catch {
      setMessage("Couldn’t confirm the outcome. Retry this approval or refresh the case.")
    } finally {
      setBusy(false)
    }
  }

  return <form className="approval" onSubmit={submit}>
    <h3><ShieldCheck size={18}/> Review sandbox repair</h3>
    <p>Billing r{billing} · Provisioning r{provisioning} · Auto-refresh paused during review</p>
    {!blocked && <>
      <label className="token">Local reviewer token
        <input type="password" autoComplete="off" value={token} disabled={busy}
          onChange={e => setToken(e.target.value)}/>
      </label>
      <details><summary>Where do I find the token?</summary>
        <code>docker compose exec -T api cat /tmp/seatsync-reviewer</code>
      </details>
      <label className="consent">
        <input type="checkbox" checked={approved} disabled={busy}
          onChange={e => setApproved(e.target.checked)}/>
        I approve enabling Advanced Reports for {item.account_id} in sandbox provisioning only.
      </label>
    </>}
    {message && <p role="alert">{message}</p>}
    <div className="controls">
      {blocked ? <button type="button" className="primary" onClick={refresh}>Refresh case</button>
        : <button className="primary" disabled={busy || !approved || !token.trim()}>
            {busy ? "Submitting…" : "Approve & enable"}
          </button>}
      <button type="button" disabled={busy} onClick={close}>Cancel</button>
    </div>
  </form>
}

const rejection = {
  revision_changed: "Source revisions changed",
  ineligible: "Evidence stale or ineligible",
  revision_limit: "Revision limit reached",
  approved: "",
}

export function Timeline({history}: {history: ReviewRecord[]}) {
  return <section className="timeline">
    <h3><History size={17}/> Repair history</h3>
    {!history.length && <p>No approval attempts yet.</p>}
    {history.map((entry, index) => {
      const success = entry.result === "enabled"
      const Icon = success ? CheckCircle2 : ShieldX
      return <div className="entry" key={entry.event_id ?? index}>
        <Icon size={17} color={success ? "#08766f" : "#ae4c19"}/>
        <div>
          <strong>{success ? "Advanced Reports enabled" : "Approval rejected"}</strong>
          <p>Billing r{entry.expected.billing_revision} · Provisioning r{entry.expected.provisioning_revision}
            {success ? " → r" + entry.new_revision : " · " + rejection[entry.reason]}</p>
          {entry.reason === "revision_changed" && <p>Observed billing {entry.observed.billing ? "r" + entry.observed.billing : "missing"} ·
            provisioning {entry.observed.provisioning ? "r" + entry.observed.provisioning : "missing"}</p>}
          <p>{entry.reviewer} · {entry.reviewed_at.slice(0,19).replace("T", " ")} UTC</p>
          {entry.event_id && <code>{entry.event_id}</code>}
        </div>
      </div>
    })}
  </section>
}
