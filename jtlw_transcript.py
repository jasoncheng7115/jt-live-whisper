"""逐字稿編輯（v2.35.0）：WebUI 會後改錯字、幫講者取名字、合併被拆開的講者，存檔後重產字幕與 HTML 逐字稿

逐字稿一行的格式（主程式寫的）：
    [起-迄] [◀|▶] [Speaker N] [語言] 文字          離線處理（起訖時間是量到的）
    [時:分:秒] [◀|▶] [語言] 文字                   即時模式（牆上時間）
講者取了名字之後寫成 [Speaker N：名字]：保留原本的編號（之後還能再合併、改名），會議分析與 HTML 用名字。

- 沒改到的行一字不動（照原文寫回），所以「讀進來、什麼都不改、存回去」逐位元組相同
- 存檔前比對讀取時的 SHA-256：別的程式（校正、另一個分頁）在這之間改過就不存
- 第一次存檔把原本的檔案留成 <檔名>_編輯前.txt（之後再存不覆蓋，永遠是處理完那一刻的版本）
- 字幕（.srt／.vtt）與 HTML 逐字稿：同一個資料夾有才重產；HTML 沿用原本的處理資訊（辨識引擎等）並加一行「在 WebUI 修改過」

主程式漸進拆分（specs/2026-10-14_主程式漸進拆分計劃.md）：新功能直接放成根目錄的模組，用到主程式的函式才 import。
"""
import hashlib
import html as html_mod
import os
import re
import time

_TS = r"\d{1,2}:\d{2}(?::\d{2})?"
LINE_RE = re.compile(
    rf"^\[(?P<t1>{_TS})(?:-(?P<t2>{_TS}))?\]\s*(?P<dir>[◀▶])?\s*"
    r"(?:\[Speaker (?P<spk>\d+)(?:：(?P<name>[^\]]+))?\]\s*)?"
    r"\[(?P<label>[^\]\s]{1,4})\]\s?(?P<text>.*)$")
NAME_MAX = 40
BACKUP_SUFFIX = "_編輯前.txt"
EDITED_NOTE = "逐字稿已在 WebUI 修改"


class TranscriptError(Exception):
    """給使用者看的錯誤（檔案不對、內容在這之間被改過、名字不合格）。
    message 是說明；conflict＝打開之後檔案被別人改過（WebUI 回 409）"""

    def __init__(self, message, conflict=False):
        super().__init__(message)
        self.message = message
        self.conflict = conflict


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def seconds(ts):
    sec = 0
    for p in ts.split(":"):
        sec = sec * 60 + int(p)
    return sec


def parse(text):
    """逐字稿文字 → {lines, speakers, kind}
    lines：每一行逐字稿（沒對到格式的行不列，存檔時照原文保留），id＝它在檔案裡是第幾行
    speakers：[{n, name, count}]，依編號排序
    kind：offline（每一行都有起訖時間）／live"""
    lines, spk = [], {}
    for i, raw in enumerate(text.splitlines()):
        m = LINE_RE.match(raw.rstrip("\r"))
        if not m:
            continue
        d = m.groupdict()
        n = int(d["spk"]) if d["spk"] else None
        lines.append({"id": i, "t1": d["t1"], "t2": d["t2"], "dir": d["dir"], "spk": n,
                      "name": (d["name"] or "").strip() or None, "label": d["label"], "text": d["text"]})
        if n is not None:
            s = spk.setdefault(n, {"n": n, "name": None, "count": 0})
            s["count"] += 1
            if lines[-1]["name"] and not s["name"]:
                s["name"] = lines[-1]["name"]
    kind = "offline" if lines and all(ln["t2"] for ln in lines) else "live"
    return {"lines": lines, "speakers": [spk[k] for k in sorted(spk)], "kind": kind}


def _clean_name(name):
    name = " ".join(str(name or "").split())
    if not name:
        return None
    if len(name) > NAME_MAX:
        raise TranscriptError(f"講者名字最多 {NAME_MAX} 個字：{name[:20]}…")
    if any(c in name for c in "[]") or any(ord(c) < 32 for c in name):
        raise TranscriptError(f"講者名字不可以有方括號：{name}")
    return name


def _merge_target(n, merge):
    """合併可以串起來（3→2、2→1 → 3 也到 1）；繞回自己的當成沒合併"""
    seen = {n}
    while n in merge:
        n = merge[n]
        if n in seen:
            raise TranscriptError("講者合併繞成一圈了")
        seen.add(n)
    return n


