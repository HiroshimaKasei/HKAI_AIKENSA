"""What was said to あい-ちゃん: was her name called, what is the question, was it a はい or いいえ.

In talking mode the microphone stays open, so everything people say nearby is turned into text. Only what is
said to her may leave this module: without her name the text is dropped, not shown and not logged.
"""

from __future__ import annotations

import re
import unicodedata

# what Whisper expects to hear: whole sentences help more than a list of words (63 instead of 60 of 64 right)
HINTS = {
    "ja": "あいちゃん、今日は何本検査しましたか?品番を変えて。不良の原因は?日常点検、梱包、拘束、半入れ、"
    "型部、クリップ、社員番号、PPMS。",
    "en": "Ai-chan, how many parts did we inspect today? Change the part number. Why is it NG? Daily check, "
    "gauge, bundle, pack, clip, employee number, PPMS.",
    "id": "Ai-chan, berapa part yang diinspeksi hari ini? Ganti part. Kenapa NG? Pemeriksaan harian, "
    "gauge, klip, nomor karyawan, PPMS.",
}
# the ways Whisper writes her name, measured with four voices and noise:
# あいーちゃん, アイちゃん, AIちゃん, 愛ちゃん
_NAME = re.compile(
    r"(?:(?<![\w])|(?<=ねえ)|(?<=ねぇ)|(?<=ね)|(?<=おーい)|(?<=はい)|(?<=ヘイ)|(?<=へい))"
    r"(?:あい|アイ|愛|藍|AI|IE|I|eye|hi)[\s\-ー〜~・,、]*(?:ちゃん|チャン|chan|chang|jan)(?![a-z])",
    re.I,
)
_CALL_WORDS = re.compile(
    r"^(?:ねえ|ねぇ|ね|おーい|もしもし|ヘイ|へい|はい|hey|hi|hello|hai|halo|ok|okay)$", re.I
)
_EDGE = " 　、。,.!！?？…・-ー〜~"
# while a はい / いいえ is open
ANSWER_HINTS = {
    "ja": "はい。いいえ。はい、お願いします。いいえ、やめて。",
    "en": "Yes. No. Yes, please. No, cancel.",
    "id": "Ya. Tidak. Ya, silakan. Tidak, batal.",
}
# what Whisper invents when there is nothing to hear
_INVENTED = re.compile(
    r"ご視聴ありがとう|チャンネル登録|字幕|thank(?:s| you) for watching|terima kasih telah menonton", re.I
)
# the mix-ups seen in the trials (docs/ASSISTANT_PLAN.md §7)
_FIX = {
    "アイ検査": "AIKENSA",
    "アイケンサ": "AIKENSA",
    "愛検査": "AIKENSA",
    "金盤": "品番",
    "金番": "品番",
    "きん番": "品番",
    "ひんばん": "品番",
    "交差": "公差",
    "本校": "梱包",
    "嗨": "はい",
}
_YES = {
    "はい", "はいはい", "ok", "okay", "オーケー", "オッケー", "お願いします", "はいお願いします",
    "yes", "yesplease", "yeah", "ya", "iya", "yasilakan",
}  # fmt: skip
_NO = {
    "いいえ", "いえ", "いや", "ノー", "だめ", "ダメ", "やめて", "やめてください", "キャンセル",
    "ちがう", "違う", "違います",
    "no", "nope", "cancel", "stop", "tidak", "jangan", "batal",
}  # fmt: skip


def clean(text: str, lang: str) -> str:
    """The text with known mix-ups repaired; empty for what Whisper invents."""
    text = unicodedata.normalize("NFKC", text).strip()
    if _INVENTED.search(text):
        return ""
    if lang == "ja":
        for wrong, right in _FIX.items():
            text = text.replace(wrong, right)
    # a part number is said in pieces: 828 387 YA6A
    text = re.sub(r"(?<=\d)\s+(?=\d)", "", text)
    return re.sub(r"(?<=\d)\s*-?\s*(?=[A-Z]{1,3}\d)", "", text)


def called(text: str) -> str | None:
    """None = her name was not said. Else what was said besides it ("" = only the name)."""
    m = _NAME.search(text)
    if m is None:
        return None
    before, after = text[: m.start()].strip(_EDGE), text[m.end() :].strip(" 　、。,.!！…・-ー〜~")
    if _CALL_WORDS.match(before):
        before = ""
    return f"{before}、{after}" if before and after else before or after


def yes_no(text: str) -> bool | None:
    """Only a clear はい or いいえ and nothing else; her name may stand with it."""
    rest = called(text)
    words = re.split(rf"[{re.escape(_EDGE)}\s]+", (text if rest is None else rest).lower())
    word = "".join(dict.fromkeys(words))  # いいえ。いいえ。: once is enough
    return True if word in _YES else False if word in _NO else None
