# -*- coding: utf-8 -*-
"""AIが音源を聞いて書いた譜面（MusicXML・1段・歌メロ＋歌の無い所の和音）を、試しの曲データにする。2026-12-13
  右手 = 譜面の音（タイはつなぐ・歌詞は入れない）／左手とカウント = いまの overdrive-a1（音源から読んだベース）のまま
使い方: python3 publish6.py <譜面.musicxml> <piano-link> <ずらす拍>
  ずらす拍 … 譜面の1小節目の頭が、レッスン版（overdrive-v1）の何拍目か。OverDrive は 12（3小節ぶん後ろ）"""
import sys, json
import xml.etree.ElementTree as ET
SRC, R, SH = sys.argv[1], sys.argv[2], float(sys.argv[3])
s = open(R + "/lesson-data-overdrive-audio.js").read(); a1 = json.loads(s[s.index("]=") + 2:s.rindex(";")])
root = ET.parse(SRC).getroot(); div = int(root.findtext(".//divisions"))
notes = []; open_ = {}
for i, b in enumerate(root.findall("part/measure")):
    pos = 0; st = 0
    for x in b.findall("note"):
        d = int(x.findtext("duration"))
        if x.find("chord") is None: st = pos; pos += d
        p = x.find("pitch")
        if p is None: continue
        mid = 12 * (1 + int(p.findtext("octave"))) + "C D EF G A B".index(p.findtext("step")) + int(p.findtext("alter", "0"))
        beat = ((i - 1) * 4 * div + st) / div if i else -d / div
        ties = [t.get("type") for t in x.findall("tie")]
        if "stop" in ties and mid in open_:
            open_[mid][2] = round(beat + SH + d / div - open_[mid][0], 4)
            if "start" not in ties: del open_[mid]
            continue
        n = [round(beat + SH, 4), mid, round(d / div, 4), 1]; notes.append(n)
        if "start" in ties: open_[mid] = n
keep = [n for n in a1["notes"] if n[3] != 1]
d = {"id": "overdrive-c1", "bars": a1["bars"], "meter": a1["meter"], "notes": sorted(keep + notes)}
end = max(n[0] + n[2] for n in notes)
if end > d["bars"] * d["meter"] + 1e-6: sys.exit("曲の終わり（%s拍）が小節数からはみ出すので書きません" % end)
open(R + "/lesson-data-overdrive-codex.js", "w").write("window.PIANO_SCORES=window.PIANO_SCORES||{};\nwindow.PIANO_SCORES[\"%s\"]=" % d["id"] + json.dumps(d, separators=(",", ":")) + ";\n")
print("右手", len(notes), "／左手とカウント", len(keep), "／最初の音", min(n[0] for n in notes), "拍／終わり", end, "拍（全体", d["bars"] * d["meter"], "拍）")