def _fmt(ln):
    ts = f"[{ln['t1']}-{ln['t2']}]" if ln["t2"] else f"[{ln['t1']}]"
    parts = [ts]
    if ln["dir"]:
        parts.append(ln["dir"])
    if ln["spk"] is not None:
        parts.append(f"[Speaker {ln['spk']}：{ln['name']}]" if ln["name"] else f"[Speaker {ln['spk']}]")
    parts.append(f"[{ln['label']}] {ln['text']}")
    return " ".join(parts)


def apply(text, edits=None, names=None, merge=None):
    """套用修改，回傳新的文字。
    edits：{行 id: 新文字}；新文字是空的＝刪掉這一行（這一段刪光了，多出來的空行一起收掉）
    names：{講者編號: 名字}；空字串＝拿掉名字（回到 Speaker N）；沒列的講者照原本的名字
    merge：{講者編號: 併到哪個編號}；併過去之後用目標講者的名字"""
    edits = {int(k): v for k, v in (edits or {}).items()}
    names = {int(k): _clean_name(v) for k, v in (names or {}).items()}
    merge = {int(k): int(v) for k, v in (merge or {}).items() if int(k) != int(v)}
    src = text.splitlines(keepends=True)
    parsed = {ln["id"]: ln for ln in parse(text)["lines"]}
    unknown = set(edits) - set(parsed)
    if unknown:
        raise TranscriptError(f"逐字稿裡沒有這幾行：{sorted(unknown)[:5]}")
    # 合併後每個講者的名字：目標講者有給名字用它的，否則用目標原本的名字
    old_names = {}
    for ln in parsed.values():
        if ln["spk"] is not None and ln["name"] and ln["spk"] not in old_names:
            old_names[ln["spk"]] = ln["name"]
    out, dropped = [], False
    for i, raw in enumerate(src):
        ln = parsed.get(i)
        if ln is None:
            out.append(raw)
            continue
        new = dict(ln)
        if i in edits:
            new["text"] = " ".join(str(edits[i]).split())
        if ln["spk"] is not None:
            new["spk"] = _merge_target(ln["spk"], merge)
            new["name"] = names[new["spk"]] if new["spk"] in names else old_names.get(new["spk"])
        if not new["text"]:
            dropped = True
            continue
        if (new["text"], new["spk"], new["name"]) == (ln["text"], ln["spk"], ln["name"]):
            out.append(raw)                                   # 沒改到：照原文
        else:
            eol = raw[len(raw.rstrip("\r\n")):] or ""
            out.append(_fmt(new) + eol)
    result = "".join(out)
    if dropped:                                               # 刪掉整段後留下的連續空行收成一行
        result = re.sub(r"\n(?:[ \t]*\r?\n){2,}", "\n\n", result).lstrip("\r\n")
    return result


def segments(text):
    """離線逐字稿 → 主程式產生字幕與 HTML 用的段落 {start, end, speaker, speaker_name, source, lines}
    同一段＝連續、時間與講者都相同的幾行（翻譯模式的原文與譯文）"""
    segs = []
    for ln in parse(text)["lines"]:
        if not ln["t2"]:
            continue
        key = (ln["t1"], ln["t2"], ln["dir"], ln["spk"])
        if segs and segs[-1]["_key"] == key:
            segs[-1]["lines"].append({"label": ln["label"], "text": ln["text"]})
            continue
        seg = {"_key": key, "start": float(seconds(ln["t1"])), "end": float(seconds(ln["t2"])),
               "speaker": ln["spk"], "speaker_name": ln["name"],
               "lines": [{"label": ln["label"], "text": ln["text"]}]}
        if ln["dir"]:
            seg["source"] = "loopback" if ln["dir"] == "◀" else "mic"
        segs.append(seg)
    for s in segs:
        del s["_key"]
    return segs


def sibling(txt_path, ext):
    return os.path.splitext(txt_path)[0] + ext


def load(txt_path):
    # newline=""：跟 save() 讀到的一模一樣（Windows 上主程式寫的逐字稿是 CRLF，轉成 \n 再算雜湊的話每次存檔都會被當成「被改過」）
    with open(txt_path, encoding="utf-8", newline="") as fh:
        text = fh.read()
    d = parse(text)
    d["sha"] = sha256_text(text)
    d["has"] = {e.lstrip("."): os.path.isfile(sibling(txt_path, e)) for e in (".srt", ".vtt", ".html")}
    d["backup"] = os.path.isfile(sibling(txt_path, "") + BACKUP_SUFFIX)
    d["audio"] = audio_of(txt_path)
    return d


