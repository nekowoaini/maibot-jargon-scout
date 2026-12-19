"""梗词侦察兵 — LLM 兜底抽词（可配置）。

规则引擎抽不出候选词时，向宿主 LLM 发一次极简请求，
让它挑出消息里的网络梗、缩写、黑话和它自己不确定的词。
抽出的词走正常"词库 -> 搜索"流程：搜到即进自动词库，下次零成本命中。

注意：Hook 是阻塞式的，LLM 兜底会增加该轮回复延迟（受 timeout_seconds 约束）。
"""

from __future__ import annotations

import json
import re
from typing import List

_PROMPT_TMPL = (
    "从下面这条聊天消息里挑出：网络流行梗、拼音/字母缩写、谐音词、"
    "圈子黑话，以及任何你不确定含义的词。\n"
    "要求：\n"
    '- 只返回一个 JSON 字符串数组，例如 ["xx", "yy"]；没有就返回 []\n'
    "- 每个词 2-10 个字，必须是消息中出现过的原文片段\n"
    "- 不要返回日常用语、人名、地名，不要返回整句话\n"
    "- 最多 {max_terms} 个\n"
    "消息：{text}"
)

# LLM 回复里的 JSON 数组（容忍 markdown 代码块包裹）
_RE_ARRAY = re.compile(r"\[[^\[\]]*\]", re.S)
_RE_SPACE = re.compile(r"\s")


def build_prompt(text: str, max_terms: int) -> str:
    return _PROMPT_TMPL.format(max_terms=max_terms, text=text)


def parse_terms(response: str, text: str, max_terms: int) -> List[str]:
    """解析 LLM 回复，只保留消息原文中真实出现的词。"""
    if not response:
        return []
    match = _RE_ARRAY.search(response)
    if not match:
        return []
    try:
        data = json.loads(match.group())
    except (ValueError, TypeError):
        return []
    if not isinstance(data, list):
        return []

    text_lower = text.lower()
    terms: List[str] = []
    seen: set[str] = set()
    for item in data:
        if not isinstance(item, str):
            continue
        term = item.strip()
        if not 2 <= len(term) <= 10 or _RE_SPACE.search(term):
            continue
        key = term.lower()
        if key in seen or key not in text_lower:
            continue
        seen.add(key)
        terms.append(term)
        if len(terms) >= max_terms:
            break
    return terms
