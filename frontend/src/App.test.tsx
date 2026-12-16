import { afterEach, expect, test, vi } from "vitest"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { App, type Case } from "./App"

const observed_at = "2026-01-01T00:00:00Z"
const item: Case = {
  history: [], id: 1, account_id: "northstar-labs", feature_key: "advanced_reports",
  evaluated_at: "2026-01-01T00:02:00Z", freshness_seconds: 900,
  status: "paid_but_missing", reasons: ["entitled_but_disabled"],
  billing: { entitled: true, event_id: "bill-1", revision: 42, observed_at },
  provisioning: { enabled: false, event_id: "prov-1", revision: 17, observed_at },
}

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

test("opens a mismatch and distinguishes missing data from disabled access", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json([
    item, { ...item, id: 2, account_id: "cedar", status: "insufficient_evidence",
      reasons: ["provisioning_missing"], provisioning: null },
  ])))
  render(<App/>)
  expect(screen.getByText(/Loading cases/)).toBeTruthy()
  expect(await screen.findByText("Disabled")).toBeTruthy()
  expect(screen.getByText("Entitled")).toBeTruthy()
  expect(screen.getByText("bill-1")).toBeTruthy()
  expect(screen.getByText("r17")).toBeTruthy()
  fireEvent.click(screen.getByText("Cedar"))
  expect(screen.getByText("No observation received")).toBeTruthy()
  expect(screen.queryByText("Disabled")).toBeNull()
  fireEvent.change(screen.getByLabelText("Search cases"), { target: { value: "unknown" } })
  expect(screen.getByText(/No cases match/)).toBeTruthy()
})

test("refresh recovers from a failed read and handles empty results", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(new Response(null, { status: 503 }))
    .mockResolvedValueOnce(Response.json([])))
  render(<App/>)
  expect(await screen.findByRole("alert")).toBeTruthy()
  fireEvent.click(screen.getByText("Refresh"))
  expect(await screen.findByText(/No cases yet/)).toBeTruthy()
})

test("labels stale evidence and asks for new observations", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json([
    { ...item, status: "insufficient_evidence", reasons: ["billing_stale"],
      billing: { ...item.billing, observed_at: "2025-12-31T23:42:00Z" } },
  ])))
  render(<App/>)
  expect(await screen.findByText("Stale · 20m ago")).toBeTruthy()
  expect(screen.getByText(/Request fresh observations from billing/)).toBeTruthy()
})

function localCases(rows: Case[] = [item]) {
  return Response.json(rows, {headers: {"X-SeatSync-Mode": "local"}})
}

async function reviewCase() {
  render(<App/>)
  await screen.findByText("Review repair")
  fireEvent.change(screen.getByLabelText("Search cases"), {target: {value: "paid but missing"}})
  fireEvent.click(screen.getByText("Review repair"))
  const approve = screen.getByText("Approve & enable") as HTMLButtonElement
  expect(approve.disabled).toBe(true)
  fireEvent.change(screen.getByLabelText("Local reviewer token"), {target: {value: "test-token"}})
  expect(approve.disabled).toBe(true)
  fireEvent.click(screen.getByRole("checkbox"))
  expect(approve.disabled).toBe(false)
  fireEvent.click(approve)
}

test("public mode has no repair controls", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json([item],
    {headers: {"X-SeatSync-Mode": "public"}})))
  render(<App/>)
  expect(await screen.findByText("Public read-only demo")).toBeTruthy()
  expect(screen.queryByText("Review repair")).toBeNull()
})

test("a stale approval requires refresh and new consent", async () => {
  const request = vi.fn().mockResolvedValueOnce(localCases())
    .mockResolvedValueOnce(new Response(null, {status: 409}))
    .mockResolvedValueOnce(localCases([{...item, billing: {...item.billing!, revision: 43}}]))
  vi.stubGlobal("fetch", request)
  await reviewCase()
  expect((await screen.findByRole("alert")).textContent).toContain("Approval rejected")
  expect(screen.queryByText("Approve & enable")).toBeNull()
  const [path, options] = request.mock.calls[1]
  expect(path).toBe("/api/cases/1/repairs")
  expect(options.headers.Authorization).toBe("Bearer test-token")
  expect(JSON.parse(options.body)).toEqual({approved: true, billing_revision: 42, provisioning_revision: 17})
  fireEvent.click(screen.getByText("Refresh case"))
  expect(await screen.findByText("r43")).toBeTruthy()
  fireEvent.click(screen.getByText("Review repair"))
  expect((screen.getByRole("checkbox") as HTMLInputElement).checked).toBe(false)
  expect((screen.getByLabelText("Local reviewer token") as HTMLInputElement).value).toBe("")
})

