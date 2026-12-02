"""模板正文条款推断。

在既有本地规则引擎（app.services.rule_engine）之上做三件事：

1. 把模板正文拆成条款并推断条款类型；
2. 结构化抽取担保条款（保证方式、保证期间、担保范围）；
3. 对"主模板 + 其引用附件"的完整核验范围做引用缺失与高风险担保冲突核对。

所有推断结果都携带文档版本与正文哈希，凭据据此冻结实际推断的版本，
更正前/更正后的判断永远不会互相覆盖。
"""
from __future__ import annotations

import re
from typing import Any

from app.services.rule_engine import calculate_overall_risk, scan_clause
from app.textutil import content_hash, parse_duration

# 条款类型推断关键词（顺序即优先级）
CLAUSE_TYPE_KEYWORDS: list[tuple[str, list[str]]] = [
    ("担保条款", ["保证期间", "保证方式", "连带责任保证", "一般保证", "担保", "保证", "抵押", "质押"]),
    ("违约责任", ["违约金", "逾期利息", "违约", "赔偿损失", "罚则"]),
    ("付款条款", ["付款", "支付", "价款", "费用", "结算", "账期", "货款"]),
    ("知识产权", ["知识产权", "著作权", "专利权", "技术成果", "归属"]),
    ("保密条款", ["保密", "商业秘密", "机密"]),
    ("验收交付", ["验收", "交付", "质保", "服务标准"]),
    ("争议解决", ["争议", "管辖", "仲裁", "诉讼"]),
    ("期限条款", ["服务期限", "合同期限", "有效期", "期限", "到期"]),
    ("解除终止", ["解除", "终止"]),
]

_PERIOD_CLAUSE_RE = re.compile(r"保证期间[^\n。；;]{0,45}")
_MODE_RE = re.compile(r"(连带责任保证|连带保证|一般保证|连带责任担保|一般担保)")
_SCOPE_RE = re.compile(r"担保范围(?:包括|为|是|：|:)?\s*([^。；;\n]{2,80})")
_ARTICLE_SPLIT_RE = re.compile(r"(?=第[一二三四五六七八九十百0-9]+条)")
_ARTICLE_TITLE_RE = re.compile(r"(第[一二三四五六七八九十百0-9]+条[^\n]*)")


def split_clauses(body: str) -> list[dict[str, str]]:
    """按"第X条"切分条款；条下编号项随条归属，前言单独成块。"""
    clauses: list[dict[str, str]] = []
    for chunk in _ARTICLE_SPLIT_RE.split(body or ""):
        text = chunk.strip()
        if not text:
            continue
        title_match = _ARTICLE_TITLE_RE.search(text)
        title = title_match.group(1).strip() if title_match else text[:24]
        clauses.append({"title": title, "content": text})
    return clauses


def infer_clause_types(content: str) -> list[str]:
    types: list[str] = []
    for clause_type, keywords in CLAUSE_TYPE_KEYWORDS:
        if any(keyword in content for keyword in keywords):
            types.append(clause_type)
    return types


def extract_guarantee(body: str) -> dict[str, Any] | None:
    """抽取担保条款的结构化条件；正文没有担保安排时返回 None。"""
    if not any(keyword in body for keyword in ("担保", "保证", "抵押", "质押")):
        return None

    mode_match = _MODE_RE.search(body)

    # 正文中可能出现多处"保证期间"（条款标题、正文、更正说明）。
    # 遍历所有候选片段，优先采用第一个能解析出明确时长的约定条款，
    # 避免把行尾标题或"负责人更正保证期间）"这类文字误判为期间。
    period: dict[str, Any] | None = None
    period_clause_text = ""
    fallback_clause = ""
    for clause_match in _PERIOD_CLAUSE_RE.finditer(body or ""):
        clause = clause_match.group(0).strip()
        parsed = parse_duration(clause)
        if parsed is not None:
            period = parsed
            period_clause_text = clause
            break
        if not fallback_clause:
            fallback_clause = clause
    if period is None and fallback_clause:
        # 出现"保证期间"但解析不出时长，保留原文供人工核对
        period = {"value": None, "unit": "", "period_months": None,
                  "period_days": None, "raw": fallback_clause}
        period_clause_text = fallback_clause

    scope_match = _SCOPE_RE.search(body)

    return {
        "mode": mode_match.group(1) if mode_match else "",
        "period_clause": period_clause_text,
        "period_raw": period["raw"] if period else "",
        "period_months": period["period_months"] if period else None,
        "period_days": period["period_days"] if period else None,
        "scope": scope_match.group(1).strip() if scope_match else "",
    }


def compact_finding(finding: dict[str, Any]) -> dict[str, Any]:
    return {
        "rule_id": finding.get("rule_id"),
        "rule_name": finding.get("rule_name"),
        "risk_level": finding.get("risk_level"),
        "risk_category": finding.get("risk_category"),
        "hit_level": finding.get("hit_level"),
        "excerpts": finding.get("matched_excerpts", [])[:2],
        "suggestion": finding.get("suggestion", ""),
    }


