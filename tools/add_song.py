# -*- coding: utf-8 -*-
"""耳コピ譜（Piano Sheet Converter の MusicXML）1つから、オンラインピアノに曲を1曲足す。

使い方: python3 add_song.py <譜面.xml|.musicxml|.mxl> [--name 曲名] [--key 英数字] [--audio 音源] [--no-git]
  作る物  … songs/<key>.js（音符＋コード譜＋区切り＋イントロの右手の刻み）・index.html の AUTO-SONGS の行
  python3 add_song.py --refresh-riff songs/<key>.js … できている曲にイントロの刻みだけ足し直す（2026-12-09）
  確かめ  … node --test ／ ひとりで練習のページを headless Chrome で開いてエラーが無いか（スクショも残す）
  出す    … git commit → push（GitHub Pages）。--no-git なら手元だけ
  標準出力の最後の行 … 結果の JSON（url・区切りの名前・小節数・テンポ・確かめた結果）

2026-12-09 みかさん「楽曲のデータをオンラインピアノフォルダとかに入れたら自動で作ってくれるシステム」で作った。
音符にするのは musicxml_to_lesson.py（メリークリスマス・OverDrive で使った物）。区切りの名前（イントロ・Aメロ…）は、
節（右手のいちばん上の音）とコードを区切りどうしで見比べて付ける。耳では確かめていないので、違えばみかさんの一言で直す。
"""
import sys, os, re, json, hashlib, subprocess, tempfile, zipfile, unicodedata, argparse, shutil, time, socket

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SONGS = os.path.join(REPO, 'songs')
PAGES = 'https://micarp1221git.github.io/piano-link/'
NODE = shutil.which('node') or '/usr/local/bin/node'
PUPPETEER = '/Users/shinnomika/git/multi-voice-uploader-for-member/node_modules/puppeteer'
nfc = lambda s: unicodedata.normalize('NFC', s)


def read_xml(path, tmp):
    if path.lower().endswith('.mxl'):  # 圧縮版は中の本体を取り出す
        with zipfile.ZipFile(path) as z:
            inner = [n for n in z.namelist() if n.lower().endswith(('.xml', '.musicxml')) and not n.startswith('META-INF')]
            if not inner: raise SystemExit('mxl の中に譜面がありません')
            out = os.path.join(tmp, 'score.xml')
            with open(out, 'wb') as f: f.write(z.read(inner[0]))
            return out
    out = os.path.join(tmp, 'score.xml'); shutil.copyfile(path, out); return out


def convert(xml, sid, tmp):
    js = os.path.join(tmp, 'score.js')
    r = subprocess.run([sys.executable, '-I', os.path.join(REPO, 'tools', 'musicxml_to_lesson.py'), xml, sid, js, sid],
                       capture_output=True, text=True)
    if r.returncode != 0: raise SystemExit('音符にできませんでした: ' + r.stderr.strip()[-400:])
    lines = r.stdout.strip().split('\n')
    info = json.loads(lines[0]); text = lines[1]
    score = json.loads(re.search(r'=(\{.*\});', open(js, encoding='utf-8').read().split('\n')[1]).group(1))
    return info, text.split('\\n'), score, r.stderr


# ---- 区切りに名前を付ける ----
def parse_sections(chart_lines):
    secs, bar = [], 0
    for ln in chart_lines:
        m = re.match(r'\[([^\]]*)\](.*)$', ln.strip())
        if not m: continue
        cells = [c.strip() for c in m.group(2).split('|')][1:-1]
        firsts = []
        for c in cells:
            toks = c.split()
            firsts.append(toks[0] if toks else '%')
        secs.append({'mark': m.group(1), 'start': bar, 'len': len(cells), 'cells': cells, 'firsts': firsts})
        bar += len(cells)
    return secs


def bar_chords(secs):
    out, prev = [], 'N.C.'
    for s in secs:
        for c in s['cells']:
            toks = [t for t in c.split() if t not in ('-', '%')]
            if c.strip() == '%' or not toks: out.append(prev); continue
            out.append(toks[0].split('/')[0]); prev = [t for t in c.split() if t != '-'][-1].split('/')[0]
    return out


