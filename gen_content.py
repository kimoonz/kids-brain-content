# -*- coding: utf-8 -*-
"""똑똑 놀이터 — 새 문제 만들기 (부모님 PC 전용, 구글 AI Studio 무료 키)

아이는 AI 와 직접 이야기하지 않는다. 이 도구가 부모님 PC 에서 문제를 만들고 → AI 가 한 번 더 검토하고 →
앱과 같은 형식 검사(check.js)를 거친 뒤 → 미리 보기에서 부모님이 확인하면 → content.json 에 넣어 GitHub 에 올린다.
아이 폰의 앱은 다음에 켤 때 새 문제를 받아 간다.

  실행: 프로젝트 폴더의 '새문제_만들기.bat' (또는  py content\\gen_content.py)
  키:   처음 한 번 물어보고 content\\.gemini_key.txt 에 저장 (.gitignore — GitHub 에 안 올라감). 환경 변수 GEMINI_API_KEY 도 됨
  요청: 한 번 실행에 최대 10번(갈래 5개 × 만들기·검토). 무료 등급은 모델마다 하루 요청 수가 정해져 있음
  옵션: --dry (올리지 않고 미리 보기만), --n 6 (갈래·나이마다 만들 개수), --only riddles,ox
"""
import json, os, re, sys, subprocess, urllib.request, urllib.error, html, webbrowser, getpass, random, argparse, time

HERE = os.path.dirname(os.path.abspath(__file__))
CONTENT = os.path.join(HERE, 'content.json')
KEYF = os.path.join(HERE, '.gemini_key.txt')
API = 'https://generativelanguage.googleapis.com/v1beta'
PREFER = ['gemini-4-hydrogen', 'gemini-3.8-flash', 'gemini-3.7-flash', 'gemini-3.6-flash', 'gemini-3.5-flash', 'gemini-flash-latest', 'gemini-3-flash-preview', 'gemini-2.5-flash']   # 모델마다 하루 무료 한도가 따로라 여러 개를 돌려 씀
AGES = ['8살(초등 2학년쯤)', '11살(초등 5학년쯤)']
COMMON = ('너는 한국 초등학생용 학습 앱의 문제 출제자야. 받는 아이는 8살·11살 한국 아이. 조건: 맞춤법이 정확한 자연스러운 한국어, '
          '사실이 100% 맞을 것(애매하면 빼기), 폭력·무서운 내용·차별·브랜드·정치·종교 금지, 이모지는 쓰지 말 것, 글자 < > & 금지. '
          '이미 있는 문제와 겹치거나 비슷하면 안 됨.')

