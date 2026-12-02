"""模板管理领域服务：提供模板启用、版本管理、正文版本更正和基于模板创建合同的支持。"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.services.base import BaseModuleService
from app.store import store
from app.textutil import content_hash


class TemplateService(BaseModuleService):
    MODULE = "template"
    ENTITY = "模板"
    OPERATION_TERM = "启用模板"
    LIST_FIELDS = ["模板名称", "合同类型", "版本号", "更新日期", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["模板名称", "合同类型", "版本号"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"启用模板": "已确认", "确认启用": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # 模板正文与引用关系不属于通用列表字段，但需要随登记持久化。
    CONTENT_FIELDS = ["正文", "正文哈希", "引用附件", "版本历史"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super()._create_entry(values)
        if entry is None:
            return None, missing
        for field in self.CONTENT_FIELDS:
            if field in values and values.get(field) is not None:
                entry[field] = values.get(field)
        if values.get("正文"):
            entry["正文哈希"] = content_hash(str(values["正文"]))
        entry.setdefault("引用附件", [])
        entry.setdefault("版本历史", [])
        return entry, []

    def get_active_templates(self) -> list[dict[str, Any]]:
        """获取所有已启用的有效模板（状态为已确认且非异常）。"""
        rows = store.rows(self.MODULE)
        return [
            row for row in rows
            if row.get("status") == "已确认" and not row.get("abnormal")
        ]

    def get_template_by_type(self, contract_type: str) -> list[dict[str, Any]]:
        """根据合同类型获取模板。"""
        rows = store.rows(self.MODULE)
        return [
            row for row in rows
            if contract_type in str(row.get("合同类型", ""))
            and row.get("status") == "已确认"
        ]

    def revise_body(
        self,
        template_id: int,
        body: str,
        *,
        version: str | None = None,
        owner: str | None = None,
        note: str | None = None,
        updated_at: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """更正模板正文并生成新版本；旧正文进入版本历史，核验凭据仍链接旧版本指纹。"""
        body = body or ""
        if not body.strip():
            return None, "模板正文不能为空"
        with store.edit(self.MODULE):
            tmpl = store.find(self.MODULE, template_id)
            if tmpl is None:
                return None, f"模板 {template_id} 不存在"

            history = list(tmpl.get("版本历史") or [])
            history.append({
                "version": tmpl.get("版本号", ""),
                "hash": tmpl.get("正文哈希") or content_hash(tmpl.get("正文", "")),
                "body": tmpl.get("正文", ""),
                "updated_at": tmpl.get("更新日期", ""),
                "owner": tmpl.get("负责人", ""),
                "note": "更正前版本快照",
            })
            tmpl["版本历史"] = history
            tmpl["正文"] = body
            tmpl["正文哈希"] = content_hash(body)
            if version:
                tmpl["版本号"] = version
                tmpl["生效版本"] = version
            tmpl["更新日期"] = updated_at or date.today().isoformat()
            if owner:
                tmpl["负责人"] = owner
            if note:
                tmpl["备注说明"] = note
            return tmpl, f"模板「{tmpl.get('模板名称')}」正文已更正为 {tmpl.get('版本号')}"

    def get_version_snapshot(self, template_id: int) -> dict[str, Any] | None:
        """返回模板当前版本的正文快照（供核验范围冻结）。"""
        tmpl = store.find(self.MODULE, template_id)
        if tmpl is None:
            return None
        return {
            "template_id": int(tmpl["id"]),
            "name": tmpl.get("模板名称", ""),
            "version": tmpl.get("版本号", ""),
            "body": tmpl.get("正文", "") or "",
            "hash": tmpl.get("正文哈希") or content_hash(tmpl.get("正文", "")),
        }

    def create_contract_from_template(
        self, template_id: int, contract_name: str, party: str, amount: float
    ) -> dict[str, Any] | None:
        """基于模板创建合同实例（旧链路，保持既有行为）。"""
        from app.services.contract import ContractService

        tmpl = store.find(self.MODULE, template_id)
        if tmpl is None or tmpl.get("status") != "已确认":
            return None

        contract_svc = ContractService()
        return contract_svc.create_from_template(template_id, contract_name, party, amount)
