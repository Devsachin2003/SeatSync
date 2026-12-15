import { afterEach, expect, test, vi } from "vitest"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { App, type Case } from "./App"

const observed_at = "2026-01-01T00:00:00Z"
const item: Case = {
  id: 1, account_id: "northstar-labs", feature_key: "advanced_reports",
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
