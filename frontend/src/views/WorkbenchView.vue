<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button
          v-if="meta.key === 'contract'"
          class="btn"
          data-testid="open-cred-draft"
          type="button"
          @click="openCredDraft"
        >
          凭核验凭据建草稿
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="showCredDraft" class="modal-backdrop" data-testid="cred-draft-modal">
      <form class="modal" @submit.prevent="submitCredDraft">
        <h3>凭模板核验凭据创建合同草稿</h3>
        <p class="modal-hint">
          仅可选择「核验通过」的凭据；系统校验凭据绑定的模板与引用附件版本，
          高风险担保冲突、引用缺失、版本漂移或无关凭据顶替都会被拦截。
          草稿执行「登记合同」实际办理时会再次核对核验范围与担保条件。
        </p>
        <label class="create-field">
          <span>核验凭据（按模板范围绑定，不可跨模板替代）</span>
          <select v-model="credForm.credential_id" data-testid="contract-cred-select" required>
            <option value="" disabled>请选择核验通过的凭据</option>
            <option v-for="cred in credOptions" :key="String(cred.id)" :value="String(cred.id)">
              {{ cred['凭据编号'] }}｜{{ cred['模板名称'] }}@{{ cred['核验版本'] }}
            </option>
          </select>
        </label>
        <label v-for="field in credTextFields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input
            v-model="credForm[field]"
            :data-testid="`cred-create-${field}`"
            :required="field !== '合同金额'"
            :type="field === '合同金额' ? 'number' : 'text'"
            step="0.01"
          />
        </label>
        <p v-if="credError" class="error-text" data-testid="cred-draft-error">{{ credError }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCredDraft = false">取消</button>
          <button class="btn primary" data-testid="submit-cred-draft" type="submit" :disabled="credSubmitting">
            {{ credSubmitting ? '提交中…' : '生成合同草稿' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="successMessage" class="success-text" data-testid="action-success">{{ successMessage }}</span>
      <span v-else-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import {
  createContractDraftFromCredential,
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const successMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})

// 合同登记：凭模板核验凭据创建草稿
const showCredDraft = ref(false)
const credSubmitting = ref(false)
const credError = ref('')
const credOptions = ref<EntryRow[]>([])
const credTextFields = ['合同名称', '签约主体', '合同金额'] as const
const credForm = reactive<Record<string, string>>({
  credential_id: '',
  合同名称: '',
  签约主体: '',
  合同金额: '',
})
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    successMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function openCredDraft() {
  credError.value = ''
  successMessage.value = ''
  credForm.credential_id = ''
  credForm['合同名称'] = ''
  credForm['签约主体'] = ''
  credForm['合同金额'] = ''
  showCredDraft.value = true
  try {
    const payload = await listEntries('template_verification')
    credOptions.value = payload.items.filter((row) => row.status === '核验通过')
  } catch (error) {
    credError.value = error instanceof Error ? error.message : '核验凭据读取失败'
  }
}

async function submitCredDraft() {
  credError.value = ''
  const credentialId = Number(credForm.credential_id)
  if (!credentialId) {
    credError.value = '请选择核验通过的凭据'
    return
  }
  if (!credForm['合同名称'].trim() || !credForm['签约主体'].trim()) {
    credError.value = '请填写合同名称与签约主体'
    return
  }
  credSubmitting.value = true
  try {
    const credential = credOptions.value.find((row) => Number(row.id) === credentialId) as
      | (EntryRow & { scope?: { template_id?: number } })
      | undefined
    const result = await createContractDraftFromCredential({
      credential_id: credentialId,
      contract_name: credForm['合同名称'].trim(),
      party: credForm['签约主体'].trim(),
      amount: Number(credForm['合同金额'] || 0),
      template_id: credential?.scope?.template_id ? Number(credential.scope.template_id) : undefined,
    })
    if (!result.ok) throw new Error(result.message)
    showCredDraft.value = false
    successMessage.value = result.message
    await reload()
  } catch (error) {
    credError.value = error instanceof Error ? error.message : '合同草稿创建失败'
  } finally {
    credSubmitting.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    successMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>

<style scoped>
.success-text {
  color: #16794c;
  font-weight: 600;
}
.modal-hint {
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.7;
  margin: 0 0 12px;
}
.create-field select {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 8px;
  font: inherit;
  background: #fff;
}
</style>