def analyse(score, secs):
    top = {}
    for s, m, l, h in score['notes']:
        if h != 1: continue
        k = round(s * 2) / 2; top[k] = max(top.get(k, 0), m)
    chords = bar_chords(secs)
    meter = score['meter']

    def mel(a, b, n):
        A = [top.get(a * meter + i / 2) for i in range(n * meter * 2)]
        B = [top.get(b * meter + i / 2) for i in range(n * meter * 2)]
        have = sum(1 for x in A if x)
        return sum(1 for x, y in zip(A, B) if x and x == y) / have if have else 0

    def chd(a, b, n):
        return sum(1 for i in range(n) if a + i < len(chords) and b + i < len(chords) and chords[a + i] == chords[b + i]) / n if n else 0

    def sim(a, la, b, lb):
        n = min(la, lb); return 0.5 * mel(a, b, n) + 0.5 * chd(a, b, n), chd(a, b, n)

    def static(a, n):  # 右手のいちばん上が、ほぼ同じ音のまま＝節が無い（伴奏だけの間奏）
        v = [top[k] for k in top if a * meter <= k < (a + n) * meter]
        if len(v) < 4: return True
        mode = max(set(v), key=v.count)
        return v.count(mode) / len(v) >= 0.8

    def pitch(a, n):
        v = [top[k] for k in top if a * meter <= k < (a + n) * meter]
        return sum(v) / len(v) if v else 0
    return sim, static, pitch


def name_sections(score, secs):
    sim, static, pitch = analyse(score, secs)
    # 1) 1つの区切りに「前に出た2つの区切り」がつながって入っているときは、2つに分ける（例: Aメロ8小節＋Bメロ4小節）
    out = []
    for s in secs:
        done = False
        for i in range(1, len(out) - 1):
            p, q = out[i], out[i + 1]
            if p['len'] + q['len'] == s['len'] and not static(s['start'], s['len']):
                a, _ = sim(p['start'], p['len'], s['start'], p['len'])
                b, _ = sim(q['start'], q['len'], s['start'] + p['len'], q['len'])
                if a >= 0.55 and b >= 0.55:
                    out.append({'start': s['start'], 'len': p['len'], 'mark': s['mark'] + '1'})
                    out.append({'start': s['start'] + p['len'], 'len': q['len'], 'mark': s['mark'] + '2'})
                    done = True; break
        if not done: out.append({'start': s['start'], 'len': s['len'], 'mark': s['mark']})
    # 2) 節とコードが同じ区切りを、同じ仲間にする
    groups = []  # {'rep':sec, 'members':[...]}
    for i, s in enumerate(out):
        last = i == len(out) - 1
        if i == 0 and len(out) > 1: s['kind'] = 'イントロ'; continue
        if static(s['start'], s['len']): s['kind'] = 'アウトロ' if last else '間奏'; continue
        best, bs = None, 0
        for g in groups:
            r = g['rep']
            if s['len'] < r['len'] * 0.75: continue
            sc, ch = sim(r['start'], r['len'], s['start'], s['len'])
            sc = max(sc, ch if s['len'] == r['len'] and ch >= 0.9 else 0)
            if sc > bs: best, bs = g, sc
        if best and bs >= 0.55 and not (last and s['len'] > best['rep']['len'] * 1.5):
            best['members'].append(s); s['group'] = best; continue
        if last: s['kind'] = 'アウトロ'; continue
        g = {'rep': s, 'members': [s]}; groups.append(g); s['group'] = g
    # 3) 仲間に名前: 2回以上出る仲間のうち、いちばん後で初めて出たのをサビ（Aメロ→Bメロ→サビの順で出る曲が多い）。ほかは出た順に Aメロ・Bメロ…
    #    ※節の高さで選ぶと、イマジンでは Imagine all the people（Bメロ）をサビにしてしまった
    rep = [g for g in groups if len(g['members']) >= 2] or groups
    chorus = max(rep, key=lambda g: g['rep']['start']) if len(groups) >= 2 else None
    #    1回しか出ない区切りは、最初にくり返す区切りより前なら「イントロ2」、後なら Aメロ・Bメロの続きの文字（Cメロ…）。
    #    ※1回きりの短い区切りに Aメロ を取られると、本当の Aメロが Bメロ になる（メリークリスマスで試して分かった）
    letters = iter('ABCDEFGHIJKLMN')
    for g in groups:
        if g is chorus: g['name'] = 'サビ'
        elif len(g['members']) >= 2 or g in rep and rep == groups: g['name'] = next(letters) + 'メロ'
    first_rep = min((g['rep']['start'] for g in rep), default=0)
    for g in groups:
        if 'name' in g: continue
        if g['rep']['start'] < first_rep: g['name'] = 'イントロ'
        else: g['name'] = next(letters) + 'メロ'
    count, seen = {}, {}
    for s in out:
        base = s.get('kind') or s['group']['name']
        count[base] = count.get(base, 0) + 1
    for s in out:
        base = s.get('kind') or s['group']['name']
        seen[base] = seen.get(base, 0) + 1
        if base in ('イントロ', 'アウトロ', '間奏'):  # 2つ目から番号（イントロ・イントロ2）
            s['name'] = base + (str(seen[base]) if seen[base] > 1 else '')
        else:  # くり返す区切りは1から番号（Aメロ1・Aメロ2）
            s['name'] = base + (str(seen[base]) if count[base] > 1 else '')
    return out