def infer_document(
    *, role: str, template_id: int, name: str, version: str, body: str,
) -> dict[str, Any]:
    """对一份模板正文（主模板或被引用附件）执行条款推断并冻结版本指纹。"""
    body = body or ""
    findings = scan_clause(body)
    overall = calculate_overall_risk(findings)
    clauses = [
        {
            "title": clause["title"],
            "types": infer_clause_types(clause["content"]),
            "has_guarantee": extract_guarantee(clause["content"]) is not None,
        }
        for clause in split_clauses(body)
    ]
    return {
        "role": role,
        "template_id": int(template_id),
        "name": name,
        "version": version or "",
        "hash": content_hash(body),
        "body": body,
        "clause_count": len(clauses),
        "clauses": clauses,
        "findings": [compact_finding(f) for f in findings],
        "overall_risk": overall,
        "guarantee": extract_guarantee(body),
    }


def _period_key(guarantee: dict[str, Any] | None) -> tuple[str, int] | None:
    if not guarantee:
        return None
    if guarantee.get("period_months") is not None:
        return ("months", int(guarantee["period_months"]))
    if guarantee.get("period_days") is not None:
        return ("days", int(guarantee["period_days"]))
    if guarantee.get("period_raw"):
        return ("text", hash(guarantee["period_raw"]))
    return None


def build_scope_checks(
    primary: dict[str, Any],
    references: list[dict[str, Any]],
    declared_refs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """核对完整核验范围：引用缺失 + 跨文件高风险担保冲突。

    返回 blockers 列表；为空表示该范围可判定为核验通过。
    """
    blockers: list[dict[str, Any]] = []
    resolved_ids = {int(doc["template_id"]) for doc in references}

    # 1) 引用缺失：主模板声明的附件在模板库中不存在
    for decl in declared_refs or []:
        ref_id = decl.get("ref_id")
        if ref_id is None:
            continue
        try:
            ref_id_int = int(ref_id)
        except (TypeError, ValueError):
            continue
        if ref_id_int not in resolved_ids:
            label = decl.get("名称") or decl.get("ref_name") or f"模板#{ref_id_int}"
            blockers.append({
                "code": "MISSING_REFERENCE",
                "level": "高风险",
                "message": f"引用缺失：主模板引用的附件「{label}」（模板编号#{ref_id_int}）不存在，"
                           f"无法完成条款推断",
                "ref_id": ref_id_int,
            })

    documents = [primary, *references]
    guarantee_docs = [doc for doc in documents if doc.get("guarantee")]

    # 2) 保证期间冲突：同一核验范围内多份文件记载不一致
    period_groups: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for doc in guarantee_docs:
        key = _period_key(doc["guarantee"])
        if key is not None:
            period_groups.setdefault(key, []).append(doc)
    if len(period_groups) > 1:
        detail = "；".join(
            f"{doc['role']}《{doc['name']}》{doc['version']}记载保证期间"
            f"「{doc['guarantee'].get('period_raw') or doc['guarantee'].get('period_clause')}」"
            for doc in guarantee_docs
            if _period_key(doc["guarantee"]) is not None
        )
        blockers.append({
            "code": "GUARANTEE_PERIOD_CONFLICT",
            "level": "高风险",
            "message": f"高风险担保冲突：主模板与引用附件的保证期间不一致（{detail}），"
                       f"不得将更正前后的内容混入同一份核验结论",
            "detail": detail,
        })

    # 3) 保证方式冲突：一般保证 vs 连带责任保证
    modes: dict[str, list[dict[str, Any]]] = {}
    for doc in guarantee_docs:
        mode = doc["guarantee"].get("mode")
        if mode:
            modes.setdefault(mode, []).append(doc)
    if len(modes) > 1:
        detail = "；".join(
            f"《{doc['name']}》{doc['version']}为{mode}"
            for mode, docs in modes.items() for doc in docs
        )
        blockers.append({
            "code": "GUARANTEE_MODE_CONFLICT",
            "level": "高风险",
            "message": f"高风险担保冲突：保证方式不一致（{detail}）",
            "detail": detail,
        })

    return blockers


def summarize_guarantee(documents: list[dict[str, Any]], blockers: list[dict[str, Any]]) -> str:
    """生成凭据/合同上展示的担保条件摘要。"""
    segments: list[str] = []
    for doc in documents:
        guarantee = doc.get("guarantee")
        if not guarantee:
            continue
        parts = [f"{doc['role']}《{doc['name']}》@{doc['version']}"]
        if guarantee.get("mode"):
            parts.append(f"保证方式{guarantee['mode']}")
        if guarantee.get("period_raw"):
            months = guarantee.get("period_months")
            norm = f"（{months}个月）" if months is not None else ""
            parts.append(f"保证期间{guarantee['period_raw']}{norm}")
        if guarantee.get("scope"):
            parts.append(f"担保范围{guarantee['scope']}")
        segments.append("，".join(parts))
    if not segments:
        return "本范围模板未约定担保条款"
    consistent = not any(
        b["code"] in ("GUARANTEE_PERIOD_CONFLICT", "GUARANTEE_MODE_CONFLICT")
        for b in blockers
    )
    suffix = "；各文件担保条件一致" if consistent else "；存在担保冲突，以核验拦截结论为准"
    return "；".join(segments) + suffix


def scope_text(documents: list[dict[str, Any]]) -> str:
    """人类可读的核验范围（含版本与指纹），用于合同追溯。"""
    parts = []
    for doc in documents:
        parts.append(f"{doc['role']}《{doc['name']}》{doc['version']}（{doc['hash']}）")
    return "；".join(parts)
