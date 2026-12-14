# -*- coding: utf-8 -*-
"""AIが音源を聞いて書いた譜面（MusicXML・歌＋コーラス＋ピアノ2段）を、試しの曲データにする。2026-12-13 イマジン
  メロディ（手1）= 歌のパートだけ・1オクターブ上げる／伴奏（手2）= ピアノの上下の段。コーラスと歌詞は入れない
  12/14 みかさん「メロディーラインがどれかが分かりにくかった」「歌が始まる時のカウントがなかった」
    → 歌とピアノの右手が同じ高さ（中央値がどちらもD4）で重なっていたので、歌だけを手1にして1オクターブ上げた
    → 歌が6拍より長く休んだあとに入る所の前に、スティックのカウント（手0・高さ127）を4つ
使い方: python3 publish7.py <譜面.musicxml> <score_id> <出力.js> [歌を上げる半音・既定12] [足すカウントの始まりの拍をカンマで] [外すカウントの始まりの拍をカンマで]"""
import sys, json
import xml.etree.ElementTree as ET
SRC, SID, OUT = sys.argv[1:4]
UP = int(sys.argv[4]) if len(sys.argv) > 4 else 12   # 歌を何半音上げるか。歌がもともと高い曲（つつみ込むように＝最高音が94）は 0
root = ET.parse(SRC).getroot(); names = {p.get("id"): p.findtext("part-name") for p in root.iter("score-part")}
out = []; bars = 0
for part in root.findall("part"):
    nm = names[part.get("id")]
    if nm not in ("Voice", "Piano"): continue
    div = 1; t = 0.0; open_ = {}; ms = part.findall("measure"); bars = max(bars, len(ms))
    for m in ms:
        cur = 0.0; last = 0
        for el in m:
            if el.tag == "attributes" and el.find("divisions") is not None: div = int(el.findtext("divisions"))
            elif el.tag == "backup": cur -= int(el.findtext("duration")) / div
            elif el.tag == "forward": cur += int(el.findtext("duration")) / div
            elif el.tag == "note":
                if el.find("duration") is None: continue
                d = int(el.findtext("duration")) / div
                if el.find("chord") is not None: cur -= last
                p = el.find("pitch")
                if p is not None:
                    mid = 12 * (1 + int(p.findtext("octave"))) + "C D EF G A B".index(p.findtext("step")) + int(float(p.findtext("alter", "0")))
                    hand = 2 if nm == "Piano" else 1
                    if nm == "Voice": mid += UP
                    ties = [x.get("type") for x in el.findall("tie")]; key = (mid, hand, nm)
                    if "stop" in ties and key in open_:
                        open_[key][2] = round(t + cur + d - open_[key][0], 4)
                        if "start" not in ties: del open_[key]
                    else:
                        n = [round(t + cur, 4), mid, round(d, 4), hand]; out.append(n)
                        if "start" in ties: open_[key] = n
                cur += d; last = d
        t += 4.0
vo = sorted(n for n in out if n[3] == 1); prev = None; counts = []
for n in vo:
    if prev is None or n[0] - prev > 6:
        c0 = (n[0] // 4) * 4 - 4 if n[0] % 4 < 2 else int(n[0]) - 4   # 小節の前半で入るなら前の1小節ぶん／後半で入るなら入る拍の前4拍
        counts += [[c0 + k, 127, 0.12, 0] for k in range(4)]; print("カウント", c0, "拍から／歌の入り", n[0])
    prev = max(prev or 0, n[0] + n[2])
for c0 in [float(x) for x in (sys.argv[5].split(",") if len(sys.argv) > 5 and sys.argv[5] else [])]:   # 手で足すカウント（始まりの拍）。12/14 みかさん「カウントはAメロ前に。イントロでも歌ってるけど、歌詞のないところなので」
    if not any(c[0] == c0 for c in counts): counts += [[c0 + k, 127, 0.12, 0] for k in range(4)]; print("カウント（手で足した）", c0, "拍から")
drop = [float(x) for x in (sys.argv[6].split(",") if len(sys.argv) > 6 and sys.argv[6] else [])]   # 外すカウント（始まりの拍）。12/14 みかさん「大サビ入る前にカウント入ってるけどこれ消してください」
counts = [c for c in counts if not any(d <= c[0] < d + 4 for d in drop)]
if drop: print("カウントを外した", drop, "→ 残り", sorted({c[0] for c in counts}))
out += counts
d = {"id": SID, "bars": bars, "meter": 4, "notes": sorted(out)}
if max(n[0] + n[2] for n in out) > bars * 4 + 1e-6: sys.exit("小節からはみ出す音があるので書きません")
open(OUT, "w").write("window.PIANO_SCORES=window.PIANO_SCORES||{};\nwindow.PIANO_SCORES[\"%s\"]=" % SID + json.dumps(d, separators=(",", ":")) + ";\n")
print("小節", bars, "メロディ", sum(n[3] == 1 for n in out), "伴奏", sum(n[3] == 2 for n in out), "カウント", len(counts))
