"""梗词侦察兵：插件侧栏的词库管理接口。"""

from contextlib import closing
from typing import Any, Dict
import asyncio
import sqlite3

from maibot_sdk import API

from .db import JargonDB, _DDL, _MIGRATIONS
from .lexicon_sync import SYNC_SOURCE


_PAGE_SIZE = 25


def _ensure_schema(path: str) -> None:
    """确保表结构与列齐全（含拉黑表与校验列），避免 WebUI 在插件迁移前查询报错。"""
    with closing(sqlite3.connect(path, timeout=3)) as conn:
        conn.executescript(_DDL)
        for stmt in _MIGRATIONS:
            try:
                conn.execute(stmt)
            except sqlite3.OperationalError:
                pass
        conn.commit()


_LABELS = {'cache': '自动', 'manual': '手动', 'miss': '未命中', 'block': '拉黑'}
# kind 筛选条件（cache 行的 note 列存的是来源）：同步词库 / 搜索收录 可分开筛
# 英文值与中文标签并存：无论前端传 option 的 value 还是 label 都能正确筛选
_CACHE_SYNC_COND = ("kind = 'cache' AND note = ?", (SYNC_SOURCE,))
_CACHE_SEARCH_COND = ("kind = 'cache' AND note <> ?", (SYNC_SOURCE,))
_KIND_CONDS = {
    'all': ('1', ()),
    'cache': ("kind = 'cache'", ()),
    'cache_sync': _CACHE_SYNC_COND,
    'cache_search': _CACHE_SEARCH_COND,
    'manual': ("kind = 'manual'", ()),
    'miss': ("kind = 'miss'", ()),
    'block': ("kind = 'block'", ()),
    # 中文标签别名（前端可能传 option 的 label 而非 value）
    '全部': ('1', ()),
    '自动收录': ("kind = 'cache'", ()),
    '自动·同步': _CACHE_SYNC_COND,
    '自动·搜索': _CACHE_SEARCH_COND,
    '未命中': ("kind = 'miss'", ()),
    '手动词条': ("kind = 'manual'", ()),
    '拉黑': ("kind = 'block'", ()),
}
_ROWS = """
WITH entries(kind, term, meaning, note, changed, uses, review, review_note) AS (
    SELECT 'cache', term, meaning, source, created_at, hit_count, review, review_note FROM jargon_cache
    UNION ALL SELECT 'manual', term, meaning, note, created_at, NULL, '', '' FROM jargon_manual
    UNION ALL SELECT 'miss', term, '', '', last_searched, search_count, '', '' FROM jargon_miss
    UNION ALL SELECT 'block', term, '', '', created_at, NULL, '', '' FROM jargon_blocklist
)
"""


def _list(path: str, keyword: str, kind: str, page: int) -> Dict[str, Any]:
    if kind not in _KIND_CONDS or len(keyword) > 100 or type(page) is not int or page < 1:
        raise ValueError('词库筛选条件无效')
    _ensure_schema(path)
    key = keyword.strip().lower()
    kind_cond, kind_args = _KIND_CONDS[kind]
    where = f"WHERE ({kind_cond}) AND (instr(lower(term), ?) OR instr(lower(meaning), ?))"
    args = (*kind_args, key, key)
    with closing(sqlite3.connect(path, timeout=3)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute('BEGIN')
        counts = dict(conn.execute(_ROWS + 'SELECT kind, count(*) FROM entries GROUP BY kind'))
        cache_total = counts.get('cache', 0)
        cache_sync = conn.execute(
            _ROWS + "SELECT count(*) FROM entries WHERE kind='cache' AND note=?", (SYNC_SOURCE,)
        ).fetchone()[0]
        total = conn.execute(_ROWS + 'SELECT count(*) FROM entries ' + where, args).fetchone()[0]
        pages = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)
        page = min(page, pages)
        rows = []
        sql = _ROWS + 'SELECT * FROM entries ' + where + ' ORDER BY changed DESC, term, kind LIMIT ? OFFSET ?'
        for row in conn.execute(sql, (*args, _PAGE_SIZE, (page - 1) * _PAGE_SIZE)):
            entry = dict(row)
            entry['label'] = _LABELS[row['kind']]
            if row['kind'] == 'cache':
                # 分类名直接区分来源：外部同步 vs 自己搜索
                entry['label'] = '自动·同步' if (row['note'] or '') == SYNC_SOURCE else '自动·搜索'
            entry['info'] = {
                'manual': '优先采用',
                'cache': f"命中 {row['uses']} 次，校验: "
                         + {'approved': '通过', 'rejected': '存疑待审'}.get(row['review'] or '', '未校验'),
                'miss': f"已搜 {row['uses']} 次",
                'block': '已拉黑，搜索与同步不再自动录入',
            }[row['kind']]
            entry['review_label'] = {'approved': '通过', 'rejected': '存疑待审'}.get(row['review'] or '', '未校验') if row['kind'] == 'cache' else ''
            entry['review_note'] = row['review_note'] if row['kind'] == 'cache' else ''
            entry['meaning'] = row['meaning'] or '暂无可靠释义'
            rows.append(entry)
    return {'rows': rows, 'paging': {'page': page, 'pages': pages, 'total': total},
            **{name: counts.get(name, 0) for name in _LABELS},
            'cache_sync': cache_sync, 'cache_search': cache_total - cache_sync}


