"""模板核验凭据 + 批量预检 + 合同登记消费 端到端业务测试。

覆盖任务场景：
* 同一批三份模板：赊销主模板（引用担保附页）、担保附页（负责人更正保证期间）、
  独立服务模板；
* 每份凭据冻结实际推断的主模板/引用附件版本，更正前后判断不混；
* 批处理中断后恢复逐条结果，已通过且引用不变的条目不丢失、不重批；
* 建合同前拦截高风险担保冲突与引用缺失，无关凭据不能替代；
* 合同草稿追溯核验范围，实际办理（登记合同）时再次核对版本与担保条件。
"""
from __future__ import annotations

import os

import pytest

os.environ["WORKBENCH_DB"] = "runtime/test_workbench.sqlite3"

pytestmark = pytest.mark.usefixtures("clean_db")


def _v11_body() -> str:
    from app.seed import GUARANTEE_APPENDIX_BODY_V11
    return GUARANTEE_APPENDIX_BODY_V11


# ============================================================
# 单元：担保条款结构化推断
# ============================================================
def test_guarantee_extraction_versions():
    from app.seed import GUARANTEE_APPENDIX_BODY_V1, CREDIT_MASTER_BODY_V1
    from app.services.template_inference import extract_guarantee

    old_appendix = extract_guarantee(GUARANTEE_APPENDIX_BODY_V1)
    assert old_appendix["mode"] == "连带责任保证"
    assert old_appendix["period_raw"] == "六个月"
    assert old_appendix["period_months"] == 6

    master = extract_guarantee(CREDIT_MASTER_BODY_V1)
    assert master["period_raw"] == "三年"
    assert master["period_months"] == 36

    corrected = extract_guarantee(_v11_body())
    assert corrected["period_raw"] == "三年"
    assert corrected["period_months"] == 36


