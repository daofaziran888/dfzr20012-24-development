"""合同登记领域服务：支持基于模板创建、消费模板核验凭据、与条款扫描和版本比对联动。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ContractService(BaseModuleService):
    MODULE = "contract"
    ENTITY = "合同"
    OPERATION_TERM = "登记合同"
    LIST_FIELDS = ["合同名称", "签约主体", "合同金额", "签署日期", "登记编号", "负责人", "生效版本", "备注说明", "基于模板"]
    REQUIRED_FIELDS = ["合同名称", "签约主体", "合同金额"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"登记合同": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super()._create_entry(values)
        if entry is None:
            return None, missing

        # 如果指定了模板ID，从模板复制字段
        template_id = values.get("基于模板")
        if template_id:
            template_rows = store.rows("template")
            for tmpl in template_rows:
                if str(tmpl.get("id")) == str(template_id):
                    entry["模板名称"] = tmpl.get("模板名称", "")
                    entry["备注说明"] = f"基于模板「{tmpl.get('模板名称', '')}」创建"
                    break

        # 基于模板的合同标记为已确认（旧链路保持原有行为）
        if template_id and not values.get("凭核验凭据"):
            entry["status"] = "已确认"
            entry["pending"] = False

        return entry, []

    def create_from_template(self, template_id: int, contract_name: str, party: str, amount: float) -> dict[str, Any] | None:
        """从模板创建合同（旧链路）。"""
        from app.store import store

        tmpl = store.find("template", template_id)
        if tmpl is None:
            return None
        values = {
            "合同名称": contract_name,
            "签约主体": party,
            "合同金额": amount,
            "基于模板": str(template_id),
        }
        entry_result, missing = self.create_entry(values)
        if entry_result is None:
            return None
        return entry_result

    # ------------------------------------------------------------
    # 模板核验凭据消费：凭据 -> 合同草稿，范围可追溯、办理时复核
    # ------------------------------------------------------------
    def create_draft_from_credential(
        self,
        *,
        credential_id: int,
        contract_name: str,
        party: str,
        amount: float,
        template_id: int | str | None = None,
        operator: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """凭模板核验凭据生成合同草稿。

        守卫不通过时返回 (None, 原因)：无凭据/凭据不通过/凭据与模板不匹配/
        引用缺失/核验后版本漂移都会被拦住；两份无关凭据不能替代。
        """
        from app.services.template_verification import evaluate_credential

        credential = store.find("template_verification", credential_id)
        if credential is None:
            return None, f"核验凭据 #{credential_id} 不存在，请先提交模板批量预检"

        check = evaluate_credential(credential, expected_template_id=template_id)
        if not check["ok"]:
            return None, "；".join(blocker["message"] for blocker in check["blockers"])

        scope = credential.get("scope") or {}
        bound_template_id = scope.get("template_id")
        values = {
            "合同名称": contract_name,
            "签约主体": party,
            "合同金额": amount,
        }
        with store.edit(self.MODULE):
            # 直接走基类建草稿，避免旧链路"基于模板即已确认"的自动流转
            entry, missing = BaseModuleService._create_entry(self, values)
            if entry is None:
                return None, f"缺少必填字段：{'、'.join(missing)}"

            documents = scope.get("documents") or []
            entry["基于模板"] = str(bound_template_id)
            entry["模板名称"] = scope.get("template_name") or credential.get("模板名称", "")
            entry["核验凭据ID"] = credential["id"]
            entry["核验凭据编号"] = credential.get("凭据编号", "")
            entry["核验结论"] = credential.get("核验结论", "")
            entry["核验范围"] = check["scope_text"]
            entry["核验范围快照"] = {
                "credential_id": credential["id"],
                "credential_code": credential.get("凭据编号", ""),
                "batch_id": credential.get("batch_id"),
                "batch_item_seq": credential.get("batch_item_seq"),
                "documents": [
                    {
                        "role": doc.get("role"),
                        "template_id": doc.get("template_id"),
                        "name": doc.get("name"),
                        "version": doc.get("version"),
                        "hash": doc.get("hash"),
                        "guarantee": doc.get("guarantee"),
                    }
                    for doc in documents
                ],
            }
            entry["担保条件"] = credential.get("担保条件", "")
            entry["办理核对状态"] = "待实际办理核对"
            entry["负责人"] = operator or credential.get("负责人", "")
            entry["备注说明"] = (
                f"凭模板核验凭据 {credential.get('凭据编号')} 生成草稿；"
                f"正在使用的核验范围已冻结（{check['scope_text']}），实际办理登记时复核"
            )
            entry["status"] = "草稿"
            entry["pending"] = True
            entry["abnormal"] = False
            return entry, ""

    def check_contract_scope(self, contract_id: int) -> tuple[dict[str, Any] | None, str]:
        """实际办理前核对合同正在使用的核验范围。

        无凭据的普通合同按旧流程放行；有凭据的合同必须通过完整守卫。
        """
        from app.services.template_verification import evaluate_credential

        contract = store.find(self.MODULE, contract_id)
        if contract is None:
            return None, f"合同 {contract_id} 不存在"

        credential_id = contract.get("核验凭据ID")
        if not credential_id:
            return {
                "ok": True, "checked": False,
                "message": "该合同未关联模板核验凭据，按普通登记流程办理",
                "blockers": [],
            }, ""

        credential = store.find("template_verification", credential_id)
        check = evaluate_credential(
            credential,
            expected_template_id=contract.get("基于模板"),
        )
        if check["ok"]:
            guarantee = contract.get("担保条件", "")
            return {
                "ok": True,
                "checked": True,
                "credential_code": check.get("credential_code"),
                "scope_text": check["scope_text"],
                "guarantee_conditions": guarantee,
                "message": f"核验范围核对通过：{check['scope_text']}；担保条件：{guarantee}",
                "blockers": [],
            }, ""
        message = "；".join(blocker["message"] for blocker in check["blockers"])
        return {
            "ok": False,
            "checked": True,
            "credential_code": check.get("credential_code"),
            "scope_text": check["scope_text"],
            "blockers": check["blockers"],
            "message": message,
        }, message

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        # 实际办理（登记合同）时核对正在使用的核验范围；不通过则拦截流转。
        if action == "登记合同":
            existing = store.find(self.MODULE, entry_id)
            if existing is not None and existing.get("核验凭据ID"):
                result, problem = self.check_contract_scope(entry_id)
                if result is None or not result.get("ok"):
                    return None, f"实际办理核对拦截：{problem}"

        updated, message = super()._run_action(entry_id, action)
        if updated is not None and action == "登记合同" and updated.get("核验凭据ID"):
            updated["办理核对状态"] = "核对通过"
            updated["实际办理时间"] = datetime.now().strftime("%Y-%m-%d %H:%M")
            note = str(updated.get("备注说明", ""))
            trace = "实际办理时已核对核验范围版本与担保条件一致"
            if trace not in note:
                updated["备注说明"] = f"{note}；{trace}" if note else trace
        return updated, message

    # 与 compare 联动：返回当前合同的版本信息供比对
    def get_contract_versions(self) -> list[dict[str, Any]]:
        """返回所有已确认合同的版本列表，供版本比对模块使用。"""
        rows = store.rows(self.MODULE)
        return [
            {"id": row["id"], "name": row.get("合同名称", ""), "party": row.get("签约主体", ""),
             "version": row.get("生效版本", ""), "date": row.get("签署日期", "")}
            for row in rows if row.get("status") == "已确认"
        ]
