"""梗词侦察兵 — 外部词库自动同步。

默认词源: re-skylar/chinese-meme-dict（1 万+ 中文梗词条目，含释义，CC BY 4.0）
  - jsDelivr CDN（国内稳定）为主源，GitHub raw 为备源，按序重试
  - 拉取 JSON -> 过滤无效词条 -> 增量 upsert 进 jargon_cache(source=SYNC_SOURCE)
  - CC BY 4.0 要求保留署名，署名文本随同步结果返回并由插件日志输出

同步后的词条直接参与候选词抽取（作为扩充种子词表），
且因释义已落库，命中时无需联网搜索。
"""

from __future__ import annotations

import json
import re
import urllib.request
from typing import List, Optional, Tuple

# 同步词条在 jargon_cache 中的来源标记
SYNC_SOURCE = "chinese-meme-dict"

DEFAULT_SOURCES: List[str] = [
    "https://cdn.jsdelivr.net/gh/re-skylar/chinese-meme-dict@main/data/memes.json",
    # jsDelivr 多 CDN 端点镜像：主域被网络干扰时往往仍可达（2026-12 实测 fastly/gcore/testingcf 可用）
    "https://fastly.jsdelivr.net/gh/re-skylar/chinese-meme-dict@main/data/memes.json",
    "https://gcore.jsdelivr.net/gh/re-skylar/chinese-meme-dict@main/data/memes.json",
    "https://testingcf.jsdelivr.net/gh/re-skylar/chinese-meme-dict@main/data/memes.json",
    "https://raw.githubusercontent.com/re-skylar/chinese-meme-dict/main/data/memes.json",
]

# 词条必须含文字（汉字/字母/数字），排除颜文字类条目
_RE_WORDY = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")
# 含空白或常见标点的词条不适合做种子匹配
_RE_BAD = re.compile(r"""[\s，。！？、,.!?;；:："'「」『』（）()【】\[\]{}<>·～—…『』]""")


def _valid_term(term: str) -> bool:
    return (
        bool(term)
        and 2 <= len(term) <= 10
        and bool(_RE_WORDY.search(term))
        and not _RE_BAD.search(term)
    )


def fetch_remote_dict(
    urls: Optional[List[str]] = None, timeout: float = 30.0
) -> Tuple[List[Tuple[str, str]], str, str]:
    """拉取并解析外部词库。

    返回 ([(词条, 释义)], 署名文本, 实际使用的 URL)。
    每个 URL 交替用系统代理/直连重试，适应代理不稳定的环境。
    """
    last_err: Exception = RuntimeError("未配置词源")
    for url in (urls or DEFAULT_SOURCES):
        for attempt in range(4):
            if attempt % 2 == 0:
                opener = urllib.request.build_opener()
            else:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            try:
                raw = opener.open(
                    urllib.request.Request(url, headers={"User-Agent": "maibot-jargon-scout"}),
                    timeout=timeout,
                ).read()
                data = json.loads(raw.decode("utf-8"))
                entries = data.get("entries") or []
                notice = str((data.get("attribution") or {}).get("required_notice") or "")
                pairs: List[Tuple[str, str]] = []
                for e in entries:
                    if not isinstance(e, dict):
                        continue
                    term = str(e.get("t") or "").strip()
                    meaning = str(e.get("m") or "").strip()
                    if term and meaning and _valid_term(term):
                        pairs.append((term, meaning))
                if pairs:
                    return pairs, notice, url
                last_err = RuntimeError(f"词源无有效词条: {url}")
            except Exception as exc:  # 网络异常 -> 换通道/换源重试
                last_err = exc
    raise RuntimeError(f"所有词源拉取失败: {last_err}")


def merge_into_db(db, pairs: List[Tuple[str, str]], max_terms: int) -> Tuple[int, int, set]:
    """把词条增量合并进 jargon_cache（source=SYNC_SOURCE）。

    只写入新增或释义有变化的词条；返回 (本次写入数, 词库同步词条总数, 词条集合)。
    词条集合供插件更新抽取种子，避免重复查库。
    """
    existing = db.terms_with_source(SYNC_SOURCE)
    capped = pairs[:max_terms] if max_terms and len(pairs) > max_terms else pairs
    cap_map = {t: m for t, m in capped if t not in existing or existing.get(t) != m}
    if cap_map:
        db.upsert_cache_many(sorted(cap_map.items()), source=SYNC_SOURCE)
    kept_terms = set(existing.keys()) | set(cap_map.keys())
    return len(cap_map), len(kept_terms), kept_terms