# ============================================================
# 主场景：批量提交 -> 中断 -> 附件更正 -> 服务模板草稿 -> 补齐主模板 -> 重试建合同
# ============================================================
def test_canonical_batch_scenario_with_version_pinning():
    from app.services.contract import ContractService
    from app.services.template import TemplateService
    from app.services.template_verification import (
        TemplateVerificationService,
        VerificationBatchService,
        evaluate_credential,
    )
    from app.store import store

    batch_svc = VerificationBatchService()
    cred_svc = TemplateVerificationService()
    template_svc = TemplateService()
    contract_svc = ContractService()

    # 三份模板种子就位，且初始附页保证期间为六个月
    master_tpl = store.find("template", 4)
    appendix_tpl = store.find("template", 5)
    service_tpl = store.find("template", 6)
    assert master_tpl["登记编号"] == "TEMP-0004"
    assert appendix_tpl["负责人"] == "韩担保"
    assert service_tpl["登记编号"] == "TEMP-0006"
    assert "六个月" in appendix_tpl["正文"]

    # 1) 法务一次批量提交三份；处理完前两条后中断（主模板先核验，撞上附页旧版冲突）
    batch, message = batch_svc.submit_batch(
        [4, 5, 6], submitted_by="张法务", interrupt_after=2,
    )
    assert batch is not None, message
    assert batch["status"] == "已中断"
    detail = batch_svc.get_detail(batch["id"])
    items = {item["seq"]: item for item in detail["items"]}
    assert [items[s]["template_id"] for s in (1, 2, 3)] == [4, 5, 6]
    assert items[3]["status"] == "待核验"

    cred_master_old = cred_svc.get_entry(items[1]["credential_id"])
    cred_appendix_v1 = cred_svc.get_entry(items[2]["credential_id"])
    assert cred_master_old["核验结论"] == "核验不通过"
    codes = {b["code"] for b in cred_master_old["checks"]["blockers"]}
    assert "GUARANTEE_PERIOD_CONFLICT" in codes

    # 旧凭据冻结更正前的附页版本与六个月判断，不被后续更正改写
    old_appendix_doc = next(
        d for d in cred_master_old["scope"]["documents"] if d["template_id"] == 5
    )
    assert old_appendix_doc["version"] == "v1.0"
    assert old_appendix_doc["hash"] == appendix_tpl["正文哈希"]
    assert old_appendix_doc["guarantee"]["period_months"] == 6
    assert "六个月" in old_appendix_doc["body"]
    assert cred_appendix_v1["status"] == "核验通过"

    # 2) 预检中担保附页负责人更正保证期间：六个月 -> 三年，生成 v1.1
    revised, rev_msg = template_svc.revise_body(
        5, _v11_body(), version="v1.1", owner="韩担保",
        note="更正保证期间为三年，与赊销主模板一致", updated_at="2026-12-02",
    )
    assert revised is not None, rev_msg
    assert revised["版本号"] == "v1.1"
    assert revised["正文哈希"] != old_appendix_doc["hash"]
    assert len(revised["版本历史"]) == 1

    # 旧凭据及其冻结快照保持原样
    cred_master_old_reloaded = cred_svc.get_entry(cred_master_old["id"])
    old_doc_reloaded = next(
        d for d in cred_master_old_reloaded["scope"]["documents"] if d["template_id"] == 5
    )
    assert old_doc_reloaded["hash"] == old_appendix_doc["hash"]
    assert old_doc_reloaded["guarantee"]["period_months"] == 6

    # 3) 恢复批次但本次只补一条：独立服务模板完成核验
    resumed, resume_msg = batch_svc.resume_batch(batch["id"], limit=1)
    assert resumed is not None, resume_msg
    items = {item["seq"]: item for item in resumed["items"]}
    assert items[3]["status"] == "核验通过"
    cred_service = cred_svc.get_entry(items[3]["credential_id"])
    assert cred_service["scope"]["template_id"] == 6
    assert cred_service["status"] == "核验通过"
    assert "未约定担保条款" in cred_service["担保条件"]

    # 已完成的前两条结果与凭据不丢失、不重新批准
    assert items[1]["credential_id"] == cred_master_old["id"]
    assert items[2]["credential_id"] == cred_appendix_v1["id"]
    credential_count = len(store.rows("template_verification"))
    # 再次恢复（无待处理条目）不得产生新凭据
    batch_svc.resume_batch(batch["id"])
    assert len(store.rows("template_verification")) == credential_count
    assert {c["id"] for c in store.rows("template_verification")} == {
        cred_master_old["id"], cred_appendix_v1["id"], cred_service["id"],
    }

    # 4) 担保附件更新期间，去合同登记用独立服务模板的凭据创建草稿
    service_draft, err = contract_svc.create_draft_from_credential(
        credential_id=cred_service["id"],
        contract_name="某科技公司独立技术服务合同",
        party="深圳服务科技有限公司",
        amount=680000,
        template_id=6,
        operator="李法务",
    )
    assert service_draft is not None, err
    assert service_draft["status"] == "草稿"
    assert service_draft["核验凭据编号"] == cred_service["凭据编号"]
    assert service_draft["核验范围快照"]["documents"][0]["template_id"] == 6
    # 实际办理时核对范围：服务模板版本未变，核对通过并流转为已确认
    scope_result, scope_msg = contract_svc.check_contract_scope(service_draft["id"])
    assert scope_result["ok"] is True, scope_msg
    service_contract, confirm_msg = contract_svc.run_action(service_draft["id"], "登记合同")
    assert service_contract is not None, confirm_msg
    assert service_contract["status"] == "已确认"
    assert service_contract["办理核对状态"] == "核对通过"

    # 5) 两份互不相关的核验结论不能替代；不通过的旧冲突凭据也不能建合同
    wrong_draft, wrong_msg = contract_svc.create_draft_from_credential(
        credential_id=cred_service["id"],
        contract_name="误用服务凭据建赊销合同", party="华东贸易有限公司",
        amount=5000000, template_id=4,
    )
    assert wrong_draft is None
    assert "不能互相替代" in wrong_msg
    mismatch = evaluate_credential(cred_service, expected_template_id=4)
    assert mismatch["ok"] is False
    assert any(b["code"] == "SCOPE_MISMATCH" for b in mismatch["blockers"])

    old_draft, old_msg = contract_svc.create_draft_from_credential(
        credential_id=cred_master_old["id"],
        contract_name="用旧冲突凭据建赊销合同", party="华东贸易有限公司",
        amount=5000000, template_id=4,
    )
    assert old_draft is None
    assert "核验不通过" in old_msg and "保证期间" in old_msg

    # 6) 补齐主模板核验：针对更正后的附页重新推断，生成新凭据
    re_detail, re_msg = batch_svc.reverify_item(batch["id"], 1)
    assert re_detail is not None, re_msg
    items = {item["seq"]: item for item in re_detail["items"]}
    cred_master_new = cred_svc.get_entry(items[1]["credential_id"])
    assert cred_master_new["id"] != cred_master_old["id"]
    assert cred_master_new["status"] == "核验通过"
    assert cred_master_new["checks"]["blockers"] == []

    new_appendix_doc = next(
        d for d in cred_master_new["scope"]["documents"] if d["template_id"] == 5
    )
    master_doc = next(
        d for d in cred_master_new["scope"]["documents"] if d["role"] == "主模板"
    )
    assert master_doc["version"] == "v1.0" and master_doc["guarantee"]["period_months"] == 36
    assert new_appendix_doc["version"] == "v1.1"
    assert new_appendix_doc["hash"] == revised["正文哈希"]
    assert new_appendix_doc["guarantee"]["period_raw"] == "三年"
    assert new_appendix_doc["guarantee"]["period_months"] == 36
    assert "三年" in cred_master_new["担保条件"]
    assert "六个月" not in cred_master_new["担保条件"].split("；各文件")[0]
    # 批次所有条目均有终态结果
    assert re_detail["status"] == "已完成"
    assert len(items[1]["runs"]) == 2  # 旧凭据与新凭据都保留在条目运行链上

    # 7) 用补齐后的主模板凭据重试创建赊销合同草稿，并实际办理核对
    master_draft, err2 = contract_svc.create_draft_from_credential(
        credential_id=cred_master_new["id"],
        contract_name="华东贸易赊销合同（主模板）",
        party="华东贸易有限公司",
        amount=5_000_000,
        template_id=4,
        operator="张法务",
    )
    assert master_draft is not None, err2
    assert master_draft["status"] == "草稿"
    assert master_draft["核验凭据编号"] == cred_master_new["凭据编号"]
    assert "三年" in master_draft["担保条件"]
    assert "六个月" not in master_draft["担保条件"]
    scope_versions = {
        (doc["template_id"], doc["version"])
        for doc in master_draft["核验范围快照"]["documents"]
    }
    assert (4, "v1.0") in scope_versions
    assert (5, "v1.1") in scope_versions

    check2, msg2 = contract_svc.check_contract_scope(master_draft["id"])
    assert check2["ok"] is True, msg2
    master_contract, confirm2 = contract_svc.run_action(master_draft["id"], "登记合同")
    assert master_contract is not None, confirm2
    assert master_contract["status"] == "已确认"
    assert master_contract["办理核对状态"] == "核对通过"
    assert "核对核验范围版本与担保条件一致" in master_contract["备注说明"]

    # 8) 实际办理之后附件再更新为 v1.2，再次办理核对必须拦住版本漂移
    template_svc.revise_body(
        5, _v11_body().replace("三年", "两年"), version="v1.2",
        owner="韩担保", note="再次调整保证期间", updated_at="2026-12-03",
    )
    blocked_contract, block_msg = contract_svc.run_action(master_draft["id"], "登记合同")
    assert blocked_contract is None
    assert "更新为 v1.2" in block_msg
    assert "重新核验" in block_msg