def _save(path: str, term: str, meaning: str, note: str) -> None:
    with closing(sqlite3.connect(path, timeout=3)) as conn, conn:
        conn.execute('DELETE FROM jargon_miss WHERE term = ? COLLATE NOCASE', (term,))
        conn.execute('DELETE FROM jargon_manual WHERE term = ? COLLATE NOCASE', (term,))
        conn.execute('INSERT INTO jargon_manual(term,meaning,note,created_at) VALUES(?,?,?,unixepoch())',
                     (term, meaning, note))


class WebMixin:
    _db: JargonDB | None

    def _store(self) -> JargonDB:
        if self._db is None:
            raise RuntimeError('词库未加载，请刷新后重试')
        return self._db

    @API('webui_list', description='按类型和关键词分页查看词库', version='1')
    async def webui_list(self, keyword: str = '', kind: str = 'all', page: int = 1) -> Dict[str, Any]:
        return await asyncio.to_thread(_list, self._store()._path, keyword, kind, page)

    @API('webui_save_manual', description='新增、纠正或补录词义', version='1')
    async def webui_save_manual(self, term: str, meaning: str, note: str = '') -> Dict[str, str]:
        term, meaning, note = term.strip(), meaning.strip(), note.strip()
        if not term or not meaning or len(term) > 100 or len(meaning) > 500 or len(note) > 200:
            raise ValueError('请填写词和释义，词最多 100 字，释义 500 字，备注 200 字')
        await asyncio.to_thread(_save, self._store()._path, term, meaning, note)
        return {'saved': term}

    @API('webui_review_approve', description='人工确认该词条有效，恢复正常注入使用', version='1')
    async def webui_review_approve(self, term: str) -> Dict[str, str]:
        db = self._store()
        term = term.strip()
        if not term or len(term) > 100:
            raise ValueError('请选择有效词条')
        await asyncio.to_thread(db.set_review, term, 'approved', '人工确认通过')
        return {'term': term, 'review': 'approved'}

    @API('webui_review_reject', description='人工判为存疑，该词条不再注入回复（可随时重新确认通过）', version='1')
    async def webui_review_reject(self, term: str) -> Dict[str, str]:
        db = self._store()
        term = term.strip()
        if not term or len(term) > 100:
            raise ValueError('请选择有效词条')
        await asyncio.to_thread(db.set_review, term, 'rejected', '人工判为存疑')
        return {'term': term, 'review': 'rejected'}

    @API('webui_delete', description='删除记录；删除"自动"词条会同时拉黑，搜索不再自动录入；删除"拉黑"词条则是解除拉黑', version='1')
    async def webui_delete(self, term: str, kind: str) -> Dict[str, str]:
        db = self._store()
        term = term.strip()
        if not term or len(term) > 100:
            raise ValueError('请选择有效词条')
        if kind == 'cache':
            # 删除自动词条 = 同时拉黑，避免错误释义被下次搜索自动写回
            await asyncio.to_thread(db.delete_cache_and_block, term)
            return {'deleted': term}
        methods = {'manual': db.delete_manual, 'miss': db.delete_miss, 'block': db.remove_blocklist}
        if kind not in methods:
            raise ValueError('请选择有效词条')
        await asyncio.to_thread(methods[kind], term)
        return {'deleted': term}
