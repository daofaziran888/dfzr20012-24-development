import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// ============================================================
// 模板核验凭据与批量预检
// ============================================================

export type VerificationPayload = {
  template_ids: number[]
  submitted_by?: string
  interrupt_after?: number | null
  note?: string
}

export async function submitVerificationBatch(
  payload: VerificationPayload,
): Promise<ActionResult> {
  const response = await request('/api/verification/batches', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return await response.json()
}

export async function listVerificationBatches(): Promise<{ items: Record<string, unknown>[]; total: number }> {
  const response = await request('/api/verification/batches')
  if (!response.ok) throw new Error('核验批次读取失败')
  return await response.json()
}

export async function getVerificationBatch(batchId: number): Promise<Record<string, unknown>> {
  const response = await request(`/api/verification/batches/${batchId}`)
  if (!response.ok) throw new Error('核验批次详情读取失败')
  return await response.json()
}

export async function resumeVerificationBatch(
  batchId: number,
  limit?: number,
): Promise<ActionResult> {
  const response = await request(`/api/verification/batches/${batchId}/resume`, {
    method: 'POST',
    body: JSON.stringify(limit ? { limit } : {}),
  })
  return await response.json()
}

export async function reverifyBatchItem(
  batchId: number,
  seq: number,
): Promise<ActionResult> {
  const response = await request(`/api/verification/batches/${batchId}/items/${seq}/reverify`, {
    method: 'POST',
    body: JSON.stringify({}),
  })
  return await response.json()
}

export async function getVerificationCredential(credentialId: number): Promise<EntryRow> {
  const response = await request(`/api/verification/credentials/${credentialId}`)
  if (!response.ok) throw new Error('核验凭据详情读取失败')
  return (await response.json()) as EntryRow
}

export async function reviseTemplateBody(payload: {
  template_id: number
  body: string
  version?: string
  owner?: string
  note?: string
  updated_at?: string
}): Promise<ActionResult> {
  const response = await request('/api/verification/template-revisions', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return await response.json()
}

export async function createContractDraftFromCredential(payload: {
  credential_id: number
  contract_name: string
  party: string
  amount: number
  template_id?: number
  operator?: string
}): Promise<ActionResult> {
  const response = await request('/api/verification/contract-drafts', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return await response.json()
}

export async function checkContractScope(contractId: number): Promise<ActionResult> {
  const response = await request(`/api/verification/contracts/${contractId}/scope-check`, {
    method: 'POST',
    body: JSON.stringify({}),
  })
  return await response.json()
}