def audio_of(txt_path):
    """HTML 逐字稿裡放的音訊（同一個資料夾的副本）；沒有 HTML 時找同資料夾唯一的音訊檔"""
    folder = os.path.dirname(txt_path)
    h = sibling(txt_path, ".html")
    if os.path.isfile(h):
        with open(h, encoding="utf-8", errors="replace") as fh:
            m = re.search(r'<source src="([^"]+)"', fh.read())
        if m:
            p = os.path.normpath(os.path.join(folder, html_mod.unescape(m.group(1))))
            if os.path.isfile(p) and os.path.dirname(p) == os.path.normpath(folder):
                return p
    exts = (".mp3", ".wav", ".m4a", ".flac", ".ogg", ".mp4", ".mkv", ".webm")
    cand = [f for f in os.listdir(folder or ".") if f.lower().endswith(exts)]
    return os.path.join(folder, cand[0]) if len(cand) == 1 else None


def _write(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    os.replace(tmp, path)


def _meta_with_note(old_html):
    m = re.search(r'<div class="meta">(.*?)</div>', old_html, re.S)
    if not m:
        return None
    body = re.sub(r"<br>\s*" + re.escape(EDITED_NOTE) + r"[^<]*", "", m.group(1))
    return f'<div class="meta">{body}<br>\n  {EDITED_NOTE}（{time.strftime("%Y-%m-%d %H:%M")}）</div>'


def save(txt_path, sha, edits=None, names=None, merge=None, tm=None):
    """套用修改並存檔，回傳 {sha, updated: [重產了哪些檔], notes: [沒重產的原因]}。
    tm：主程式模組（產生字幕與 HTML 用；None 時自己 import）"""
    with open(txt_path, encoding="utf-8", newline="") as fh:
        old = fh.read()
    if sha256_text(old) != sha:
        raise TranscriptError("逐字稿在你打開之後被改過了（可能是另一個分頁或正在跑的作業），請重新載入再改", conflict=True)
    new = apply(old, edits, names, merge)
    if new == old:
        return {"sha": sha, "updated": [], "notes": ["沒有任何修改"]}
    backup = sibling(txt_path, "") + BACKUP_SUFFIX
    if not os.path.exists(backup):
        _write(backup, old)
    _write(txt_path, new)
    updated, notes = [os.path.basename(txt_path)], []
    segs = segments(new)
    if parse(new)["kind"] != "offline":
        if any(os.path.isfile(sibling(txt_path, e)) for e in (".srt", ".vtt", ".html")):
            notes.append("即時逐字稿沒有起訖時間，字幕與 HTML 沒有重產")
        return {"sha": sha256_text(new), "updated": updated, "notes": notes}
    if tm is None:
        import translate_meeting as tm
    for ext, fn in ((".srt", tm._segments_to_srt), (".vtt", tm._segments_to_vtt)):
        p = sibling(txt_path, ext)
        if os.path.isfile(p):
            fn(segs, p)
            updated.append(os.path.basename(p))
    h = sibling(txt_path, ".html")
    if os.path.isfile(h):
        with open(h, encoding="utf-8", errors="replace") as fh:
            old_html = fh.read()
        audio = audio_of(txt_path)
        if not audio:
            notes.append("找不到 HTML 逐字稿用的音訊檔，HTML 沒有重產")
        else:
            info = tm._ffprobe_info(audio)
            dur = info[0] if info else (segs[-1]["end"] if segs else 0)
            tm._transcript_to_html(segs, h, audio, dur, meta_html=_meta_with_note(old_html))
            updated.append(os.path.basename(h))
    return {"sha": sha256_text(new), "updated": updated, "notes": notes}


def summary_of(txt_path):
    """同一個資料夾裡、由這份逐字稿產生的摘要（.txt），沒有回 None：時間逐字稿 → 摘要"""
    base = os.path.basename(txt_path)
    if "時間逐字稿" not in base:
        return None
    for old, new in (("_時間逐字稿", "_摘要"), ("時間逐字稿", "摘要")):
        if old in base:
            p = os.path.join(os.path.dirname(txt_path), base.replace(old, new, 1))
            if os.path.isfile(p):
                return p
    return None