# ============================================================
# 引用缺失：核验不通过且凭据不能建合同
# ============================================================
def test_missing_reference_blocks_verification_and_draft():
    from app.services.contract import ContractService
    from app.services.template import TemplateService
    from app.services.template_verification import VerificationBatchService

    template_svc = TemplateService()
    dangling, missing = template_svc.create_entry({
        "模板名称": "缺担保附页的赊销模板",
        "合同类型": "赊销",
        "版本号": "v0.9",
        "正文": "第一条 担保安排\n1.1 保证方式为连带责任保证，保证期间为主债务履行期届满之日起一年。",
        "引用附件": [{"ref_id": 9999, "名称": "已归档的担保附页"}],
    })
    assert dangling is not None, missing

    batch, msg = VerificationBatchService().submit_batch([dangling["id"]], submitted_by="张法务")
    assert batch is not None, msg
    detail = VerificationBatchService().get_detail(batch["id"])
    cred = detail["items"][0]["credential_detail"]
    assert cred["status"] == "核验不通过"
    assert any(b["code"] == "MISSING_REFERENCE" for b in cred["checks"]["blockers"])

    draft, err = ContractService().create_draft_from_credential(
        credential_id=cred["id"],
        contract_name="不应成立的赊销合同",
        party="某买方",
        amount=100000,
        template_id=dangling["id"],
    )
    assert draft is None
    assert "引用缺失" in err


# ============================================================
# 中断恢复的持久性：新服务实例/新 Store 仍能读到逐条结果
# ============================================================
def test_interrupted_batch_results_are_durable_and_resumable():
    from app.services.template_verification import VerificationBatchService
    from app.store import Store, store as global_store

    batch_svc = VerificationBatchService()
    batch, _ = batch_svc.submit_batch([4, 5, 6], submitted_by="张法务", interrupt_after=1)
    detail = batch_svc.get_detail(batch["id"])
    first_credential_id = detail["items"][0]["credential_id"]
    assert first_credential_id  # 第一条结果已逐条落库
    assert detail["items"][1]["status"] == "待核验"

    # 用全新 Store 实例打开同一 SQLite 文件，模拟进程重启后恢复
    reopened = Store()
    assert reopened.find("verification_batch", batch["id"]) is not None
    assert reopened.find("template_verification", first_credential_id) is not None

    resumed, msg = batch_svc.resume_batch(batch["id"])
    assert resumed["status"] == "已完成"
    assert all(it["credential_id"] for it in resumed["items"])
    # 首条结果保持同一凭据，未被重新批准
    assert resumed["items"][0]["credential_id"] == first_credential_id
    # 全局 store 与新 Store 看到的凭据总数一致（3 条，每条模板一次）
    assert len(global_store.rows("template_verification")) == 3
    assert len(reopened.rows("template_verification")) == 3