# 갈래마다: 안내, 응답 모양(JSON schema), 앱 형식으로 바꾸기, 검사, 이미 있는 것의 키
def S(t, **kw): d = {'type': t}; d.update(kw); return d
STR = S('STRING'); INT = S('INTEGER')
SEC = {
    'riddles': dict(name='넌센스 퀴즈', ages=False,
        ask='아이들이 웃을 만한 한국어 넌센스 퀴즈(말장난)를 {n}개 만들어. 소리 내어 말했을 때 말장난이 진짜 통해야 함. q 는 "?"로 끝나는 질문(40자 이하), a 는 짧은 답(20자 이하), why 는 말장난 설명 한 문장.',
        schema=S('ARRAY', items=S('OBJECT', properties={'q': STR, 'a': STR, 'why': STR}, required=['q', 'a', 'why'])),
        conv=lambda x: [x['q'].strip(), x['a'].strip()], key=lambda x: x[0]),
    'ox': dict(name='과학 OX', ages=True,
        ask='{age} 아이가 풀 과학·생활 상식 OX 문제를 {n}개 만들어. 맞는 문장과 틀린 문장을 반반 섞어. s 는 문장(마침표로 끝, 60자 이하), ok 는 맞으면 1 틀리면 0, why 는 쉬운 풀이 한 문장(60자 이하).',
        schema=S('ARRAY', items=S('OBJECT', properties={'s': STR, 'ok': INT, 'why': STR}, required=['s', 'ok', 'why'])),
        conv=lambda x: [x['s'].strip(), 1 if int(x['ok']) else 0, x['why'].strip()], key=lambda x: x[0]),
    'ctx': dict(name='영어 알맞은 낱말', ages=True,
        ask='{age} 아이용 영어 빈칸 문제 {n}개. s 는 빈칸 ___ 이 정확히 하나인 자연스러운 영어 문장(8살은 쉬운 낱말, 11살은 중1 수준), a 는 빈칸 정답 한 낱말, wrong 은 뜻이 안 맞는 오답 낱말 3개(정답과 달라야 하고 넣으면 문장이 분명히 어색해야 함), ko 는 완성 문장의 한국어 뜻.',
        schema=S('ARRAY', items=S('OBJECT', properties={'s': STR, 'a': STR, 'wrong': S('ARRAY', items=STR), 'ko': STR}, required=['s', 'a', 'wrong', 'ko'])),
        conv=lambda x: [x['s'].strip(), x['a'].strip(), [w.strip() for w in x['wrong']][:3], x['ko'].strip()], key=lambda x: x[0]),
    'gram': dict(name='영어 문법 빈칸', ages=True,
        ask='{age} 아이용 영어 문법 빈칸 문제 {n}개 (8살: be동사·3인칭 -s·과거형·복수형, 11살: 현재완료·비교급·to부정사·동명사·전치사 등). s 는 빈칸 ___ 하나인 문장, opts 는 보기 3개(서로 다름, 정답은 하나뿐), ans 는 정답 번호(0부터), rule 은 한국어 규칙 설명 한 줄(40자 이하).',
        schema=S('ARRAY', items=S('OBJECT', properties={'s': STR, 'opts': S('ARRAY', items=STR), 'ans': INT, 'rule': STR}, required=['s', 'opts', 'ans', 'rule'])),
        conv=lambda x: [x['s'].strip(), [o.strip() for o in x['opts']], int(x['ans']), x['rule'].strip()], key=lambda x: x[0]),
    'sent2': dict(name='영어 문장', ages=True,
        ask='{age} 아이가 낱말을 순서대로 맞춰 만들 영어 문장 {n}개. en 은 마침표·물음표·느낌표로 끝나는 자연스러운 영어 문장(8살 4~7낱말, 11살 6~11낱말), ko 는 한국어 뜻, dis 는 헷갈리게 섞을 틀린 낱말 2개(넣어도 다른 맞는 문장이 되면 안 됨).',
        schema=S('ARRAY', items=S('OBJECT', properties={'en': STR, 'ko': STR, 'dis': S('ARRAY', items=STR)}, required=['en', 'ko', 'dis'])),
        conv=lambda x: [x['en'].strip(), x['ko'].strip(), [d.strip() for d in x['dis']][:2]], key=lambda x: x[0]),
}

# check.js 와 같은 규칙 (앱 content.js 도 같은 규칙으로 거른다)
def ok_str(t, n=120): return isinstance(t, str) and t.strip() and len(t) <= n and not re.search('[<>&]', t)
def valid(sec, x):
    try:
        if sec == 'riddles': return ok_str(x[0], 60) and ok_str(x[1], 30)
        if sec == 'ox': return ok_str(x[0]) and x[1] in (0, 1) and ok_str(x[2])
        if sec == 'ctx': return ok_str(x[0], 160) and x[0].count('___') == 1 and ok_str(x[1], 24) and len(x[2]) == 3 and all(ok_str(w, 24) for w in x[2]) and x[1] not in x[2] and ok_str(x[3])
        if sec == 'gram': return ok_str(x[0], 160) and x[0].count('___') == 1 and 2 <= len(x[1]) <= 4 and len(set(x[1])) == len(x[1]) and all(ok_str(o, 24) for o in x[1]) and 0 <= x[2] < len(x[1]) and ok_str(x[3])
        if sec == 'sent2': return ok_str(x[0], 160) and re.search(r'[.?!]$', x[0].strip()) and len(x[0].split()) >= 3 and ok_str(x[1]) and len(x[2]) <= 4 and all(ok_str(w, 24) for w in x[2]) and not any(w in x[0].rstrip('.?!').split() for w in x[2])
    except Exception:
        return False
    return False

def key_get():
    k = os.environ.get('GEMINI_API_KEY', '').strip()
    if not k and os.path.exists(KEYF): k = open(KEYF, encoding='utf-8').read().strip()
    if not k:
        print('\n구글 AI Studio(aistudio.google.com) → Get API key 에서 만든 무료 키를 붙여 넣어 주세요.')
        print('(이 PC 의 content\\.gemini_key.txt 에만 저장되고 GitHub 에는 올라가지 않아요)')
        if os.environ.get('CI'): sys.exit('GEMINI_API_KEY 비밀값이 없어요 (GitHub Settings → Secrets)')
        k = getpass.getpass('키: ').strip()
        if not k: sys.exit('키가 없어서 멈춰요.')
        open(KEYF, 'w', encoding='utf-8').write(k)
    return k

