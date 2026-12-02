<template>
  <section class="page verification-page" data-module="template_verification">
    <header class="page-head">
      <div>
        <h2>模板核验凭据</h2>
        <p class="page-desc">
          法务一次提交多份模板正文做条款推断；每份凭据冻结实际推断的主模板与引用附件版本，
          合同登记只消费「核验通过」且范围与当前版本一致的凭据。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="refresh-verification" type="button" :disabled="loading" @click="reload">
          {{ loading ? '加载中…' : '刷新核验数据' }}
        </button>
        <RouterLink class="btn primary router-link-btn" to="/contract">前往合同登记办理</RouterLink>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">核验凭据总数</span>
        <strong class="stat-value">{{ credentials.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">核验通过</span>
        <strong class="stat-value pass">{{ passedCredentials.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">核验不通过 / 已作废</span>
        <strong class="stat-value warn">{{ credentials.length - passedCredentials.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">核验批次</span>
        <strong class="stat-value">{{ batches.length }}</strong>
      </article>
    </div>

    <p v-if="feedback" class="feedback" :class="feedback.kind === 'ok' ? 'feedback-ok' : 'feedback-err'" role="status">
      {{ feedback.text }}
    </p>

    <!-- ① 批量提交 -->
    <section class="panel" data-testid="batch-submit-panel">
      <h3>① 批量预检模板正文</h3>
      <p class="panel-hint">勾选同一批要核验的模板（含赊销主模板、担保附页、独立服务模板），可设置处理 N 条后中断，随后逐条恢复。</p>
      <div class="template-checklist">
        <label v-for="tpl in templates" :key="String(tpl.id)" class="template-check">
          <input
            type="checkbox"
            :value="Number(tpl.id)"
            :checked="selectedTemplateIds.includes(Number(tpl.id))"
            :data-testid="`template-check-${tpl.id}`"
            @change="toggleTemplate(Number(tpl.id))"
          />
          <span class="tpl-name">#{{ tpl.id }} {{ tpl['模板名称'] }}</span>
          <span class="tag">{{ tpl['合同类型'] }} · {{ tpl['版本号'] }}</span>
          <span v-if="tpl['正文']" class="tag tag-body">含正文</span>
          <span v-else class="tag tag-no-body">无正文</span>
        </label>
      </div>
      <form class="submit-form" @submit.prevent="submitBatch">
        <label class="form-field">
          <span>提交人（法务）</span>
          <input v-model="submitForm.submitted_by" data-testid="batch-submitted-by" placeholder="张法务" />
        </label>
        <label class="form-field narrow">
          <span>中断条数（可选）</span>
          <input v-model="submitForm.interrupt_after" type="number" min="1" data-testid="batch-interrupt-after" placeholder="如 2" />
        </label>
        <button class="btn primary" data-testid="submit-batch" type="submit" :disabled="busy || !selectedTemplateIds.length">
          {{ busy ? '批量核验中…' : `批量提交 ${selectedTemplateIds.length} 份模板` }}
        </button>
      </form>
    </section>

    <!-- ② 批次与逐条结果 -->
    <section class="panel" data-testid="batch-list-panel">
      <h3>② 核验批次与逐条结果（中断可恢复，已通过条目不重跑）</h3>
      <p v-if="!batches.length" class="empty-state">暂无核验批次，请先在上方批量提交。</p>
      <article v-for="batch in batches" :key="String(batch.id)" class="batch-card" :data-testid="`batch-card-${batch.id}`">
        <header class="batch-head">
          <div>
            <strong>{{ batch['批次编号'] }}</strong>
            <span class="badge" :class="statusClass(batch.status)">{{ batch.status }}</span>
            <span class="muted">提交人：{{ batch['提交人'] }} · {{ batch['提交时间'] }}</span>
          </div>
          <div class="batch-actions">
            <span class="muted">完成 {{ batch['已完成数'] }}/{{ batch['模板数量'] }}</span>
            <button class="btn" :data-testid="`resume-batch-${batch.id}`" type="button" @click="resumeBatch(batch)">
              恢复核验
            </button>
          </div>
        </header>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr><th>序号</th><th>模板</th><th>逐条状态</th><th>核验凭据</th><th>结论 / 拦截说明</th><th>操作</th></tr>
            </thead>
            <tbody>
              <tr v-for="item in batch.items" :key="`${batch.id}-${item.seq}`">
                <td>{{ item.seq }}</td>
                <td>{{ item['模板名称'] }} <span class="muted">#{{ item.template_id }}</span></td>
                <td><span class="badge" :class="statusClass(item.status)">{{ item.status }}</span></td>
                <td>
                  <button v-if="item.credential" class="link mono" type="button"
                    :data-testid="`view-cred-${item.credential.id}`"
                    @click="openCredential(item.credential_detail ?? item.credential)">
                    {{ item.credential['凭据编号'] }}
                  </button>
                  <span v-else class="muted">—</span>
                </td>
                <td class="cell-message">{{ item.message || '等待核验' }}</td>
                <td class="row-actions">
                  <button class="link" type="button"
                    :data-testid="`reverify-${batch.id}-${item.seq}`"
                    @click="reverifyItem(batch, item.seq)">
                    重新核验
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </article>
    </section>

    <!-- ③ 凭据清单 -->
    <section class="panel" data-testid="credential-list-panel">
      <h3>③ 模板核验凭据（版本范围已冻结）</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>凭据编号</th><th>模板</th><th>版本</th><th>引用附件</th>
              <th>高风险命中</th><th>担保条件</th><th>结论</th><th>核验时间</th><th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="cred in credentials" :key="String(cred.id)" :data-testid="`cred-row-${cred.id}`">
              <td class="mono">{{ cred['凭据编号'] }}</td>
              <td>{{ cred['模板名称'] }}</td>
              <td>{{ cred['核验版本'] }}</td>
              <td>{{ cred['引用范围'] }}</td>
              <td>{{ cred['高风险数'] }}</td>
              <td class="cell-guarantee" :title="cred['担保条件']">{{ cred['担保条件'] }}</td>
              <td><span class="badge" :class="statusClass(cred.status)">{{ cred['核验结论'] }}</span></td>
              <td class="nowrap">{{ cred['核验时间'] }}</td>
              <td class="row-actions">
                <button class="link" type="button" :data-testid="`view-cred-table-${cred.id}`" @click="openCredential(cred)">查看范围</button>
                <button v-if="cred.status === '核验通过'" class="link danger" type="button"
                  :data-testid="`void-cred-${cred.id}`" @click="voidCredential(cred)">作废凭据</button>
              </td>
            </tr>
            <tr v-if="!credentials.length">
              <td colspan="9" class="empty-state">暂无核验凭据，提交批量预检后生成。</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- ④ 凭据消费：生成合同草稿 -->
    <section class="panel draft-panel" data-testid="credential-draft-panel">
      <h3>④ 合同登记消费凭据 → 生成合同草稿</h3>
      <p class="panel-hint">
        只能选择「核验通过」的凭据；系统会校验凭据绑定的模板与引用版本，
        高风险担保冲突、引用缺失、版本漂移以及拿无关凭据顶替都会被拦截。
        草稿在「合同登记」执行登记合同（实际办理）时会再次核对核验范围。
      </p>
      <form class="draft-form" @submit.prevent="submitDraft">
        <label class="form-field grow">
          <span>核验凭据（仅核验通过）</span>
          <select v-model="draftForm.credential_id" data-testid="cred-draft-select">
            <option value="" disabled>请选择凭据</option>
            <option v-for="cred in passedCredentials" :key="String(cred.id)" :value="String(cred.id)">
              {{ cred['凭据编号'] }}｜{{ cred['模板名称'] }}@{{ cred['核验版本'] }}
            </option>
          </select>
        </label>
        <label class="form-field grow">
          <span>合同名称</span>
          <input v-model="draftForm.contract_name" required data-testid="cred-draft-name" placeholder="例如：华东贸易赊销合同" />
        </label>
        <label class="form-field grow">
          <span>签约主体</span>
          <input v-model="draftForm.party" required data-testid="cred-draft-party" placeholder="例如：华东贸易有限公司" />
        </label>
        <label class="form-field narrow">
          <span>合同金额（元）</span>
          <input v-model="draftForm.amount" type="number" min="0" step="0.01" required data-testid="cred-draft-amount" />
        </label>
        <button class="btn primary" data-testid="cred-draft-submit" type="submit" :disabled="draftBusy">
          {{ draftBusy ? '生成中…' : '生成合同草稿' }}
        </button>
      </form>
      <div v-if="draftResult" class="draft-result feedback-ok" data-testid="cred-draft-result">
        已生成合同草稿 #{{ draftResult.id }}「{{ draftResult['合同名称'] }}」，
        状态：{{ draftResult.status }}；追溯凭据 {{ draftResult['核验凭据编号'] }}；
        办理核对状态：{{ draftResult['办理核对状态'] }}。
        <RouterLink class="link" to="/contract">去合同登记办理核对 →</RouterLink>
      </div>
    </section>

    <!-- 凭据范围详情弹窗 -->
    <div v-if="detailCred" class="modal-backdrop" data-testid="credential-detail-modal" @click.self="detailCred = null">
      <div class="modal modal-wide">
        <h3>核验凭据 {{ detailCred['凭据编号'] }}
          <span class="badge" :class="statusClass(detailCred.status)">{{ detailCred['核验结论'] }}</span>
        </h3>
        <p class="muted">
          {{ detailCred['模板名称'] }}@{{ detailCred['核验版本'] }} · 批次 {{ detailCred['批次编号'] }} ·
          {{ detailCred['核验时间'] }} · 负责人 {{ detailCred['负责人'] }}
        </p>

        <h4>冻结的核验范围（实际推断的版本，更正前后不混写）</h4>
        <div v-for="doc in detailCred.scope?.documents ?? []" :key="`${doc.role}-${doc.template_id}`" class="scope-doc">
          <div class="scope-doc-head">
            <span class="tag">{{ doc.role }}</span>
            <strong>《{{ doc.name }}》{{ doc.version }}</strong>
            <span class="mono muted">{{ doc.hash }}</span>
          </div>
          <dl v-if="doc.guarantee" class="guarantee-grid">
            <div><dt>保证方式</dt><dd>{{ doc.guarantee.mode || '未明示' }}</dd></div>
            <div><dt>保证期间</dt><dd>{{ doc.guarantee.period_raw || '未解析' }}<template v-if="doc.guarantee.period_months != null">（{{ doc.guarantee.period_months }}个月）</template></dd></div>
            <div class="wide"><dt>担保范围</dt><dd>{{ doc.guarantee.scope || '—' }}</dd></div>
          </dl>
          <p v-else class="muted">该文档未约定担保条款。</p>
        </div>

        <h4>核对拦截项</h4>
        <ul v-if="detailCred.checks?.blockers?.length" class="blocker-list">
          <li v-for="(b, i) in detailCred.checks.blockers" :key="i">
            <span class="badge badge-danger">{{ b.level }}</span>{{ b.message }}
          </li>
        </ul>
        <p v-else class="feedback-ok">无引用缺失、无担保冲突，范围核对通过。</p>

        <h4>条款推断命中（规则引擎）</h4>
        <p class="muted">
          主模板条款 {{ detailCred.inference?.clause_count ?? '—' }} 条；
          范围命中规则 {{ detailCred.inference?.findings?.length ?? 0 }} 项，
          其中高风险 {{ detailCred['高风险数'] }} 项。
        </p>

        <div class="page-actions">
          <button class="btn primary" type="button" @click="detailCred = null">关闭</button>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { RouterLink } from 'vue-router'

import {
  createContractDraftFromCredential,
  getVerificationBatch,
  listEntries,
  listVerificationBatches,
  resumeVerificationBatch,
  reverifyBatchItem,
  runAction as applyAction,
  submitVerificationBatch,
} from '@/api/backend-service'

type AnyRow = Record<string, any>

const templates = ref<AnyRow[]>([])
const credentials = ref<AnyRow[]>([])
const batches = ref<AnyRow[]>([])
const selectedTemplateIds = ref<number[]>([])
const loading = ref(false)
const busy = ref(false)
const draftBusy = ref(false)
const feedback = ref<{ kind: 'ok' | 'err'; text: string } | null>(null)
const detailCred = ref<AnyRow | null>(null)
const draftResult = ref<AnyRow | null>(null)

const submitForm = reactive({ submitted_by: '张法务', interrupt_after: '' })
const draftForm = reactive({ credential_id: '', contract_name: '', party: '', amount: '' })

const passedCredentials = computed(() => credentials.value.filter((c) => c.status === '核验通过'))

function setFeedback(kind: 'ok' | 'err', text: string) {
  feedback.value = { kind, text }
}

function statusClass(status: unknown): string {
  if (status === '核验通过' || status === '已完成') return 'badge-ok'
  if (status === '核验不通过' || status === '已中断' || status === '已作废' || status === '核验异常') {
    return 'badge-danger'
  }
  return 'badge-info'
}

function toggleTemplate(id: number) {
  if (selectedTemplateIds.value.includes(id)) {
    selectedTemplateIds.value = selectedTemplateIds.value.filter((item) => item !== id)
  } else {
    selectedTemplateIds.value = [...selectedTemplateIds.value, id]
  }
}

async function reload() {
  loading.value = true
  try {
    const [templatePage, credentialPage, batchPage] = await Promise.all([
      listEntries('template'),
      listEntries('template_verification'),
      listVerificationBatches(),
    ])
    templates.value = templatePage.items as AnyRow[]
    credentials.value = credentialPage.items as AnyRow[]
    const details = await Promise.all(
      (batchPage.items as AnyRow[]).map((row) => getVerificationBatch(Number(row.id)).catch(() => row)),
    )
    batches.value = details
    // 默认勾选带正文的场景模板（三份），方便直接演练
    if (!selectedTemplateIds.value.length) {
      selectedTemplateIds.value = templates.value
        .filter((tpl) => Boolean(tpl['正文']))
        .map((tpl) => Number(tpl.id))
    }
  } catch (error) {
    setFeedback('err', error instanceof Error ? error.message : '核验数据加载失败')
  } finally {
    loading.value = false
  }
}

async function submitBatch() {
  if (!selectedTemplateIds.value.length) {
    setFeedback('err', '请至少勾选一份模板')
    return
  }
  busy.value = true
  feedback.value = null
  try {
    const interrupt = submitForm.interrupt_after.trim() === '' ? null : Number(submitForm.interrupt_after)
    const result = await submitVerificationBatch({
      template_ids: [...selectedTemplateIds.value],
      submitted_by: submitForm.submitted_by || '法务',
      interrupt_after: Number.isFinite(interrupt) ? interrupt : null,
    })
    if (!result.ok) {
      setFeedback('err', result.message)
    } else {
      setFeedback('ok', result.message)
      await reload()
    }
  } catch (error) {
    setFeedback('err', error instanceof Error ? error.message : '批量提交失败')
  } finally {
    busy.value = false
  }
}

async function resumeBatch(batch: AnyRow) {
  feedback.value = null
  try {
    const result = await resumeVerificationBatch(Number(batch.id))
    setFeedback(result.ok ? 'ok' : 'err', result.message)
    if (result.ok) await reload()
  } catch (error) {
    setFeedback('err', error instanceof Error ? error.message : '恢复核验失败')
  }
}

async function reverifyItem(batch: AnyRow, seq: number) {
  feedback.value = null
  try {
    const result = await reverifyBatchItem(Number(batch.id), seq)
    setFeedback(result.ok ? 'ok' : 'err', result.message)
    if (result.ok) await reload()
  } catch (error) {
    setFeedback('err', error instanceof Error ? error.message : '单项重新核验失败')
  }
}

function openCredential(cred: AnyRow) {
  detailCred.value = cred
}

async function voidCredential(cred: AnyRow) {
  feedback.value = null
  try {
    const result = await applyAction('template_verification', Number(cred.id), '作废凭据')
    setFeedback(result.ok ? 'ok' : 'err', result.message)
    if (result.ok) await reload()
  } catch (error) {
    setFeedback('err', error instanceof Error ? error.message : '作废失败')
  }
}

async function submitDraft() {
  const credentialId = Number(draftForm.credential_id)
  if (!credentialId) {
    setFeedback('err', '请选择核验通过的凭据')
    return
  }
  if (!draftForm.contract_name.trim() || !draftForm.party.trim()) {
    setFeedback('err', '请填写合同名称与签约主体')
    return
  }
  draftBusy.value = true
  feedback.value = null
  draftResult.value = null
  try {
    const cred = credentials.value.find((c) => Number(c.id) === credentialId)
    const result = await createContractDraftFromCredential({
      credential_id: credentialId,
      contract_name: draftForm.contract_name.trim(),
      party: draftForm.party.trim(),
      amount: Number(draftForm.amount || 0),
      template_id: cred?.scope?.template_id ? Number(cred.scope.template_id) : undefined,
      operator: submitForm.submitted_by || undefined,
    })
    if (!result.ok) {
      setFeedback('err', result.message)
    } else {
      if (result.entry) draftResult.value = result.entry as AnyRow
      setFeedback('ok', result.message)
      draftForm.contract_name = ''
      draftForm.party = ''
      draftForm.amount = ''
    }
  } catch (error) {
    setFeedback('err', error instanceof Error ? error.message : '合同草稿创建失败')
  } finally {
    draftBusy.value = false
  }
}

onMounted(reload)
</script>

<style scoped>
.verification-page .panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px 18px;
  margin: 16px 0;
}
.panel h3 { margin: 0 0 6px; font-size: 16px; }
.panel-hint { color: var(--muted); font-size: 12.5px; line-height: 1.7; margin: 0 0 12px; }
.muted { color: var(--muted); font-size: 12px; }
.mono { font-family: 'IBM Plex Mono', monospace; font-size: 12px; }
.nowrap { white-space: nowrap; }
.router-link-btn { text-decoration: none; display: inline-flex; align-items: center; }
.feedback { border-radius: 8px; padding: 10px 14px; font-size: 13px; margin: 10px 0; line-height: 1.6; }
.feedback-ok { background: #eaf6ee; color: #16794c; border: 1px solid #bfe3cd; }
.feedback-err { background: #fdeceb; color: #b42318; border: 1px solid #f5c6c2; }
.stat-value.pass { color: #16794c; }
.stat-value.warn { color: #b42318; }
.template-checklist { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 8px; margin-bottom: 14px; }
.template-check { display: flex; align-items: center; gap: 8px; border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; font-size: 13px; cursor: pointer; background: #fafbfc; }
.template-check input { min-height: auto; width: 16px; height: 16px; }
.tpl-name { font-weight: 600; }
.tag { display: inline-block; background: #eef2f7; color: #344e40; border-radius: 999px; padding: 2px 10px; font-size: 11.5px; white-space: nowrap; }
.tag-body { background: #e6f4ea; color: #16794c; }
.tag-no-body { background: #f1f5f9; color: #94a3b8; }
.submit-form, .draft-form { display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-end; }
.form-field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.form-field input, .form-field select { font: inherit; border: 1px solid #9eafa4; border-radius: 6px; padding: 8px; min-width: 180px; }
.form-field.narrow input { min-width: 110px; }
.form-field.grow { flex: 1 1 200px; }
.form-field.grow select, .form-field.grow input { width: 100%; }
.batch-card { border: 1px solid var(--border); border-radius: 10px; padding: 12px; margin: 12px 0; background: #fcfdfc; }
.batch-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; }
.batch-head > div { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.batch-actions { display: flex; align-items: center; gap: 10px; }
.badge { display: inline-block; border-radius: 999px; padding: 2px 10px; font-size: 11.5px; font-weight: 600; white-space: nowrap; }
.badge-ok { background: #e6f4ea; color: #16794c; }
.badge-danger { background: #fdeceb; color: #b42318; }
.badge-info { background: #e8f0fe; color: #1f6feb; }
.cell-message { max-width: 320px; color: #475569; font-size: 12px; }
.cell-guarantee { max-width: 280px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.link.danger { color: #b42318; }
.draft-result { margin-top: 12px; }
.modal-wide { width: min(860px, 100%); }
.modal h4 { margin: 16px 0 8px; font-size: 14px; }
.scope-doc { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; margin: 8px 0; background: #fafbfc; }
.scope-doc-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 6px; }
.guarantee-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px 16px; margin: 0; }
.guarantee-grid dt { font-size: 11.5px; color: var(--muted); }
.guarantee-grid dd { margin: 2px 0 0; font-size: 13px; }
.guarantee-grid .wide { grid-column: 1 / -1; }
.blocker-list { margin: 0; padding-left: 0; list-style: none; display: flex; flex-direction: column; gap: 8px; }
.blocker-list li { display: flex; gap: 8px; align-items: flex-start; font-size: 13px; line-height: 1.6; background: #fdeceb; border: 1px solid #f5c6c2; border-radius: 8px; padding: 8px 10px; }
@media (max-width: 720px) {
  .guarantee-grid { grid-template-columns: 1fr; }
  .template-checklist { grid-template-columns: 1fr; }
}
</style>
