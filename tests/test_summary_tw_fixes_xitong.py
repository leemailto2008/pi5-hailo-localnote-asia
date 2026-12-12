"""12-12：OpenCC s2twp 把「差情系統」(辨識稿把「差勤」聽錯) 轉成「差情繫統」；「繫統」不是詞，台灣用字修正一律換回「系統」。"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "code_dispatcher"))
import summary_utils as su  # noqa: E402


def test_xitong_restored_after_s2twp():
    assert su._taiwan_usage_fixes("人資差情繫統上線。") == "人資差情系統上線。"
    assert su._taiwan_usage_fixes("ERP繫統、倉儲管理系統") == "ERP系統、倉儲管理系統"


def test_other_ji_untouched():
    for s in ("情繫家鄉", "維繫關係", "繫上安全帶", "聯繫窗口"):
        assert su._taiwan_usage_fixes(s) == s


def test_idempotent():
    s = "差情繫統上線，系統很穩"
    once = su._taiwan_usage_fixes(s)
    assert su._taiwan_usage_fixes(once) == once