def call(url, body=None, key=''):
    req = urllib.request.Request(url, data=json.dumps(body).encode('utf-8') if body is not None else None,
                                 headers={'content-type': 'application/json', 'x-goog-api-key': key})
    try:
        with urllib.request.urlopen(req, timeout=150) as r: return json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        msg = e.read().decode('utf-8', 'replace')[:300]
        raise RuntimeError(f'HTTP {e.code}: {msg}')

def pick_models(key):
    """쓸 수 있는 무료 모델을 좋은 순서로 (바쁘면 다음 것으로 넘어간다)"""
    try:
        ms = [m['name'].split('/')[-1] for m in call(API + '/models?pageSize=200', key=key).get('models', []) if 'generateContent' in m.get('supportedGenerationMethods', [])]
    except Exception as e:
        print('  모델 목록을 못 받았어요:', str(e)[:120]); ms = []
    order = [p for p in PREFER if p in ms] + [m for m in ms if m not in PREFER and 'gemini' in m and 'flash' in m and not any(x in m for x in ('image', 'tts', 'live', 'lite', 'omni', 'audio'))]
    return order or PREFER[-2:]

MODELS = []   # 지금 쓸 순서. 바쁜(503)·한도(429)·시간 초과 모델은 뒤로 보낸다
def gen(key, _model, prompt, schema):
    body = {'contents': [{'role': 'user', 'parts': [{'text': prompt}]}],
            'generationConfig': {'responseMimeType': 'application/json', 'responseSchema': schema, 'temperature': 0.9}}
    # 바쁘면(503·429·시간 초과) 다음 모델로, 모두 한 바퀴 바쁘면 잠깐 쉬었다 다시. 없는 모델(404)·안 되는 모델(400)은 목록에서 뺀다
    last, tried, waits = None, 0, 0
    while MODELS and tried < 12:
        m = MODELS[0]; tried += 1
        try:
            j = call(f'{API}/models/{m}:generateContent', body, key)
            txt = j['candidates'][0]['content']['parts'][0]['text']
            return json.loads(txt)
        except Exception as e:
            last = e; msg = str(e)
            if 'HTTP 404' in msg or ('HTTP 400' in msg and 'not supported' in msg.lower()):
                print(f'  ({m} 없음 → 목록에서 뺌)', end=' ', flush=True); MODELS.pop(0)
            elif any(x in msg for x in ('503', '429', 'timed out', '500', 'UNAVAILABLE', 'RESOURCE_EXHAUSTED')):
                MODELS.append(MODELS.pop(0))
                if tried % max(1, len(MODELS)) == 0:
                    waits += 1; print(f'  (모두 바쁨 → {20 * waits}초 쉬고 다시)', end=' ', flush=True); time.sleep(20 * waits)
                else:
                    print(f'  ({m} 바쁨 → {MODELS[0]})', end=' ', flush=True)
            else:
                print('  다시 시도:', msg[:100], end=' ', flush=True); time.sleep(4)
    raise last or RuntimeError('쓸 수 있는 모델이 없어요')

