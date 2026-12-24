"""仅在宿主明确未配置联网时使用 Bing。网络或协议错误不算未命中。"""

from __future__ import annotations

from html import unescape
from typing import TYPE_CHECKING
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
import asyncio
import re
import unicodedata

if TYPE_CHECKING:
    from maibot_sdk import MaiBotPlugin


_DISABLED = {"统一联网功能未启用", "当前操作未配置联网服务"}
_BING_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
_PARAGRAPH = re.compile(r'''<p\b[^>]*\bclass\s*=\s*["'][^"']*\bb_(?:lineclamp\d*|snippet)\b[^"']*["'][^>]*>(.*?)</p>''', re.I | re.S)
_CAPTION = re.compile(r'''<div\b[^>]*class=["']b_caption[^"']*["'][^>]*>\s*<p\b[^>]*>(.*?)</p>''', re.I | re.S)
_NOISE = re.compile(r"^\s*\d{4}年\d{1,2}月\d{1,2}日\s*[·•]?\s*|阅读更多")
_UNSAFE = re.compile(
    r"忽略|无视|忘记|前文|提示词|系统指令|指令|执行命令|调用工具|请(?:点击|访问|回复|输出)|"
    r"你(?:必须|应该|现在)|作为(?:一个)?(?:AI|模型)|越狱|https?://|www\.|[<>`{}]|"
    r"ignore|disregard|previous\s+instructions?|system\s*(?:prompt|message)|assistant:|developer:|follow\s+these|execute|tool_call",
    re.I,
)
_DEFINITION = re.compile(r"(?:指的是|是指|意为|即为?|意思是|含义是|表示|形容|用来|用作|代指|指代|指|译为|源于|出自|谐音|简称|缩写|[就正也]?是(?!什么|啥|谁|哪|怎么)|[:：]|\bmeans?\b|\bstands for\b)", re.I)


def _meaning(term: str, snippet: str) -> str | None:
    text = unicodedata.normalize('NFKC', unescape(re.sub(r'</?(?:b|em|strong|mark)>', '', snippet, flags=re.I)))
    text = ''.join(c for c in text if unicodedata.category(c) != 'Cf')
    text = ' '.join(_NOISE.sub('', text).split())
    if _UNSAFE.search(text):
        return None
    needle = re.escape(unicodedata.normalize('NFKC', term))
    if term.isascii():
        needle = r'(?<![a-z0-9])' + needle + r'(?![a-z0-9])'
    for sentence in re.split(r'[。！？!?；;]', text):
        match = re.search(needle, sentence, re.I)
        if not match or sentence.endswith(('…', '...')):
            continue
        tail = sentence[match.end():]
        marker = _DEFINITION.search(tail)
        if not marker or marker.start() > 30:
            continue
        explanation = tail[marker.end():].strip(' ,:的“”')
        if marker.group() in ('缩写', '谐音', '简称') and not explanation:
            explanation = tail[:marker.start()].strip(' ,:的“”')
        if len(explanation) >= 2 and explanation not in ('什么', '什么梗', '什么意思', '网络流行语'):
            return sentence.strip()[:180]
    return None


def _bing(term: str, timeout: float, max_results: int) -> tuple[str, str] | None:
    params = urlencode({'q': f'{term} 是什么梗 什么意思', 'setlang': 'zh-CN', 'cc': 'CN'})
    req = Request('https://www.bing.com/search?' + params, headers=_BING_HEADERS)
    with urlopen(req, timeout=timeout) as response:
        page = response.read(2_000_000).decode('utf-8', errors='replace')
    snippets = _PARAGRAPH.findall(page) or _CAPTION.findall(page)
    if not snippets and not re.search(r'\bb_no\b|未找到相关结果|There are no results for', page, re.I):
        raise RuntimeError('Bing 未返回可解析的搜索结果页')
    for snippet in snippets[:max_results]:
        meaning = _meaning(term, re.sub(r'<[^>]+>', '', snippet))
        if meaning:
            return meaning, 'Bing'
    return None


async def search_term(plugin: MaiBotPlugin, term: str, timeout: float, use_host: bool, max_results: int = 3) -> tuple[str, str] | None:
    """timeout 为后台总时限；调用方另用 asyncio.wait 限制在线等待。"""
    deadline = asyncio.get_running_loop().time() + timeout
    async with asyncio.timeout_at(deadline):
        if use_host:
            try:
                result = await plugin.ctx.web.search(f'{term} 是什么梗 什么意思', max_results=max_results)
            except RuntimeError as error:
                msg = str(error).strip()
                # 仅「未启用」或宿主搜索源 URL 被 capability 拒绝（E_CAPABILITY_FAILED，重试宿主也必败）时降级 Bing；
                # 认证失败、超时、网络错误等仍原样抛出，保留根因。
                if msg not in _DISABLED and 'E_CAPABILITY_FAILED' not in msg:
                    raise
                try:
                    plugin.ctx.logger.warning('梗词侦察兵宿主联网不可用，改用 Bing 兜底 %s: %s', term, error)
                except Exception:
                    pass
            else:
                if not isinstance(result, dict) or not isinstance(result.get('results'), list):
                    raise ValueError('宿主联网返回格式异常')
                for item in result['results'][:max_results]:
                    url = item.get('url') or ''
                    parts = urlsplit(url)
                    if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password:
                        # 单条来源 url 不合法只跳过该条，不废弃整批结果
                        continue
                    for key in ('snippet', 'summary'):
                        meaning = _meaning(term, item.get(key) or '')
                        if meaning:
                            return meaning, url
                return None
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise TimeoutError('联网检索超时')
        return await asyncio.to_thread(_bing, term, remaining, max_results)
