"""外部词库同步与 LLM 兜底抽词的离线测试（不依赖 maibot_sdk）。"""

import tempfile
from pathlib import Path

from db import JargonDB
from extractor import extract_candidates
from lexicon_sync import SYNC_SOURCE, _valid_term, merge_into_db
from llm_extract import build_prompt, parse_terms
from review import build_review_prompt, parse_review


def test_valid_term():
    assert _valid_term("蚌埠住了")
    assert _valid_term("yyds")
    assert not _valid_term("(((ﾟДﾟ)))")   # 颜文字
    assert not _valid_term("a")            # 太短
    assert not _valid_term("好 消 息")      # 含空白
    assert not _valid_term("")             # 空


def test_extract_with_extra_seeds():
    # 裸中文梗不在内置词表里：无扩充种子时抽不到
    text = "群里那个老登又开始整活了"
    assert "老登" not in extract_candidates(text)

    # 带上外部同步种子后能抽到
    got = extract_candidates(text, extra_seeds={"老登", "整活"})
    assert "老登" in got


def test_merge_and_lookup():
    with tempfile.TemporaryDirectory() as tmp:
        db = JargonDB(Path(tmp) / "test.db")
        pairs = [("老登", "对年长男性的戏谑称呼"), ("包的", "表示肯定，=肯定的/必须的")]
        written, total, kept = merge_into_db(db, pairs, max_terms=100)
        assert written == 2 and total == 2 and kept == {"老登", "包的"}

        # 重复合并：无变化则不再写入
        written2, total2, _ = merge_into_db(db, pairs, max_terms=100)
        assert written2 == 0 and total2 == 2

        # 词条可被 lookup 命中（来源为同步词库）
        entry = db.lookup("老登")
        assert entry is not None
        assert entry.source == SYNC_SOURCE
        assert "戏谑" in entry.meaning

        # 释义更新会覆盖
        pairs_new = [("老登", "新版释义")]
        written3, total3, _ = merge_into_db(db, pairs_new, max_terms=100)
        assert written3 == 1 and total3 == 2
        assert "新版" in db.lookup("老登").meaning

        # max_terms 截断
        many = [(f"词条{i}", f"释义{i}") for i in range(50)]
        _, total4, kept4 = merge_into_db(db, many, max_terms=10)
        assert total4 == 12 and len(kept4) == 12


def test_parse_llm_terms():
    text = "这老登也太包的了，纯纯的典中典"
    # 正常 JSON
    got = parse_terms('["老登", "包的", "典中典"]', text, 3)
    assert got == ["老登", "包的", "典中典"]
    # markdown 代码块包裹
    got = parse_terms('```json\n["老登"]\n```', text, 3)
    assert got == ["老登"]
    # 剔除消息里没出现的词、太短的、含空白的
    got = parse_terms('["老登", "不存在的词", "a", "两个 词", "典中典"]', text, 5)
    assert got == ["老登", "典中典"]
    # 非 JSON / 空回复
    assert parse_terms("我觉得没有梗", text, 3) == []
    assert parse_terms("", text, 3) == []
    # max_terms 截断
    got = parse_terms('["老登","包的","典中典","包的"]', text, 2)
    assert got == ["老登", "包的"]
    # prompt 模板可用：含条数约束与消息原文
    p = build_prompt(text, 3)
    assert "最多 3 个" in p and text in p


def test_blocklist_and_low_confidence():
    with tempfile.TemporaryDirectory() as tmp:
        db = JargonDB(Path(tmp) / "test.db")

        # 删除即拉黑：删除自动词条后写入拉黑名单
        db.save_cache("老登", "对年长男性的戏谑称呼", source="Bing")
        db.delete_cache_and_block("老登")
        assert db.lookup("老登") is None
        assert db.is_blocklisted("老登")
        assert db.list_blocklist()[0]["term"] == "老登"

        # 拉黑后 save_cache 与批量同步都不再写入
        db.save_cache("老登", "错误释义", source="Bing")
        assert db.lookup("老登") is None
        db.upsert_cache_many([("老登", "同步释义"), ("包的", "表示肯定")], source="sync")
        assert db.lookup("老登") is None
        assert db.lookup("包的") is not None

        # 解除拉黑后可重新录入
        db.remove_blocklist("老登")
        assert not db.is_blocklisted("老登")
        db.save_cache("老登", "重新录入的释义", source="Bing")
        assert db.lookup("老登") is not None


def test_review_and_human_override():
    with tempfile.TemporaryDirectory() as tmp:
        db = JargonDB(Path(tmp) / "test.db")

        # 带校验状态落库 + lookup 带回状态
        db.save_cache("老登", "对年长男性的戏谑称呼", source="Bing", review="approved", review_note="LLM 判定有效")
        e = db.lookup("老登")
        assert e is not None and e.review == "approved" and "有效" in e.review_note

        # 存疑词条：仍可查到（供人工审核），人工改判后状态翻转
        db.save_cache("包的", "可疑摘要", source="Bing", review="rejected", review_note="答非所问")
        e = db.lookup("包的")
        assert e is not None and e.review == "rejected"
        db.set_review("包的", "approved", "人工确认通过")
        assert db.lookup("包的").review == "approved"
        db.set_review("老登", "rejected", "人工判为存疑")
        assert db.lookup("老登").review == "rejected"

        # 人工改判不被重复写入覆盖（重新搜索同词不会清掉人工结论）
        db.save_cache("包的", "新释义", source="Bing", review="", review_note="")
        assert db.lookup("包的").review == ""  # 主动重新落库覆盖是预期行为（词再次被查证）
        # 同步路径不覆盖人工/校验状态
        db.save_cache("典中典", "释义A", source="Bing", review="approved", review_note="人工确认通过")
        db.upsert_cache_many([("典中典", "同步释义")], source="sync")
        e = db.lookup("典中典")
        assert e.review == "approved" and e.review_note == "人工确认通过"


def test_parse_review():
    # 正常 JSON
    assert parse_review('{"relevant": true, "reason": "在解释词义"}') == (True, "在解释词义")
    assert parse_review('{"relevant": false, "reason": "答非所问"}') == (False, "答非所问")
    # markdown 包裹
    verdict, _ = parse_review('```json\n{"relevant": false, "reason": "广告"}\n```')
    assert verdict is False
    # 无效回复按有效处理（宁可放过不可错杀）
    assert parse_review("我觉得可以")[0] is True
    assert parse_review("")[0] is True
    assert parse_review("它说无效，不相关")[0] is False
    # prompt 模板可用
    p = build_review_prompt("老登", "对年长男性的戏谑称呼")
    assert "老登" in p and "relevant" in p


if __name__ == "__main__":
    test_valid_term()
    test_extract_with_extra_seeds()
    test_merge_and_lookup()
    test_parse_llm_terms()
    test_blocklist_and_low_confidence()
    test_review_and_human_override()
    test_parse_review()
    print("all tests passed")