REVIEW_SCHEMA = S('ARRAY', items=S('OBJECT', properties={'i': INT, 'keep': S('BOOLEAN'), 'reason': STR}, required=['i', 'keep', 'reason']))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--n', type=int, default=6); ap.add_argument('--dry', action='store_true'); ap.add_argument('--only', default='')
    ap.add_argument('--fake', default='', help='시험용: 가짜 응답 JSON 파일 (API 안 씀)')
    ap.add_argument('--apply', action='store_true', help='지난번 미리 보기 결과(.last_gen.json)를 그대로 넣고 올리기')
    a = ap.parse_args()
    c = json.load(open(CONTENT, encoding='utf-8'))
    LAST = os.path.join(HERE, '.last_gen.json')
    if a.apply:
        if not os.path.exists(LAST): sys.exit('지난번 미리 보기 결과가 없어요. 먼저 그냥 실행해 주세요.')
        lg = json.load(open(LAST, encoding='utf-8'))
        return publish(c, {(x['s'], x['ag']): x['items'] for x in lg['added']}, lg.get('model', ''), ask=True)
    secs = [s for s in SEC if not a.only or s in a.only.split(',')]
    fake = json.load(open(a.fake, encoding='utf-8')) if a.fake else None
    key = '' if fake else key_get()
    if not fake: MODELS[:] = pick_models(key)
    model = 'fake' if fake else MODELS[0]
    print(f'\n🤖 모델: {model} · 갈래: {", ".join(SEC[s]["name"] for s in secs)} · 갈래·나이마다 {a.n}개\n')
    added, dropped, reqs = {}, [], 0
    for s in secs:
        d = SEC[s]; lists = c.get(s)
        if lists is None: continue
        targets = [0, 1] if d['ages'] else [None]
        for ag in targets:
            cur = lists[ag] if ag is not None else lists
            have = set(d['key'](x) for x in cur)
            if s == 'riddles':   # 농담(jokes)에 이미 있는 말장난도 중복으로 본다 (예: 천도복숭아, 킹콩)
                core = lambda t: re.sub(r'[^가-힣A-Za-z0-9]', '', t)
                jk = [core(j) for j in c.get('jokes', [])] + [core(r[1]) for r in cur]
                have |= {'__ans__' + a for a in jk}
            sample = json.dumps(random.sample(cur, min(12, len(cur))) + (random.sample(c.get('jokes', []), min(8, len(c.get('jokes', [])))) if s == 'riddles' else []), ensure_ascii=False)
            prompt = COMMON + '\n\n' + d['ask'].format(n=a.n, age=AGES[ag] if ag is not None else '') + f'\n\n이미 있는 문제 예시(이것과 겹치지 말 것): {sample}'
            label = d['name'] + ('' if ag is None else f' ({["8살", "11살"][ag]})')
            print(f'✏️  {label} 만드는 중…', end=' ', flush=True)
            try:
                raw = fake[s][ag if ag is not None else 0] if fake else gen(key, model, prompt, d['schema']); reqs += 0 if fake else 1
            except Exception as e:
                print('실패:', str(e)[:200]); continue
            items = []
            for x in raw if isinstance(raw, list) else []:
                try: y = d['conv'](x)
                except Exception: dropped.append((label, str(x)[:60], '형식이 맞지 않음')); continue
                if not valid(s, y): dropped.append((label, str(y)[:60], '앱 형식 검사 탈락')); continue
                dup = d['key'](y) in have or any(d['key'](y) == d['key'](z) for z in items)
                if s == 'riddles' and not dup:
                    ca = re.sub(r'[^가-힣A-Za-z0-9]', '', y[1]); dup = len(ca) >= 2 and any(ca in h[7:] for h in have if h.startswith('__ans__'))
                if dup: dropped.append((label, d['key'](y)[:60], '이미 있는 문제')); continue
                items.append(y)
            print(f'{len(items)}개 → 검토 중…', end=' ', flush=True)
            # AI 검토: 틀렸거나 애매하거나 아이에게 안 맞는 것 빼기
            if items and not fake:
                rp = ('너는 엄격한 초등학교 선생님이야. 아래 문제마다 keep(true/false)과 이유를 줘. 사실이 틀리거나 애매함, 정답이 둘 이상이거나 없음, '
                      '말장난이 안 통함, 맞춤법·영어 문법 오류, 8~11살에게 부적절, 너무 쉽거나 너무 어려움이면 false. 조금이라도 의심되면 false.\n\n'
                      + '\n'.join(f'{i}. {json.dumps(y, ensure_ascii=False)}' for i, y in enumerate(items)))
                try:
                    rv = gen(key, model, rp, REVIEW_SCHEMA); reqs += 1
                    keepset = {r['i'] for r in rv if r.get('keep')}
                    for i, y in enumerate(items):
                        if i not in keepset: dropped.append((label, d['key'](y)[:60], '검토 탈락: ' + next((r.get('reason', '') for r in rv if r.get('i') == i), '')))
                    items = [y for i, y in enumerate(items) if i in keepset]
                except Exception as e:
                    print('(검토 실패 — 이 갈래는 넣지 않아요)', str(e)[:120]); items = []
            print(f'통과 {len(items)}개')
            if items: added[(s, ag)] = items
    if not added:
        print('\n새로 넣을 문제가 없어요.'); return
    # 미리 보기
    rows = ''.join(f'<h3>{html.escape(SEC[s]["name"])}{"" if ag is None else " · " + ["8살", "11살"][ag]} ({len(v)}개)</h3><ol>' +
                   ''.join(f'<li>{html.escape(json.dumps(x, ensure_ascii=False))}</li>' for x in v) + '</ol>' for (s, ag), v in added.items())
    drop = ''.join(f'<li><b>{html.escape(l)}</b> {html.escape(t)} — {html.escape(r)}</li>' for l, t, r in dropped)
    prev = os.path.join(HERE, '..', '새문제_미리보기.html') if not os.environ.get('CI') else os.path.join(HERE, '.preview.html')
    open(prev, 'w', encoding='utf-8').write(f'<!doctype html><meta charset="utf-8"><title>새 문제 미리 보기</title><style>body{{font-family:"Malgun Gothic";max-width:900px;margin:auto;padding:16px;line-height:1.6}}li{{margin:4px 0}}.d{{color:#868e96;font-size:14px}}</style>'
                                         f'<h1>🆕 새 문제 미리 보기</h1><p>모델 {html.escape(", ".join(MODELS[:3]) or model)} · 요청 {reqs}번 · 넣을 문제 {sum(len(v) for v in added.values())}개</p>{rows}<h2>뺀 것 ({len(dropped)})</h2><ul class="d">{drop}</ul>')
    if not fake:
        if not os.environ.get('CI'):
          try: webbrowser.open('file:///' + os.path.abspath(prev).replace(os.sep, '/'))
          except Exception: pass
    json.dump({'model': model, 'added': [{'s': s_, 'ag': ag, 'items': v} for (s_, ag), v in added.items()]}, open(LAST, 'w', encoding='utf-8'), ensure_ascii=False)
    print(f'\n📄 미리 보기: {os.path.abspath(prev)}')
    if a.dry: print('(--dry: content.json 은 그대로. 이대로 넣으려면  py content\\gen_content.py --apply )'); return
    publish(c, added, model, ask=True)

