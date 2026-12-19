"""入库前二次校验：让宿主 LLM 判断搜索摘要是否真的在解释这个词。

校验结果随词条落库（approved / rejected），WebUI 可见，人工可改判。
"""

from __future__ import annotations

import json
import re


def build_review_prompt(term: str, meaning: str) -> str:
    return (
        "判断下面这段网页摘要是否真的在解释这个词。\n"
        f"词：{term}\n"
        f"摘要：{meaning[:300]}\n\n"
        "判定标准：摘要在说明该词的含义、来历或用法 → 有效；"
        "摘要答非所问、只是碰巧包含该词、或是标题党/广告内容 → 无效。\n"
        '只返回 JSON，不要输出其他内容：{"relevant": true 或 false, "reason": "不超过30字的理由"}'
    )


def parse_review(response: str) -> tuple[bool, str]:
    """解析 LLM 回复，返回 (是否有效, 理由)。解析失败按有效处理（宁可放过不可错杀）。"""
    text = (response or "").strip()
    # 提取 JSON 块（容忍 markdown 代码块包裹）
    match = re.search(r"\{.*\}", text, re.S)
    if match:
        try:
            data = json.loads(match.group())
            verdict = data.get("relevant", data.get("valid"))
            reason = str(data.get("reason", "")).strip()[:60]
            if isinstance(verdict, bool):
                return verdict, reason
            if isinstance(verdict, str):
                low = verdict.lower()
                if "true" in low or "有效" in verdict or "通过" in verdict:
                    return True, reason
                if "false" in low or "无效" in verdict or "不相关" in verdict or "存疑" in verdict:
                    return False, reason or "LLM 判定无效"
        except (json.JSONDecodeError, ValueError):
            pass
    # 兜底：关键词匹配
    low = text.lower()
    if "false" in low or "无效" in text or "不相关" in text:
        return False, "LLM 判定无效"
    return True, "LLM 判定有效"
