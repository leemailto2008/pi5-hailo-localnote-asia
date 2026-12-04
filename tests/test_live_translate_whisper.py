"""12-04 demo：即時翻譯改用 Hailo Whisper 內建翻譯 (WhisperLiveTranslator)，換回 LLM 只改 PI5_LIVE_TRANSLATE_ENGINE。
假的翻譯函式，不需要 Hailo。"""
import asyncio
import os
import sys
import types

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "code_dispatcher"))
sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="x", DATA_DIR=os.path.join(os.path.dirname(__file__), "_tmp_data")))

import live_translate as lt  # noqa: E402

AUDIO = np.zeros(16000, dtype=np.float32)


def test_factory_picks_engine():
    assert type(lt.make_live_translator("auto", engine="llm")) is lt.LiveTranslator
    tr = lt.make_live_translator("auto", engine="whisper", language="zh")
    assert isinstance(tr, lt.WhisperLiveTranslator) and tr.language == "zh"
    assert tr.stats()["live_tr_engine"] == "whisper" and tr.stats()["live_tr_mode"] == "en"


def test_whisper_translates_every_segment_with_audio_to_english():
    """Whisper 只會翻成英文：中文、外語、auto 遇到的英文段都送 NPU (自動或選翻成中文都一樣)；沒有音訊的段照抄。
    12-04 .228 es_short：原本外語判成「翻中文」→ 14 段全部照抄。"""
    calls = []

    def fake_tr(audio, language):
        calls.append(language)
        return ["We start the meeting.", "Okay, next topic.", "The budget is 120,000.", "First topic is training."][len(calls) - 1]

    async def scenario(mode, lang):
        calls.clear()
        tr = lt.WhisperLiveTranslator(mode, language=lang, translate_fn=fake_tr)
        task = asyncio.create_task(tr.run())
        tr.add("好，我們開始開會。", audio=AUDIO)
        tr.add("Okay, next topic.", audio=AUDIO)
        tr.add("預算抓12萬元。", audio=AUDIO)
        tr.add("沒有音訊的段落。")                      # 沒有音訊：照抄原文
        tr.close()
        await tr.drain(2)
        await asyncio.wait_for(task, 2)
        return tr

    for mode in ("auto", "zh"):
        tr = asyncio.run(scenario(mode, "auto"))
        assert calls == ["auto", "auto", "auto"]
        assert tr.text() == "We start the meeting. Okay, next topic. The budget is 120,000. 沒有音訊的段落。"
        assert tr.kept == 1 and tr.kept_reason == {3: "no_audio"} and tr.stats()["live_tr_done"] == 4 and len(tr.latencies) == 4


def test_foreign_language_translated_english_copied():
    async def scenario(lang, src):
        tr = lt.WhisperLiveTranslator("zh", language=lang, translate_fn=lambda a, l: "The first topic is training.")
        task = asyncio.create_task(tr.run())
        tr.add(src, audio=AUDIO)
        tr.close()
        await tr.drain(2)
        await asyncio.wait_for(task, 2)
        return tr

    es = asyncio.run(scenario("es", "El primer tema es la formación."))
    assert es.text() == "The first topic is training." and es.kept == 0
    en = asyncio.run(scenario("en", "The first topic is training, right?"))   # 語系英文：照抄，不占 NPU
    assert en.text() == "The first topic is training, right?" and en.kept_reason == {0: "whisper_en_only"}


def test_translate_error_or_empty_keeps_source():
    def fake_tr(audio, language):
        if language == "boom":
            raise RuntimeError("stt worker error")
        return ""

    async def scenario(lang):
        tr = lt.WhisperLiveTranslator("en", language=lang, translate_fn=fake_tr)
        task = asyncio.create_task(tr.run())
        tr.add("第一個議題。", audio=AUDIO)
        tr.close()
        await tr.drain(2)
        await asyncio.wait_for(task, 2)
        return tr

    for lang in ("boom", "zh"):
        tr = asyncio.run(scenario(lang))
        assert tr.text() == "第一個議題。" and tr.kept_reason == {0: "whisper_empty"}