def publish(c, added, model, ask=True):
    ans = 'y' if (not ask or os.environ.get('GEN_YES') == '1' or os.environ.get('CI')) else input('\n이 문제들을 넣고 GitHub 에 올릴까요? (y = 올리기 / 다른 키 = 취소): ').strip().lower()
    if os.environ.get('GEN_YES') == '1': ans = 'y'
    if ans != 'y': print('취소했어요. content.json 은 그대로예요.'); return
    for (s, ag), v in added.items():
        if ag is None: c[s] = c[s] + v
        else: c[s][ag] = c[s][ag] + v
    c['version'] = int(c.get('version', 1)) + 1
    open(CONTENT, 'w', encoding='utf-8').write(json.dumps(c, ensure_ascii=False, indent=2) + '\n')
    chk = subprocess.run(['node', os.path.join(HERE, 'check.js')], capture_output=True, text=True, encoding='utf-8')
    print(chk.stdout.strip()[-300:], chk.stderr.strip()[-300:])
    if chk.returncode != 0:
        print('❌ 형식 검사 실패 — 올리지 않아요. content.json 을 되돌려요.'); subprocess.run(['git', '-C', HERE, 'checkout', '--', 'content.json']); return
    n = sum(len(v) for v in added.values())
    subprocess.run(['git', '-C', HERE, 'add', 'content.json'])
    subprocess.run(['git', '-C', HERE, 'commit', '-q', '-m', f'content v{c["version"]}: 새 문제 {n}개 (gen_content.py, {model})'])
    p = subprocess.run(['git', '-C', HERE, 'push', '-q'], capture_output=True, text=True)
    for f in ('content.json', 'app.json'):   # jsDelivr(두 번째 받는 주소) 캐시 비우기
        try: urllib.request.urlopen('https://purge.jsdelivr.net/gh/kimoonz/kids-brain-content@main/' + f, timeout=20).read()
        except Exception: pass
    print('✅ GitHub 에 올렸어요! 아이 앱은 다음에 켤 때 새 문제를 받아요.' if p.returncode == 0 else '⚠️ push 실패: ' + p.stderr[-300:])

if __name__ == '__main__':
    try: main()
    except KeyboardInterrupt: print('\n멈췄어요.')
    if os.name == 'nt' and not os.environ.get('NO_PAUSE'): input('\n엔터를 누르면 닫혀요…')