test("network retry reuses one key and renders the persisted audit", async () => {
  const after: Case = {...item, status: "matched", reasons: ["access_agrees"],
    provisioning: {...item.provisioning!, enabled: true, revision: 18}, history: [{
      reviewed_at: observed_at, reviewer: "local-reviewer", result: "enabled", reason: "approved",
      expected: {billing_revision: 42, provisioning_revision: 17}, observed: {billing: 42, provisioning: 17},
      new_revision: 18, event_id: "repair-123",
    }]}
  const request = vi.fn().mockResolvedValueOnce(localCases())
    .mockRejectedValueOnce(Error("lost response")).mockResolvedValueOnce(Response.json(after.history[0]))
    .mockResolvedValueOnce(localCases([after]))
  vi.stubGlobal("fetch", request)
  await reviewCase()
  await screen.findByRole("alert")
  fireEvent.click(screen.getByText("Approve & enable"))
  expect(await screen.findByText("Advanced Reports enabled")).toBeTruthy()
  expect(screen.getByText("Enabled")).toBeTruthy()
  expect(screen.queryByText("Review repair")).toBeNull()
  const key = request.mock.calls[1][1].headers["Idempotency-Key"]
  expect(key).toBeTruthy()
  expect(request.mock.calls[2][1].headers["Idempotency-Key"]).toBe(key)
})

test("labels the fake provider, shows verified citations and hides output on case changes", async () => {
  const response = Response.json([item, {...item, id: 2, account_id: "cedar"}], {
    headers: {"X-SeatSync-Mode": "local", "X-SeatSync-Provider": "fake"},
  })
  const evidence = (["billing", "provisioning"] as const).map(source => ({
    case_id: item.id, account_id: item.account_id, source, id: source + ":" + item[source]!.event_id,
    event_id: item[source]!.event_id, revision: item[source]!.revision, stale: false, missing: false,
  }))
  const request = vi.fn().mockResolvedValueOnce(response).mockResolvedValueOnce(Response.json({
    method: "agent", diagnosis: item.status, evidence, summary: "Access missing.", action: "Check both sources.",
  }))
  vi.stubGlobal("fetch", request)
  render(<App/>)
  fireEvent.click(await screen.findByText("Fake agent"))
  expect(await screen.findByText("Fake agent · Verified")).toBeTruthy()
  expect(screen.getByRole("link", {name:"Billing r42"}).getAttribute("href")).toBe("#billing")
  expect(request.mock.calls[1][0]).toBe("/api/cases/1/explanations?mode=agent")
  fireEvent.click(screen.getByText("Cedar"))
  expect(screen.queryByText("Fake agent · Verified")).toBeNull()
})

test("rejects explanations for superseded evidence and keeps public mode deterministic", async () => {
  const request = vi.fn().mockResolvedValueOnce(Response.json([item], {
    headers: {"X-SeatSync-Mode": "public", "X-SeatSync-Provider": "llama"},
  })).mockResolvedValueOnce(Response.json({diagnosis: "matched", summary:"Wrong case"}))
  vi.stubGlobal("fetch", request)
  render(<App/>)
  fireEvent.click(await screen.findByText("Explain with rules"))
  expect(await screen.findByText("Evidence changed. Refresh the case.")).toBeTruthy()
  expect(screen.queryByText("Local model")).toBeNull()
  expect(screen.queryByText("Wrong case")).toBeNull()
})

test("labels the fixed public clock without presenting it as a live check", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json([item], {headers: {
    "X-SeatSync-Mode": "public", "X-SeatSync-Snapshot": "2026-01-01T12:00:00+00:00",
  }})))
  render(<App/>)
  expect(await screen.findByText(/Fixed demo snapshot.*2026-01-01 at 12:00:00 UTC/)).toBeTruthy()
  expect(screen.queryByText(/Checked /)).toBeNull()
  expect(screen.queryByText("Review repair")).toBeNull()
})
