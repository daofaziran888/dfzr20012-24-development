"""模板核验凭据接口：批量提交、中断恢复、单项补验、正文版本更正、凭据消费建草稿。

路由前缀 /api/verification 与通用资源路由 /api/{module} 区分，
并在路由汇总中先于 resource 注册，避免被动态模块路径抢先匹配。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.schemas import ActionResult
from app.services.contract import ContractService
from app.services.template import TemplateService
from app.services.template_verification import (
    TemplateVerificationService,
    VerificationBatchService,
)

router = APIRouter(prefix="/api/verification", tags=["模板核验凭据"])

credential_service = TemplateVerificationService()
batch_service = VerificationBatchService()
template_service = TemplateService()
contract_service = ContractService()


class BatchSubmitRequest(BaseModel):
    template_ids: list[int]
    submitted_by: str = "张法务"
    # 处理满 N 条后暂停（用于批处理中断/分批推进）；不传则一次处理完。
    interrupt_after: int | None = None
    note: str | None = None


class ResumeRequest(BaseModel):
    limit: int | None = None


class ReverifyRequest(BaseModel):
    submitted_by: str | None = None


class TemplateRevisionRequest(BaseModel):
    template_id: int
    body: str
    version: str | None = None
    owner: str | None = None
    note: str | None = None
    updated_at: str | None = None


class CredentialDraftRequest(BaseModel):
    credential_id: int
    contract_name: str
    party: str
    amount: float = 0
    template_id: int | None = None
    operator: str | None = None


@router.post("/batches", response_model=ActionResult)
def submit_batch(request: BatchSubmitRequest) -> ActionResult:
    batch, message = batch_service.submit_batch(
        request.template_ids,
        submitted_by=request.submitted_by or "法务",
        interrupt_after=request.interrupt_after,
        note=request.note or "",
    )
    if batch is None:
        return ActionResult(ok=False, message=message)
    return ActionResult(ok=True, message=message, entry=batch)


@router.get("/batches")
def list_batches() -> dict[str, Any]:
    items = batch_service.list_batches()
    return {"items": items, "total": len(items)}


@router.get("/batches/{batch_id}")
def get_batch(batch_id: int) -> dict[str, Any]:
    detail = batch_service.get_detail(batch_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"核验批次 {batch_id} 不存在")
    return detail


@router.post("/batches/{batch_id}/resume", response_model=ActionResult)
def resume_batch(batch_id: int, request: ResumeRequest) -> ActionResult:
    detail, message = batch_service.resume_batch(batch_id, limit=request.limit)
    if detail is None:
        return ActionResult(ok=False, message=message)
    return ActionResult(ok=True, message=message, entry=detail)


@router.post("/batches/{batch_id}/items/{seq}/reverify", response_model=ActionResult)
def reverify_item(batch_id: int, seq: int, request: ReverifyRequest) -> ActionResult:
    detail, message = batch_service.reverify_item(
        batch_id, seq, submitted_by=request.submitted_by
    )
    if detail is None:
        return ActionResult(ok=False, message=message)
    return ActionResult(ok=True, message=message, entry=detail)


@router.get("/credentials/{credential_id}")
def get_credential(credential_id: int) -> dict[str, Any]:
    credential = credential_service.get_entry(credential_id)
    if credential is None:
        raise HTTPException(status_code=404, detail=f"核验凭据 {credential_id} 不存在")
    return credential


@router.post("/template-revisions", response_model=ActionResult)
def revise_template_body(request: TemplateRevisionRequest) -> ActionResult:
    template, message = template_service.revise_body(
        request.template_id,
        request.body,
        version=request.version,
        owner=request.owner,
        note=request.note,
        updated_at=request.updated_at,
    )
    if template is None:
        return ActionResult(ok=False, message=message)
    return ActionResult(ok=True, message=message, entry=template)


@router.post("/contract-drafts", response_model=ActionResult)
def create_contract_draft(request: CredentialDraftRequest) -> ActionResult:
    draft, message = contract_service.create_draft_from_credential(
        credential_id=request.credential_id,
        contract_name=request.contract_name,
        party=request.party,
        amount=request.amount,
        template_id=request.template_id,
        operator=request.operator,
    )
    if draft is None:
        return ActionResult(ok=False, message=message)
    return ActionResult(
        ok=True,
        message=f"已凭核验凭据生成合同草稿「{draft.get('合同名称')}」",
        entry=draft,
    )


@router.post("/contracts/{contract_id}/scope-check", response_model=ActionResult)
def check_contract_scope(contract_id: int) -> ActionResult:
    result, message = contract_service.check_contract_scope(contract_id)
    if result is None:
        return ActionResult(ok=False, message=message)
    return ActionResult(ok=bool(result.get("ok")), message=message or result.get("message", ""), entry=result)
