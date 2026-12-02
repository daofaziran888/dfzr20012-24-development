# 合同风险条款审查台

法务、业务人员和签约方在审查台中对合同条款进行文本比对、风险提示和条款修正，系统基于本地规则匹配识别常见条款陷阱并提供替换建议。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 合同登记 | `contract` | 合同 | 合同名称、签约主体、合同金额 |
| 条款扫描 | `clause_scanner` | 扫描报告 | 被扫合同、扫描范围、扫描结果 |
| 风险记录 | `risk_entry` | 风险条目 | 风险类型、涉及条款、严重程度 |
| 修正建议 | `replacement` | 建议条目 | 原文摘录、风险说明、修正方案 |
| 审查规则 | `rule_set` | 规则 | 规则名称、适用情形、触发条件 |
| 模板管理 | `template` | 模板 | 模板名称、合同类型、版本号 |
| 模板核验凭据 | `template_verification` | 核验凭据 | 凭据编号、核验版本、引用范围、担保条件、核验结论 |
| 模板核验批次 | `verification_batch` | 核验批次 | 批次编号、模板数量、已完成数、批次状态 |
| 版本比对 | `compare` | 比对记录 | 基准版本、对比版本、差异数量 |
| 审批流程 | `approval` | 审批节点 | 审批人、审批意见、审批时间 |
| 签章管理 | `stamp` | 签章记录 | 签章类型、用章时间、用章人员 |
| 签约方信息 | `party_info` | 签约方 | 主体名称、统一代码、法定代表人 |
| 归档记录 | `archive` | 归档 | 归档分类、保存位置、保管期限 |
| 到期提醒 | `expiry` | 提醒记录 | 关联合同、到期性质、提醒日期 |
| 条款冲突 | `conflict` | 冲突记录 | 冲突条款、冲突根源、协商方案 |
| 补充协议 | `amendment` | 补充协议 | 原始合同、补充内容、签署日期 |
| 争议案件 | `dispute` | 案件 | 案由、涉案合同、标的金额 |
| 风险统计 | `statistics` | 统计报告 | 统计周期、合同总数、风险合同数 |
| 外聘意见 | `external_opinion` | 意见书 | 律所名称、出具日期、法律意见 |
| 案例库 | `knowledge` | 案例 | 案例名称、案由分类、裁判结果 |

## 模板核验凭据（批量预检）

模板管理新增「模板核验凭据」能力，入口在前端侧边栏 **模板核验凭据**（路由 `/template_verification`），
后端领域逻辑位于 `backend/app/services/template_verification.py` 与
`backend/app/services/template_inference.py`，专用接口前缀 `/api/verification`：

| 接口 | 说明 |
| --- | --- |
| `POST /api/verification/batches` | 一次提交多份模板 `{template_ids, submitted_by, interrupt_after?}`，逐条做正文条款推断并立即落库；`interrupt_after` 可在处理 N 条后暂停 |
| `GET /api/verification/batches` / `/{id}` | 批次列表 / 含逐条凭据的批次详情 |
| `POST /api/verification/batches/{id}/resume` | 恢复中断批次，只处理待核验/异常条目，已完成条目不重跑、不重新批准（可传 `limit`） |
| `POST /api/verification/batches/{id}/items/{seq}/reverify` | 单条补齐/重新核验，生成新凭据，旧凭据保留且不被改写 |
| `GET /api/verification/credentials/{id}` | 凭据详情：冻结的主模板/引用附件版本、正文哈希、担保抽取、规则命中与拦截项 |
| `POST /api/verification/template-revisions` | 模板正文更正并生成新版本（旧正文入版本历史） |
| `POST /api/verification/contract-drafts` | 合同登记消费凭据生成**草稿**；守卫校验结论、模板绑定、引用存在性与版本一致性 |
| `POST /api/verification/contracts/{id}/scope-check` | 实际办理前核对合同正在使用的核验范围 |
| `POST /api/contract/{id}/actions`（`登记合同`） | 关联凭据的合同在实际办理时自动复核范围/担保条件，不通过则拦截流转 |

关键规则：

- 每份凭据都冻结**实际推断的主模板与引用附件版本号 + 正文哈希 + 正文快照**，
  担保期间等判断按当时版本得出；附件更正后旧凭据仍是更正前结论，新核验生成新凭据，不混写。
- 核验范围含高风险担保冲突（如主模板保证期间三年、担保附页 v1.0 为六个月）或引用缺失时，
  凭据结论为「核验不通过」，不能用于建合同。
- 凭据与模板一一绑定：服务模板的凭据不能用于赊销主模板，两份互不相关的核验结论不能互相替代；
  核验后模板/附件版本漂移的，实际办理核对会拦截并要求重新核验。
- 合同草稿记录 `核验凭据编号`、`核验范围快照`（文档角色/ID/版本/哈希/担保条件），
  登记合同（实际办理）时再次核对，通过后写入 `办理核对状态=核对通过`。

### 场景演练（三份模板的完整走查）

种子数据内置同一批三份模板：`TEMP-0004 赊销主合同模板`（引用 `TEMP-0005 保证担保附页`）、
`TEMP-0005 保证担保附页`（负责人韩担保，预检中将保证期间由六个月更正为三年 v1.1）、
`TEMP-0006 独立技术服务合同模板`（无引用）。一键执行题述操作序列并做 29 项断言：

```bash
cd backend
bash scripts/run_scenario.sh        # 自动用全新库启动后端、运行 scripts/run_scenario.py、关闭服务
# 或对已运行的服务手动执行：
.venv/bin/python scripts/run_scenario.py http://127.0.0.1:8000
```

对应回归测试：`backend/tests/test_template_verification.py`（`pytest tests/` 共 20 个用例）。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
