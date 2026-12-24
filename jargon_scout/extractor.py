"""梗词侦察兵 — 候选词抽取。

纯规则，不调模型，快但有漏判：
  1. 已知梗/缩写固定词表快速命中（覆盖用户案例“啥子”）
  2. 英文缩写 / 大小写混写 / 中英混搭里的 ASCII 词元，如 PUA、yyds、ikun、TikTok
  3. "v我50" 这类字母+中文+数字的混搭模式
  4. 被引号包裹的词
  5. 纯数字梗（91、666、6969、676767 等）：仅在前 4 步未抽满时补位，排除年份/时间/日期/小数
"""

from __future__ import annotations

import re
from typing import Iterable, List, Optional


# 常见但 LLM 容易理解错的网络梗词/缩写种子（小写匹配）
_KNOWN_JARGON_SEEDS: set[str] = {
    "yyds", "awsl", "xswl", "jk", "pua", "mbti", "ntr",
    "ddl", "emo", "绝绝子", "破防", "内卷", "躺平", "摆烂", "草台班子",
    "塌房", "磕cp", "芭比q", "蚌埠住了", "大冤种", "小丑", "谷子",
    "二创", "整活", "上分", "下饭", "大冤种", "ikun", "坤坤",
    "嘉心糖", "玛卡巴卡", "阿巴阿巴", "啥子", "哦豁", "泡泡玛特", "麻了",
}

# ASCII 词元（两侧不能紧挨 ASCII 字母数字），允许出现在中文句子里
_RE_ASCII_TOKEN = re.compile(r'(?<![A-Za-z0-9_])[A-Za-z][A-Za-z0-9]{1,11}(?![A-Za-z0-9_])')

# 字母+中文+数字 的特殊混搭：v我50、暴打你10次? 这里只抓 字母+汉字+数字
_RE_LETTER_ZH_DIGIT = re.compile(r'[A-Za-z][\u4e00-\u9fff]{1,2}\d{1,4}')

# 引号包裹的词
_RE_QUOTED = re.compile(r'[「『“"]([^」』”"]{1,12})[」』”"]')

# 纯数字梗：2-8 位、两侧不紧贴字母数字（时间/日期/小数相邻符号在下方二次过滤）
_RE_DIGIT_TOKEN = re.compile(r'(?<![0-9A-Za-z_])\d{2,8}(?![0-9A-Za-z_])')
_DIGIT_ADJACENT_STOP = {":", ".", "-", "/", "%"}

_STOP_WORDS: set[str] = {
    "the", "is", "in", "it", "at", "to", "of", "on", "and", "or",
    "not", "no", "so", "if", "do", "my", "we", "he", "she", "they",
    "you", "me", "us", "ok", "oh", "hi", "ha", "as", "be", "by",
    "up", "go", "an", "am", "are", "was", "has", "had", "have",
    "but", "for", "can", "this", "that", "with", "from", "will",
    "out", "how", "who", "why", "what", "when", "than",
}


def extract_candidates(
    text: str,
    max_count: int = 3,
    extra_seeds: Optional[Iterable[str]] = None,
) -> List[str]:
    """从消息文本里抽取最多 max_count 个候选词。

    extra_seeds: 外部词库同步来的扩充种子（与内置词表同等参与匹配）。
    """
    text = text.strip()
    if not text:
        return []

    seeds = _KNOWN_JARGON_SEEDS
    if extra_seeds:
        seeds = seeds | {s for s in extra_seeds if s and 2 <= len(s) <= 10}

    seen: set[str] = set()
    results: List[str] = []

    def add(word: str) -> bool:
        w = word.strip()
        key = w.lower()
        if not w or key in seen or len(w) < 2:
            return False
        seen.add(key)
        results.append(w)
        return True

    # 1. 固定词表 + 外部同步词表快速命中（原始大小写）
    text_lower = text.lower()
    for seed in seeds:
        if seed in text_lower:
            idx = text_lower.find(seed)
            add(text[idx: idx + len(seed)])
            if len(results) >= max_count:
                return results

    # 2. 字母+中文+数字 混搭（先于普通 ASCII 词元，避免只截到单个字母）
    for m in _RE_LETTER_ZH_DIGIT.finditer(text):
        add(m.group())
        if len(results) >= max_count:
            return results

    # 3. 引号包裹的词（可能是任何字面，包括中文）
    for m in _RE_QUOTED.finditer(text):
        word = m.group(1).strip()
        # 引号里若是整句（含标点/过长），不当候选
        if 2 <= len(word) <= 8 and not re.search(r'[，。！？,.!?\s]', word):
            add(word)
        if len(results) >= max_count:
            return results

    # 4. ASCII 词元：全大写缩写、大小写混写、短小写缩写
    # 跳过已经通过引号命中的词（防止裸词重复）
    for m in _RE_ASCII_TOKEN.finditer(text):
        w = m.group()
        lower = w.lower()
        if lower in seen or lower in _STOP_WORDS:
            continue
        # 仅两侧在中文句子中（不是纯数学/代码片段：前后不能是运算符）
        start, end = m.start(), m.end()
        pre = text[start - 1] if start > 0 else ""
        post = text[end] if end < len(text) else ""
        if (pre and pre in "+-*/=<>|&^%~(){}[],") or (post and post in "+-*/=<>|&^%~(){}[],"):
            continue
        # 纯大写缩写（2-6 位）、大小写混写（如 TikTok、iPhone）、已知短小写种子
        is_upper = w.isupper() and 2 <= len(w) <= 6
        is_mixed = any(c.isupper() for c in w) and any(c.islower() for c in w)
        is_seed = lower in _KNOWN_JARGON_SEEDS
        if is_upper or is_mixed or is_seed:
            add(w)
        if len(results) >= max_count:
            return results

    # 5. 纯数字梗补位（91 / 666 / 6969 / 676767 等）
    for m in _RE_DIGIT_TOKEN.finditer(text):
        w = m.group()
        if len(w) == 4 and 1900 <= int(w) <= 2099:
            continue
        start, end = m.start(), m.end()
        pre = text[start - 1] if start > 0 else ""
        post = text[end] if end < len(text) else ""
        if pre in _DIGIT_ADJACENT_STOP or post in _DIGIT_ADJACENT_STOP:
            continue
        if any(w in existing for existing in results):
            continue
        add(w)
        if len(results) >= max_count:
            return results

    return results