def intro_riff(score, named):
    """イントロの右手の「和音の刻み」（1小節の中の打つ位置と長さ・和音の一番低い音）を読む。無ければ None。
    2026-12-09 みかさん（イマジン）「イントロや間奏の伴奏のままAメロに行けた方がいい。急に音数が減って肩透かし」
    → 耳コピ譜は歌うところで右手がメロディーだけになる。アプリはこの刻みを歌うところに足す（lesson-core.js の vocalRh 'riff'）。音符そのものは作らない"""
    meter = score['meter']
    intro = [s for s in named if s['name'].startswith('イントロ')]
    if not intro: return None
    s = intro[0]; pats, lows = {}, []
    for b in range(s['start'], s['start'] + s['len']):
        lo, hi = b * meter, (b + 1) * meter; on = {}
        for st, m, l, h in score['notes']:
            if h == 1 and lo - 1e-6 <= st < hi - 1e-6: on.setdefault(round(st - lo, 4), []).append((m, l))
        if len(on) < 3 or any(len(v) < 2 for v in on.values()): continue  # 和音だけで刻んでいる小節だけ
        hits = tuple(sorted((o, round(min(x[1] for x in v), 4)) for o, v in on.items()))
        pats[hits] = pats.get(hits, 0) + 1; lows += [min(x[0] for x in v) for v in on.values()]
    if not pats: return None
    best, n = max(pats.items(), key=lambda kv: kv[1])
    if n < 2: return None
    return {'hits': [list(h) for h in best], 'low': sorted(lows)[len(lows) // 2], 'from': s['name']}


def refresh_riff(path):
    """できている songs/<曲>.js に、イントロの刻み（score.riff）と右手の設定（lesson）を足し直す（曲を作り直さない）"""
    txt = open(path, encoding='utf-8').read().split('\n')
    i = next(k for k, l in enumerate(txt) if l.startswith('window.PIANO_SCORES['))
    j = next(k for k, l in enumerate(txt) if l.startswith('window.PIANO_AUTO_SONGS.push('))
    head, score = txt[i].split('=', 1); score = json.loads(score.rstrip(';'))
    song = json.loads(re.search(r'push\((\{.*\})\);', txt[j]).group(1))
    named = [{'name': x['mark'], 'start': x['start'], 'len': x['len']} for x in parse_sections(song['preset']['text'].split('\n'))]
    riff = intro_riff(score, named)
    score.pop('riff', None); song.pop('lesson', None)
    if riff: score['riff'] = riff; song['lesson'] = {'rh': 'song', 'vocalRh': 'riff'}
    txt[i] = head + '=' + json.dumps(score, ensure_ascii=False, separators=(',', ':')) + ';'
    txt[j] = 'window.PIANO_AUTO_SONGS.push(' + json.dumps(song, ensure_ascii=False, separators=(',', ':')) + ');'
    open(path, 'w', encoding='utf-8').write('\n'.join(txt))
    write_index()
    return riff


def build_text(secs, named):
    cells = [c for s in secs for c in s['cells']]
    return '\n'.join(f'[{s["name"]}] | ' + ' | '.join(cells[s['start']:s['start'] + s['len']]) + ' |' for s in named)


# ---- songs/ と index.html ----
def existing():
    got = {}
    for f in sorted(os.listdir(SONGS)) if os.path.isdir(SONGS) else []:
        if f.endswith('.js'):
            m = re.search(r'PIANO_AUTO_SONGS\.push\((\{.*\})\);', open(os.path.join(SONGS, f), encoding='utf-8').read())
            if m: d = json.loads(m.group(1)); got[d['title']] = d['key']
    return got


def make_key(title, given):
    if given: return re.sub(r'[^a-z0-9]', '', given.lower())[:24]
    if title in existing(): return existing()[title]
    a = re.sub(r'[^a-z0-9]', '', unicodedata.normalize('NFKC', title).lower())
    if len(a) >= 3: return a[:24]
    return 'k' + hashlib.md5(title.encode('utf-8')).hexdigest()[:6]


def write_index():
    p = os.path.join(REPO, 'index.html'); s = open(p, encoding='utf-8').read()
    tags = []
    for f in sorted(os.listdir(SONGS)):
        if f.endswith('.js'):
            v = hashlib.md5(open(os.path.join(SONGS, f), 'rb').read()).hexdigest()[:8]
            tags.append(f'<script src="songs/{f}?v={v}"></script>\n')
    new, n = re.subn(r'(<!-- AUTO-SONGS:[^\n]*-->\n)(.*?)(<!-- /AUTO-SONGS -->)', lambda m: m.group(1) + ''.join(tags) + m.group(3), s, flags=re.S)
    if n != 1: raise SystemExit('index.html に AUTO-SONGS の目印がありません')
    open(p, 'w', encoding='utf-8').write(new)


# ---- 確かめる ----
CHECK_JS = r'''
const puppeteer = require(process.argv[2]);
(async () => {
  const [url, shot, title] = process.argv.slice(3);
  const b = await puppeteer.launch({ headless: 'new' });
  const p = await b.newPage(); const errs = [];
  p.on('pageerror', e => errs.push(String(e))); p.on('console', m => { if (m.type() === 'error' && !/Failed to load resource|favicon|tonejs|peerjs/i.test(m.text())) errs.push(m.text()); });
  await p.setViewport({ width: 390, height: 844, deviceScaleFactor: 2, isMobile: true });
  await p.goto(url, { waitUntil: 'load', timeout: 60000 }); await p.waitForFunction(() => window.lessonPlayer && window.LessonCore, { timeout: 20000 }).catch(() => {}); await new Promise(r => setTimeout(r, 1500));
  const r = await p.evaluate(() => { const s = window.lessonPlayer && window.lessonPlayer.song; if (!s) return null; const plan = LessonCore.compile(s, {}, window.PIANO_SCORES[s.scoreId], parseChord); return { name: s.name, bars: s.bars, sections: s.sections.map(x => x.name), notes: (window.PIANO_SCORES[s.scoreId] || {notes: []}).notes.length, planNotes: plan.notes.length, planBeats: plan.total }; });
  await p.screenshot({ path: shot, fullPage: true }); await b.close();
  console.log(JSON.stringify({ errs, r, ok: !!r && r.name.startsWith(title) && r.notes > 0 && r.planNotes > 0 && errs.length === 0 }));
})().catch(e => { console.log(JSON.stringify({ errs: [String(e)], ok: false })); });
'''


def free_port():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p


def check(key, title, shot):
    t = subprocess.run([NODE, '--test', os.path.join(REPO, 'tests', 'lesson.test.cjs')], capture_output=True, text=True)
    tests_ok = t.returncode == 0
    port = free_port()
    srv = subprocess.Popen([sys.executable, '-m', 'http.server', str(port), '--bind', '127.0.0.1'], cwd=REPO,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):  # サーバーが立ち上がるまで待つ
            try: socket.create_connection(('127.0.0.1', port), timeout=0.5).close(); break
            except OSError: time.sleep(0.2)
        with tempfile.NamedTemporaryFile('w', suffix='.cjs', delete=False) as f: f.write(CHECK_JS); cj = f.name
        for attempt in range(3):  # 読み込みが途中で切れることがあるので3回まで
            r = subprocess.run([NODE, cj, PUPPETEER, f'http://127.0.0.1:{port}/?practice={key}', shot, title],
                               capture_output=True, text=True, timeout=120)
            page = json.loads((r.stdout.strip().split('\n') or ['{}'])[-1] or '{}')
            if page.get('ok'): break
        os.unlink(cj)
    finally:
        srv.kill()
    return tests_ok, page


def git(*a):
    return subprocess.run(['git', '-C', REPO] + list(a), capture_output=True, text=True)


def main():
    ap = argparse.ArgumentParser()
    if len(sys.argv) == 3 and sys.argv[1] == '--refresh-riff':  # できている曲に刻みだけ足し直す
        print(json.dumps(refresh_riff(sys.argv[2]), ensure_ascii=False)); return 0
    ap.add_argument('xml'); ap.add_argument('--name'); ap.add_argument('--key'); ap.add_argument('--audio')
    ap.add_argument('--no-git', action='store_true'); ap.add_argument('--shot')
    a = ap.parse_args()
    title = nfc(a.name or os.path.splitext(os.path.basename(a.xml))[0]).strip()[:24]
    key = make_key(title, a.key)
    sid = key + '-a1'
    tmp = tempfile.mkdtemp()
    info, chart, score, warn = convert(read_xml(a.xml, tmp), sid, tmp)
    if not score['notes']: raise SystemExit('譜面に音符がありません')
    secs = parse_sections(chart)
    named = name_sections(score, secs)
    text = build_text(secs, named)
    bpm = int(round(float(info.get('tempo') or 90)))
    bpm = min(200, max(40, bpm))
    audio_sec = None
    if a.audio and os.path.exists(a.audio):
        r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', a.audio], capture_output=True, text=True)
        try: audio_sec = round(float(r.stdout.strip()), 1)
        except ValueError: pass
    song = {'key': key, 'title': title, 'scoreId': sid, 'lessonName': f'{title}（レッスン版）',
            'preset': {'name': f'{title}（コード譜）', 'meter': score['meter'], 'bpm': bpm, 'key': 0, 'rh': 'arp', 'lh': 'w', 'text': text},
            'made': time.strftime('%Y-%m-%d %H:%M'), 'source': os.path.basename(nfc(a.xml))}
    riff = intro_riff(score, named)
    if riff:  # 歌うところも、イントロの右手の刻みを続ける（メロディーは譜面どおり）
        score['riff'] = riff; song['lesson'] = {'rh': 'song', 'vocalRh': 'riff'}
    os.makedirs(SONGS, exist_ok=True)
    with open(os.path.join(SONGS, key + '.js'), 'w', encoding='utf-8') as f:
        f.write(f'// {title}: tools/add_song.py が {song["made"]} に {song["source"]} から作った（区切りの名前は自動・耳では未確認）\n')
        f.write('window.PIANO_SCORES=window.PIANO_SCORES||{};\n')
        f.write(f'window.PIANO_SCORES[{json.dumps(sid)}]=' + json.dumps(score, ensure_ascii=False, separators=(',', ':')) + ';\n')
        f.write('window.PIANO_AUTO_SONGS=window.PIANO_AUTO_SONGS||[];\n')
        f.write('window.PIANO_AUTO_SONGS.push(' + json.dumps(song, ensure_ascii=False, separators=(',', ':')) + ');\n')
    write_index()
    shot = a.shot or os.path.join(tmp, key + '.png')
    tests_ok, page = check(key, title, shot)
    res = {'ok': tests_ok and page.get('ok', False), 'key': key, 'title': title, 'bars': score['bars'], 'meter': score['meter'],
           'bpm': bpm, 'notes': len(score['notes']), 'sections': [f"{s['name']}({s['start'] + 1}-{s['start'] + s['len']})" for s in named],
           'song_sec': round(score['bars'] * score['meter'] * 60 / bpm, 1), 'audio_sec': audio_sec,
           'tests_ok': tests_ok, 'page_errors': page.get('errs'), 'shot': shot,
           'url': PAGES + '?practice=' + key, 'warn': warn.strip()[-300:], 'pushed': False}
    if res['ok'] and not a.no_git:
        git('add', '--', f'songs/{key}.js', 'index.html')
        c = git('commit', '-m', f'{title} を足す（tools/add_song.py・{song["source"]}・{score["bars"]}小節・テンポ{bpm}）\n\n区切り: ' + ' / '.join(res['sections']))
        if c.returncode == 0 or 'nothing to commit' in c.stdout:
            p = git('push', 'origin', 'HEAD')
            res['pushed'] = p.returncode == 0
            if p.returncode != 0: res['push_err'] = p.stderr.strip()[-300:]
        else:
            res['commit_err'] = (c.stdout + c.stderr).strip()[-300:]
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