def test_pause_is_noop_tail_after_close_translated_then_seal_keeps_rest():
    """錄音結束 pause() 不停 (Whisper 本來就在 NPU)；close() 後尾端段落照翻；drain() 封住後的段落只顯示原文。"""
    n = []

    def fake_tr(audio, language):   # 假譯文不能含數字：多編數字檢查 (_postcheck) 會把它當翻錯而顯示原文
        n.append(1)
        return f"Part {chr(64 + len(n))}."

    async def scenario():
        tr = lt.WhisperLiveTranslator("auto", translate_fn=fake_tr)
        task = asyncio.create_task(tr.run())
        tr.add("第一段。", audio=AUDIO)
        tr.close()
        tr.pause()
        await asyncio.sleep(0.1)
        tr.add("尾端切片。", audio=AUDIO)        # close 之後才到的尾端
        await tr.drain(2)
        tr.add("封住之後。", audio=AUDIO)
        tr.resume()
        await asyncio.wait_for(task, 2)
        return tr

    tr = asyncio.run(scenario())
    assert tr.text() == "Part A. Part B. 封住之後。" and len(n) == 2 and tr.kept_reason == {2: "sealed"}


def test_run_ends_after_idle_when_closed_without_drain(monkeypatch):
    monkeypatch.setattr(lt, "WHISPER_TR_DRAIN_SEC", 0.2)

    async def scenario():
        tr = lt.WhisperLiveTranslator("auto", translate_fn=lambda a, l: "Hi.")
        task = asyncio.create_task(tr.run())
        tr.add("你好。", audio=AUDIO)
        tr.close()
        await asyncio.wait_for(task, 2)     # 不出紀要的路徑：閒置一段時間自己結束
        return tr

    assert asyncio.run(scenario()).text() == "Hi."


def test_npu_busy_waits_before_translating():
    busy = [True]
    order = []

    def fake_tr(audio, language):
        order.append("tr")
        return "Done."

    async def scenario():
        tr = lt.WhisperLiveTranslator("auto", translate_fn=fake_tr, npu_busy=lambda: busy[0])
        task = asyncio.create_task(tr.run())
        tr.add("即時稿還在用 NPU。", audio=AUDIO)
        await asyncio.sleep(0.5)
        order.append("free")
        busy[0] = False
        tr.close()
        await tr.drain(2)
        await asyncio.wait_for(task, 2)

    asyncio.run(scenario())
    assert order == ["free", "tr"]


def test_postfix_and_invented_numbers_keep_source(monkeypatch):
    """Whisper 譯文套 postfix (編出的時間改回) 與多編數字檢查 (keep：「12萬元」譯成 $12,000 → 顯示原文)。"""
    monkeypatch.setattr(lt.tt, "INVENTED_NUMBERS_MODE", "keep")
    outs = iter(["The budget is $12,000, the ticket has been booked.",
                 "The official switch is set to be stopped at 2 p.m., expected to stop on September 4th.",
                 "The budget is 120,000 yuan."])

    async def scenario():
        tr = lt.WhisperLiveTranslator("auto", translate_fn=lambda a, l: next(outs))
        task = asyncio.create_task(tr.run())
        tr.add("預算抓12萬元，機票已經訂好了。", audio=AUDIO)
        tr.add("正式切換定在9月4日晚上，預計停機2小時。", audio=AUDIO)
        tr.add("預算抓12萬元。", audio=AUDIO)
        tr.close()
        await tr.drain(2)
        await asyncio.wait_for(task, 2)
        return tr

    tr = asyncio.run(scenario())
    assert tr.out[0] == "預算抓12萬元，機票已經訂好了。" and tr.kept_reason[0] == "invented_number"
    assert tr.out[1] == "The official switch is set to be stopped in the evening, expected to stop on September 4th."
    assert tr.out[2] == "The budget is 120,000 yuan." and tr.kept == 1


def test_postcheck_errors_do_not_stop_translation(monkeypatch):
    def boom(*a, **k):
        raise ValueError("bad number")
    monkeypatch.setattr(lt.tt, "postfix", boom)
    assert lt.WhisperLiveTranslator._postcheck("你好。", "Hello.") == ("Hello.", None)
    monkeypatch.setattr(lt.tt, "_invented_blocks", boom)
    assert lt.WhisperLiveTranslator._postcheck("你好。", "Hello.") == (None, "error")

