"""模板核验凭据与批量预检领域服务。

业务规则（对应模板核验场景）：

* 法务一次提交多份模板，批次逐条做正文条款推断，每条结果立即落库，
  中断后可恢复；已完成条目（尤其核验通过且引用不变的）不重跑、不重新批准。
* 每份核验凭据冻结"实际推断的主模板 + 引用附件"的版本号与正文哈希，
  更正前后的判断各自独立，绝不混写。
* 合同登记只能消费状态为核验通过、且模板范围与当前版本一致的凭据；
  一份凭据只能证明它自己链接的模板，两份互不相关的结论不能互相替代。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.services.template_inference import (
    build_scope_checks,
    infer_document,
    scope_text,
    summarize_guarantee,
)
from app.store import store
from app.textutil import content_hash


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def credential_summary(cred: dict[str, Any] | None) -> dict[str, Any] | None:
    if not cred:
        return None
    return {
        "id": cred.get("id"),
        "凭据编号": cred.get("凭据编号"),
        "模板名称": cred.get("模板名称"),
        "核验版本": cred.get("核验版本"),
        "核验结论": cred.get("核验结论"),
        "status": cred.get("status"),
        "担保条件": cred.get("担保条件"),
        "高风险数": cred.get("高风险数"),
    }


def evaluate_credential(
    cred: dict[str, Any] | None,
    *,
    expected_template_id: int | str | None = None,
    check_current: bool = True,
) -> dict[str, Any]:
    """合同登记消费凭据前的统一守卫。

    返回 {ok, blockers, scope_text}；blockers 非空即必须拦截。
    """
    blockers: list[dict[str, Any]] = []
    if cred is None:
        return {"ok": False, "blockers": [
            {"code": "CREDENTIAL_MISSING", "level": "高风险",
             "message": "模板核验凭据不存在，请先提交批量预检"}],
            "scope_text": ""}

    code = cred.get("凭据编号") or f"#{cred.get('id')}"
    recorded_blockers = (cred.get("checks") or {}).get("blockers", [])
    if cred.get("status") == "已作废":
        blockers.append({"code": "CREDENTIAL_REVOKED", "level": "高风险",
                         "message": f"核验凭据 {code} 已作废，不能用于合同登记"})
    elif cred.get("status") != "核验通过" or cred.get("conclusion") != "核验通过":
        reasons = [b.get("message", "") for b in recorded_blockers]
        detail = "；".join(r for r in reasons if r) or f"凭据结论为{cred.get('status')}"
        blockers.append({"code": "CREDENTIAL_NOT_PASSED", "level": "高风险",
                         "message": f"核验凭据 {code} 结论为「{cred.get('核验结论') or cred.get('status')}」：{detail}"})

    scope = cred.get("scope") or {}
    scope_template_id = scope.get("template_id")
    if expected_template_id is not None and str(expected_template_id) != str(scope_template_id):
        blockers.append({
            "code": "SCOPE_MISMATCH", "level": "高风险",
            "message": f"核验凭据 {code} 实际核验的是模板 #{scope_template_id}"
                       f"《{scope.get('template_name') or cred.get('模板名称')}》"
                       f"{scope.get('template_version', '')}，不能用于模板 #{expected_template_id}；"
                       f"两份互不相关的核验结论不能互相替代",
        })

    documents = scope.get("documents") or []
    if check_current:
        for doc in documents:
            current = store.find("template", int(doc["template_id"]))
            if current is None:
                blockers.append({
                    "code": "REFERENCE_MISSING", "level": "高风险",
                    "message": f"核验范围中的{doc.get('role', '文档')}《{doc.get('name')}》"
                               f"（模板 #{doc['template_id']}）已不存在，引用缺失",
                })
                continue
            current_hash = current.get("正文哈希") or content_hash(current.get("正文", ""))
            if current_hash != doc.get("hash"):
                blockers.append({
                    "code": "VERSION_DRIFT", "level": "高风险",
                    "message": f"《{doc.get('name')}》已从核验时的 {doc.get('version')} "
                               f"更新为 {current.get('版本号')}，凭据 {code} 链接的版本与当前正文不一致，"
                               f"需补齐/重新核验后再办理",
                })

    return {
        "ok": not blockers,
        "blockers": blockers,
        "recorded_blockers": recorded_blockers,
        "scope_text": scope_text(documents) if documents else str(cred.get("核验范围", "")),
        "credential_code": code,
    }


class TemplateVerificationService(BaseModuleService):
    """模板核验凭据模块：每条凭据是一次逐条核验运行的冻结结论。"""

    MODULE = "template_verification"
    ENTITY = "模板核验凭据"
    LIST_FIELDS = [
        "凭据编号", "批次编号", "模板名称", "合同类型", "核验版本", "引用范围",
        "推断条款", "高风险数", "担保条件", "核验结论", "负责人", "核验时间", "备注说明",
    ]
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = ["核验通过", "核验不通过", "已作废"]
    ACTION_RULES = {"作废凭据": "已作废"}
    NEGATIVE_ACTIONS = ["作废凭据"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        # 凭据是逐条核验运行的冻结结论，必须由批量预检生成，禁止手工登记伪造。
        return None, ["模板核验凭据只能由批量预检生成，请调用 /api/verification/batches 提交模板"]

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在"
        if action == "作废凭据":
            linked = [
                row for row in store.rows("contract")
                if row.get("核验凭据ID") == entry_id and row.get("status") != "已撤回"
            ]
            if linked:
                names = "、".join(str(row.get("合同名称", row.get("id"))) for row in linked[:3])
                return None, f"凭据 {entry.get('凭据编号')} 已被合同「{names}」引用，不能作废"
        return super()._run_action(entry_id, action)

    def run_item_verification(
        self,
        *,
        batch_id: int,
        batch_code: str,
        seq: int,
        template_id: int,
        submitted_by: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """对批次中的一条模板执行正文条款推断并持久化凭据（独立事务，逐条落库）。"""
        primary_tmpl = store.find("template", template_id)
        if primary_tmpl is None:
            return None, f"模板 #{template_id} 不存在，无法核验"

        declared_refs = list(primary_tmpl.get("引用附件") or [])
        reference_docs: list[dict[str, Any]] = []
        for decl in declared_refs:
            ref_id = decl.get("ref_id")
            try:
                ref_id_int = int(ref_id)
            except (TypeError, ValueError):
                continue
            ref_tmpl = store.find("template", ref_id_int)
            if ref_tmpl is None:
                # 引用缺失仍继续推断主模板，并在 blockers 中记录
                continue
            reference_docs.append(infer_document(
                role="引用附件",
                template_id=ref_tmpl["id"],
                name=ref_tmpl.get("模板名称", ""),
                version=ref_tmpl.get("版本号", ""),
                body=ref_tmpl.get("正文", "") or "",
            ))

        primary_doc = infer_document(
            role="主模板",
            template_id=primary_tmpl["id"],
            name=primary_tmpl.get("模板名称", ""),
            version=primary_tmpl.get("版本号", ""),
            body=primary_tmpl.get("正文", "") or "",
        )
        blockers = build_scope_checks(primary_doc, reference_docs, declared_refs)
        conclusion = "核验通过" if not blockers else "核验不通过"

        all_findings = list(primary_doc["findings"]) + [
            finding for doc in reference_docs for finding in doc["findings"]
        ]
        high_count = sum(1 for f in all_findings if f.get("risk_level") == "高风险")
        documents = [primary_doc, *reference_docs]
        guarantee_summary = summarize_guarantee(documents, blockers)

        record: dict[str, Any] = {
            "status": conclusion,
            "pending": False,
            "abnormal": conclusion != "核验通过",
            "凭据编号": "",
            "批次编号": batch_code,
            "模板名称": primary_tmpl.get("模板名称", ""),
            "合同类型": primary_tmpl.get("合同类型", ""),
            "核验版本": primary_tmpl.get("版本号", ""),
            "引用范围": "、".join(f"{doc['name']}@{doc['version']}" for doc in reference_docs)
                        or "无引用附件",
            "推断条款": f"主模板{primary_doc['clause_count']}条，范围命中规则{len(all_findings)}项",
            "高风险数": high_count,
            "担保条件": guarantee_summary,
            "核验结论": conclusion,
            "负责人": submitted_by or primary_tmpl.get("负责人", ""),
            "核验时间": now_text(),
            "备注说明": "；".join(b["message"] for b in blockers)
                        if blockers else "条款推断完成，主模板与引用附件的实际版本已冻结",
            "batch_id": batch_id,
            "batch_item_seq": seq,
            "conclusion": conclusion,
            "scope": {
                "template_id": int(primary_tmpl["id"]),
                "template_name": primary_tmpl.get("模板名称", ""),
                "template_version": primary_tmpl.get("版本号", ""),
                "template_hash": primary_doc["hash"],
                "declared_references": declared_refs,
                "documents": documents,
            },
            "inference": {
                "clause_count": primary_doc["clause_count"],
                "findings": all_findings,
                "overall_risk": primary_doc["overall_risk"],
            },
            "checks": {"blockers": blockers},
        }
        return self._append_credential(record), ""

    def _append_credential(self, record: dict[str, Any]) -> dict[str, Any]:
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            credential_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            record["id"] = credential_id
            record["凭据编号"] = f"TVC-{credential_id:04d}"
            rows.append(record)
            return record


class VerificationBatchService(BaseModuleService):
    """批量核验批次：提交、逐条处理、中断恢复与单项补验。"""

    MODULE = "verification_batch"
    ENTITY = "模板核验批次"
    LIST_FIELDS = [
        "批次编号", "提交人", "模板数量", "已完成数", "批次状态",
        "提交时间", "负责人", "备注说明",
    ]
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = ["进行中", "已中断", "已完成"]
    ACTION_RULES: dict[str, str] = {}

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        # 批次必须携带模板清单并启动逐条核验，统一走专用提交接口。
        return None, ["核验批次请通过 POST /api/verification/batches 提交 template_ids 创建"]

    def list_batches(self) -> list[dict[str, Any]]:
        return sorted(store.rows(self.MODULE), key=lambda row: int(row.get("id", 0)), reverse=True)

    def get_detail(self, batch_id: int) -> dict[str, Any] | None:
        batch = store.find(self.MODULE, batch_id)
        if batch is None:
            return None
        items: list[dict[str, Any]] = []
        for item in batch.get("items", []):
            latest = store.find("template_verification", item["credential_id"]) if item.get("credential_id") else None
            history = [
                credential_summary(store.find("template_verification", cid))
                for cid in item.get("runs", [])
            ]
            items.append({
                **item,
                "credential": credential_summary(latest),
                "credential_detail": latest,
                "history_credentials": [h for h in history if h],
            })
        return {**batch, "items": items}

    def submit_batch(
        self,
        template_ids: list[int | str],
        *,
        submitted_by: str = "张法务",
        interrupt_after: int | None = None,
        note: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """创建批次并立即逐条处理；interrupt_after 控制处理 N 条后暂停（模拟/安排中断）。"""
        ids: list[int] = []
        for raw in template_ids or []:
            try:
                template_id = int(raw)
            except (TypeError, ValueError):
                return None, f"模板ID非法：{raw!r}"
            if template_id not in ids:
                ids.append(template_id)
        if not ids:
            return None, "请至少选择一份模板提交批量预检"
        missing = [tid for tid in ids if store.find("template", tid) is None]
        if missing:
            return None, f"以下模板不存在：{missing}"

        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            batch_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            items = []
            for seq, template_id in enumerate(ids, start=1):
                tmpl = store.find("template", template_id)
                items.append({
                    "seq": seq,
                    "template_id": template_id,
                    "模板名称": tmpl.get("模板名称", "") if tmpl else "",
                    "status": "待核验",
                    "credential_id": None,
                    "runs": [],
                    "message": "",
                })
            batch = {
                "id": batch_id,
                "status": "进行中",
                "pending": True,
                "abnormal": False,
                "批次编号": f"BAT-{batch_id:04d}",
                "提交人": submitted_by or "法务",
                "模板数量": len(ids),
                "已完成数": 0,
                "批次状态": "进行中",
                "提交时间": now_text(),
                "负责人": submitted_by or "法务",
                "备注说明": note or "法务一次提交多份模板做正文条款推断",
                "template_ids": ids,
                "items": items,
            }
            rows.append(batch)

        processed = 0
        for item in list(self._pending_items(batch_id)):
            if interrupt_after is not None and processed >= interrupt_after:
                break
            self._process_item(batch_id, item["seq"], submitted_by=submitted_by)
            processed += 1

        self._refresh_batch(batch_id, paused=interrupt_after is not None and self._has_pending(batch_id))
        detail = self.get_detail(batch_id)
        message = f"批次 {detail['批次编号']} 已提交，逐条核验结果已持久化"
        if detail["status"] == "已中断":
            message += "；在指定条目后中断，可恢复逐条核验"
        return detail, message

    def resume_batch(
        self, batch_id: int, *, limit: int | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """恢复中断批次：只处理仍处于待核验/异常的条目，已完成条目不重跑。"""
        batch = store.find(self.MODULE, batch_id)
        if batch is None:
            return None, f"核验批次 {batch_id} 不存在"

        self._set_status(batch_id, "进行中")
        pending = self._pending_items(batch_id)
        processed = 0
        for item in pending:
            if limit is not None and processed >= limit:
                break
            self._process_item(batch_id, item["seq"], submitted_by=batch.get("提交人", ""))
            processed += 1

        self._refresh_batch(batch_id)
        detail = self.get_detail(batch_id)
        remaining = sum(1 for it in detail["items"] if it["status"] in ("待核验", "核验异常"))
        message = f"批次 {detail['批次编号']} 恢复完成，本次补核 {processed} 条"
        if remaining:
            message += f"，仍有 {remaining} 条待核验"
        else:
            message += "，全部条目均有核验结果"
        return detail, message

    def reverify_item(
        self, batch_id: int, seq: int, *, submitted_by: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """对单条模板补齐/重新核验：生成新凭据，旧凭据保留且不被改写。"""
        batch = store.find(self.MODULE, batch_id)
        if batch is None:
            return None, f"核验批次 {batch_id} 不存在"
        item = next((it for it in batch.get("items", []) if it.get("seq") == seq), None)
        if item is None:
            return None, f"批次 {batch['批次编号']} 中不存在第 {seq} 条"

        cred, error = TemplateVerificationService().run_item_verification(
            batch_id=batch_id,
            batch_code=batch.get("批次编号", ""),
            seq=seq,
            template_id=int(item["template_id"]),
            submitted_by=submitted_by or batch.get("提交人", ""),
        )
        if cred is None:
            return None, error

        with store.edit(self.MODULE):
            current = store.find(self.MODULE, batch_id)
            target = next(it for it in current["items"] if it.get("seq") == seq)
            target["status"] = cred["status"]
            target["credential_id"] = cred["id"]
            target["runs"] = list(target.get("runs", [])) + [cred["id"]]
            target["message"] = cred["核验结论"]
            self._apply_stats(current)
        detail = self.get_detail(batch_id)
        return detail, f"第 {seq} 条《{cred['模板名称']}》已补齐核验，新凭据 {cred['凭据编号']}（{cred['核验结论']}）"

    # ------------------------------------------------------------
    # 内部编排
    # ------------------------------------------------------------
    def _pending_items(self, batch_id: int) -> list[dict[str, Any]]:
        batch = store.find(self.MODULE, batch_id)
        if batch is None:
            return []
        return [
            dict(item) for item in batch.get("items", [])
            if item.get("status") in ("待核验", "核验异常")
        ]

    def _has_pending(self, batch_id: int) -> bool:
        return bool(self._pending_items(batch_id))

    def _process_item(self, batch_id: int, seq: int, *, submitted_by: str) -> None:
        batch = store.find(self.MODULE, batch_id)
        item = next(it for it in batch["items"] if it["seq"] == seq)
        cred, error = TemplateVerificationService().run_item_verification(
            batch_id=batch_id,
            batch_code=batch.get("批次编号", ""),
            seq=seq,
            template_id=int(item["template_id"]),
            submitted_by=submitted_by,
        )
        with store.edit(self.MODULE):
            current = store.find(self.MODULE, batch_id)
            target = next(it for it in current["items"] if it.get("seq") == seq)
            if cred is None:
                target["status"] = "核验异常"
                target["message"] = error or "核验失败"
            else:
                target["status"] = cred["status"]
                target["credential_id"] = cred["id"]
                target["runs"] = list(target.get("runs", [])) + [cred["id"]]
                target["message"] = cred["核验结论"]
            self._apply_stats(current)

    @staticmethod
    def _apply_stats(batch: dict[str, Any]) -> None:
        terminal = {"核验通过", "核验不通过"}
        batch["已完成数"] = sum(1 for it in batch.get("items", []) if it.get("status") in terminal)
        all_terminal = all(it.get("status") in terminal for it in batch.get("items", []))
        if all_terminal:
            batch["status"] = "已完成"
            batch["批次状态"] = "已完成"
            batch["pending"] = False
            batch["abnormal"] = any(it.get("status") == "核验不通过" for it in batch["items"])
        else:
            batch["status"] = "进行中"
            batch["批次状态"] = "进行中"
            batch["pending"] = True

    def _set_status(self, batch_id: int, status: str) -> None:
        with store.edit(self.MODULE):
            batch = store.find(self.MODULE, batch_id)
            if batch is not None:
                batch["status"] = status
                batch["批次状态"] = status

    def _refresh_batch(self, batch_id: int, *, paused: bool = False) -> None:
        with store.edit(self.MODULE):
            batch = store.find(self.MODULE, batch_id)
            if batch is None:
                return
            if paused:
                batch["status"] = "已中断"
                batch["批次状态"] = "已中断"
                batch["pending"] = True
                return
            self._apply_stats(batch)
