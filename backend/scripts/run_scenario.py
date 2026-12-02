#!/usr/bin/env python3
"""模板核验场景端到端演练（走真实 HTTP 接口）。

执行题述完整操作序列：
  批量提交三份模板（赊销主模板/担保附页/独立服务模板，中断在第 2 条后）
  -> 担保附页负责人更正保证期间（六个月 -> 三年，v1.0 -> v1.1）
  -> 恢复批次补核独立服务模板
  -> 合同登记凭服务模板凭据创建草稿并实际办理核对
  -> 验证无关凭据不能替代、旧冲突凭据被拦截
  -> 补齐主模板核验（新凭据锁定更正后的附页 v1.1）
  -> 凭主模板新凭据重试创建赊销合同草稿并办理核对
  -> 输出实际可用模板与担保条件核对结果。

用法：
  WORKBENCH_DB=runtime/scenario.sqlite3 .venv/bin/uvicorn app.main:app --port 8000 &
  .venv/bin/python scripts/run_scenario.py [BASE_URL]
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from app.seed import GUARANTEE_APPENDIX_BODY_V11  # noqa: E402

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"

failures: list[str] = []
steps = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global steps
    steps += 1
    mark = "✅" if condition else "❌"
    print(f"  {mark} [{steps:02d}] {name}" + (f" — {detail}" if detail else ""))
    if not condition:
        failures.append(f"{name}: {detail}")


def call(method: str, path: str, payload: dict | None = None) -> tuple[int, dict]:
    url = f"{BASE}{path}"
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(body)
        except json.JSONDecodeError:
            return exc.code, {"detail": body}


def section(title: str) -> None:
    print(f"\n=== {title} ===")


def doc_of(cred: dict, template_id: int) -> dict:
    return next(d for d in cred["scope"]["documents"] if d["template_id"] == template_id)


def main() -> int:
    print(f"模板核验场景演练，目标服务：{BASE}")

    # 0) 健康检查
    status, health = call("GET", "/api/health")
    check("后端健康检查", status == 200 and health.get("ok") is True, str(health))

    # 1) 按登记编号定位三份模板
    _, template_page = call("GET", "/api/template?size=200")
    templates = {row["登记编号"]: row for row in template_page["items"]}
    t4 = templates["TEMP-0004"]
    t5 = templates["TEMP-0005"]
    t6 = templates["TEMP-0006"]
    check("三份场景模板已就位", all(k in templates for k in ("TEMP-0004", "TEMP-0005", "TEMP-0006")),
          f"主模板#{t4['id']}、附页#{t5['id']}、服务模板#{t6['id']}")
    id4, id5, id6 = t4["id"], t5["id"], t6["id"]
    check("附页初始保证期间为六个月", "六个月" in t5["正文"], t5["版本号"])

    # 2) 批量提交三份，处理 2 条后中断
    section("步骤1 批量提交三份模板（interrupt_after=2）")
    status, result = call("POST", "/api/verification/batches", {
        "template_ids": [id4, id5, id6],
        "submitted_by": "张法务",
        "interrupt_after": 2,
        "note": "法务一次提交赊销主模板、担保附页、独立服务模板",
    })
    check("批次提交接口返回 ok", status == 200 and result.get("ok"), result.get("message", ""))
    batch = result["entry"]
    batch_id = batch["id"]
    check("批次状态为已中断且第3条待核验", batch["status"] == "已中断", batch["批次编号"])
    _, detail = call("GET", f"/api/verification/batches/{batch_id}")
    items = {it["seq"]: it for it in detail["items"]}
    check("逐条结果已落库（前2条有凭据）",
          items[1]["credential_id"] and items[2]["credential_id"] and items[3]["status"] == "待核验")

    _, c1 = call("GET", f"/api/verification/credentials/{items[1]['credential_id']}")
    _, c2 = call("GET", f"/api/verification/credentials/{items[2]['credential_id']}")
    old_app = doc_of(c1, id5)
    check("主模板旧范围判定为核验不通过（保证期间冲突）",
          c1["核验结论"] == "核验不通过"
          and any(b["code"] == "GUARANTEE_PERIOD_CONFLICT" for b in c1["checks"]["blockers"]),
          c1["凭据编号"])
    check("旧凭据冻结更正前附页 v1.0 / 六个月",
          old_app["version"] == "v1.0" and old_app["guarantee"]["period_months"] == 6,
          f"{old_app['version']} {old_app['guarantee']['period_raw']}")
    check("担保附页单模板核验通过（v1.0 六个月）", c2["核验结论"] == "核验通过", c2["凭据编号"])

    # 3) 担保附页负责人更正保证期间
    section("步骤2 担保附页负责人更正保证期间（v1.0 -> v1.1）")
    status, rev = call("POST", "/api/verification/template-revisions", {
        "template_id": id5,
        "body": GUARANTEE_APPENDIX_BODY_V11,
        "version": "v1.1",
        "owner": "韩担保",
        "note": "更正保证期间为三年，与赊销主模板一致",
        "updated_at": "2026-12-02",
    })
    check("附页正文更正成功", status == 200 and rev.get("ok"), rev.get("message", ""))
    _, t5_now = call("GET", f"/api/template/{id5}")
    check("当前附页版本为 v1.1 且哈希变化",
          t5_now["版本号"] == "v1.1" and t5_now["正文哈希"] != old_app["hash"],
          t5_now["正文哈希"])
    # 旧凭据不被改写
    _, c1_again = call("GET", f"/api/verification/credentials/{c1['id']}")
    old_app_again = doc_of(c1_again, id5)
    check("旧凭据仍链接 v1.0/六个月，未混入更正后内容",
          old_app_again["hash"] == old_app["hash"]
          and old_app_again["guarantee"]["period_months"] == 6)

    # 4) 恢复批次，限补 1 条：独立服务模板
    section("步骤3 恢复批次，补核独立服务模板")
    status, resume = call("POST", f"/api/verification/batches/{batch_id}/resume", {"limit": 1})
    check("恢复补核 1 条返回 ok", status == 200 and resume.get("ok"), resume.get("message", ""))
    _, detail2 = call("GET", f"/api/verification/batches/{batch_id}")
    items2 = {it["seq"]: it for it in detail2["items"]}
    c3_id = items2[3]["credential_id"]
    _, c3 = call("GET", f"/api/verification/credentials/{c3_id}")
    check("独立服务模板凭据核验通过且无担保条款",
          c3["核验结论"] == "核验通过" and c3["scope"]["template_id"] == id6
          and "未约定担保条款" in c3["担保条件"], c3["凭据编号"])
    check("已通过的前两条凭据未被重跑（ID 不变）",
          items2[1]["credential_id"] == c1["id"] and items2[2]["credential_id"] == c2["id"])

    # 5) 合同登记：先用服务模板凭据创建草稿（此时担保附件刚更新，与服务模板无关）
    section("步骤4 合同登记凭服务模板凭据创建草稿并实际办理核对")
    status, draft_resp = call("POST", "/api/verification/contract-drafts", {
        "credential_id": c3["id"],
        "contract_name": "深圳数据服务合同（独立服务模板）",
        "party": "深圳服务科技有限公司",
        "amount": 680000,
        "template_id": id6,
        "operator": "李法务",
    })
    check("服务模板凭据创建草稿成功", status == 200 and draft_resp.get("ok"), draft_resp.get("message", ""))
    service_contract = draft_resp["entry"]
    check("草稿状态为草稿且追溯凭据编号",
          service_contract["status"] == "草稿"
          and service_contract["核验凭据编号"] == c3["凭据编号"]
          and service_contract["办理核对状态"] == "待实际办理核对")

    status, action_resp = call("POST", f"/api/contract/{service_contract['id']}/actions",
                               {"action": "登记合同"})
    check("服务合同实际办理（登记合同）核对通过并确认",
          status == 200 and action_resp.get("ok")
          and action_resp["entry"]["status"] == "已确认"
          and action_resp["entry"]["办理核对状态"] == "核对通过",
          action_resp.get("message", ""))

    # 6) 负向：无关凭据不能替代；旧冲突凭据不能建合同
    section("步骤5 拦截：无关核验结论替代 / 旧冲突凭据")
    status, bad = call("POST", "/api/verification/contract-drafts", {
        "credential_id": c3["id"], "contract_name": "误用服务凭据",
        "party": "华东贸易有限公司", "amount": 5000000, "template_id": id4,
    })
    check("服务凭据用于赊销主模板被拦截（不能互相替代）",
          status == 200 and bad.get("ok") is False and "不能互相替代" in bad.get("message", ""),
          bad.get("message", "")[:120])

    status, old_bad = call("POST", "/api/verification/contract-drafts", {
        "credential_id": c1["id"], "contract_name": "用更正前冲突凭据",
        "party": "华东贸易有限公司", "amount": 5000000, "template_id": id4,
    })
    check("更正前冲突凭据被拦截（高风险担保冲突）",
          old_bad.get("ok") is False and "核验不通过" in old_bad.get("message", ""),
          old_bad.get("message", "")[:120])

    # 7) 补齐主模板核验（针对更正后的附页重新核验）
    section("步骤6 补齐主模板核验（新凭据锁定附页 v1.1）")
    status, rev2 = call("POST", f"/api/verification/batches/{batch_id}/items/1/reverify", {})
    check("主模板单项补验成功", status == 200 and rev2.get("ok"), rev2.get("message", ""))
    _, detail3 = call("GET", f"/api/verification/batches/{batch_id}")
    items3 = {it["seq"]: it for it in detail3["items"]}
    c4_id = items3[1]["credential_id"]
    _, c4 = call("GET", f"/api/verification/credentials/{c4_id}")
    new_app = doc_of(c4, id5)
    master_doc = next(d for d in c4["scope"]["documents"] if d["role"] == "主模板")
    check("主模板新凭据核验通过、无拦截项",
          c4["核验结论"] == "核验通过" and c4["checks"]["blockers"] == [], c4["凭据编号"])
    check("新凭据链接主模板 v1.0 三年(36个月)",
          master_doc["version"] == "v1.0" and master_doc["guarantee"]["period_months"] == 36)
    check("新凭据链接更正后附页 v1.1 三年(36个月)",
          new_app["version"] == "v1.1" and new_app["hash"] == t5_now["正文哈希"]
          and new_app["guarantee"]["period_months"] == 36,
          f"{new_app['version']} {new_app['guarantee']['period_raw']}")
    check("同一运行范围担保条件一致（三年）",
          "三年" in c4["担保条件"] and "冲突" not in c4["担保条件"])

    # 8) 重试创建赊销合同草稿并实际办理核对
    section("步骤7 凭主模板新凭据重试创建赊销合同并办理核对")
    status, master_draft_resp = call("POST", "/api/verification/contract-drafts", {
        "credential_id": c4["id"],
        "contract_name": "华东贸易赊销合同（赊销主模板）",
        "party": "华东贸易有限公司",
        "amount": 5000000,
        "template_id": id4,
        "operator": "张法务",
    })
    check("主模板凭据创建草稿成功（重试）",
          status == 200 and master_draft_resp.get("ok"), master_draft_resp.get("message", ""))
    master_contract = master_draft_resp["entry"]
    scope_versions = {
        (d["template_id"], d["version"])
        for d in master_contract["核验范围快照"]["documents"]
    }
    check("合同追溯范围 = 主模板 v1.0 + 附页 v1.1",
          (id4, "v1.0") in scope_versions and (id5, "v1.1") in scope_versions,
          str(sorted(scope_versions)))
    check("合同担保条件为更正后的三年且不含六个月",
          "三年" in master_contract["担保条件"] and "六个月" not in master_contract["担保条件"],
          master_contract["担保条件"][:160])

    status, master_action = call("POST", f"/api/contract/{master_contract['id']}/actions",
                                 {"action": "登记合同"})
    check("赊销合同实际办理核对通过并确认",
          status == 200 and master_action.get("ok")
          and master_action["entry"]["status"] == "已确认"
          and master_action["entry"]["办理核对状态"] == "核对通过",
          master_action.get("message", ""))

    # 9) 汇总：实际可用模板与担保条件
    section("核对结果：实际可用模板与担保条件")
    print(f"  · 独立服务模板 TEMP-0006 v1.0 -> 凭据 {c3['凭据编号']} 核验通过；"
          f"合同「{service_contract['合同名称']}」#{service_contract['id']} 已确认")
    print(f"  · 赊销主模板 TEMP-0004 v1.0 -> 凭据 {c4['凭据编号']} 核验通过；"
          f"引用担保附页 TEMP-0005 v1.1（韩担保更正后，保证期间三年/36个月）")
    print(f"  · 历史凭据 {c1['凭据编号']} 保留更正前判定（附页 v1.0 六个月冲突，核验不通过），"
          f"未与新结论混写")
    print(f"  · 赊销合同「{master_contract['合同名称']}」#{master_contract['id']} 已确认，"
          f"追溯范围：{master_contract['核验范围']}")
    print(f"  · 担保条件核对：{master_contract['担保条件']}")

    print(f"\n演练完成：{steps} 项检查，失败 {len(failures)} 项。")
    if failures:
        print("\n失败项：")
        for item in failures:
            print(f"  - {item}")
        return 1
    print("全部检查通过 ✅")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
