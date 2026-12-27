#!/usr/bin/env python3
"""Relax TV — «Весь каталог»: велика кінобібліотека без ліміту кількості.

Щодня:
  1. Бере денний список УСІХ фільмів TMDB (files.tmdb.org, movie_ids_*.json.gz), від популярніших до маловідомих.
  2. Додає NEW_PER_DAY ще не перевірених фільмів (картка TMDB українською + де дивитися в Польщі).
  3. Оновлює REFRESH_PER_DAY найдавніше оновлених карток (рейтинг, голоси, сервіси).
  4. Пише сайт: cat/index.json, cat/<десятиліття>-<n>.json (без описів), cat/ov/<те саме>.json (описи), cat/new.json.

Фільм потрапляє в каталог, якщо він справжній: є постер, рік, опис (будь-якою мовою) і це повний метр
(від 40 хв; без тривалості — лише якщо має ≥ 50 голосів). Рейтинг — НЕ умова входу.
Нема даних — не вигадуємо: рейтинг/сервіси просто порожні.
Стан: сам каталог живе у файлах сайту cat/*.json, відкинуті ID — films/state/rej.txt.
This product uses the TMDB API but is not endorsed or certified by TMDB.
"""
import datetime as dt
import gzip
import io
import json
import os
import sys
import time
import traceback
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(ROOT)
CAT = os.path.join(SITE, 'cat')
OVD = os.path.join(CAT, 'ov')
REJ = os.path.join(ROOT, 'state', 'rej.txt')

TMDB_KEY = os.environ.get('TMDB_KEY', '').strip()
NEW_PER_DAY = int(os.environ.get('NEW_PER_DAY', '10000'))
REFRESH_PER_DAY = int(os.environ.get('REFRESH_PER_DAY', '4000'))
CHUNK = 2500          # фільмів в одному файлі (≈0,6 МБ) — телефон вантажить по шматку
OV_MAX = 420
THREADS = 10
TODAY = dt.datetime.now(ZoneInfo('Europe/Warsaw')).date()
UA = {'User-Agent': 'miy-dim-relax-tv/1.0 (non-commercial family app)'}


def log(*a):
    print('[catalog]', *a, flush=True)


def get(url, tries=4):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code == 429:
                time.sleep(2 + 3 * i)
                continue
            time.sleep(1 + i)
        except Exception:
            time.sleep(1 + i)
    return None


def tmdb(path, **p):
    b = get('https://api.themoviedb.org/3' + path + '?' + urllib.parse.urlencode({'api_key': TMDB_KEY, **p}))
    try:
        return json.loads(b) if b else None
    except ValueError:
        return None


# ---------- стан ----------
def load_catalog():
    """Каталог відновлюється з файлів сайту — окремої бази не треба."""
    items = {}
    if not os.path.isdir(CAT):
        return items
    for f in sorted(os.listdir(CAT)):
        if not f[:1].isdigit() or not f.endswith('.json'):
            continue
        try:
            rows = json.load(open(os.path.join(CAT, f), encoding='utf8'))
            ovs = {}
            if os.path.exists(os.path.join(OVD, f)):
                ovs = json.load(open(os.path.join(OVD, f), encoding='utf8'))
        except Exception:
            continue
        for x in rows:
            x['ov'] = ovs.get(x['k'], '')
            items[x['k']] = x
    return items


def load_rej():
    try:
        return set(int(l) for l in open(REJ) if l.strip())
    except Exception:
        return set()


# ---------- джерела ----------
def all_ids():
    """Усі фільми TMDB із денного експорту, від найпопулярніших."""
    for back in (1, 2, 3):
        d = TODAY - dt.timedelta(days=back)
        b = get(f'http://files.tmdb.org/p/exports/movie_ids_{d:%m_%d_%Y}.json.gz', tries=2)
        if not b:
            continue
        out = []
        for line in gzip.open(io.BytesIO(b), 'rt', encoding='utf8'):
            try:
                j = json.loads(line)
            except ValueError:
                continue
            if j.get('adult') or j.get('video'):
                continue
            out.append((j.get('popularity') or 0, j['id']))
        out.sort(reverse=True)
        log(f'експорт {d}: {len(out)} фільмів')
        return [i for _, i in out]
    log('експорт TMDB недоступний')
    return []


ABROAD = ('UA', 'DE', 'GB', 'US', 'CZ', 'LT')   # де шукати, коли в Польщі фільму немає


def providers(wp):
    res = ((wp or {}).get('results') or {})
    pl = res.get('PL') or {}
    names = lambda d, *ks: list(dict.fromkeys(x['provider_name'] for k in ks for x in d.get(k, [])))
    w = {'s': names(pl, 'flatrate')[:5], 'f': names(pl, 'free', 'ads')[:5], 'r': names(pl, 'rent')[:5], 'b': names(pl, 'buy')[:5]}
    w = {k: v for k, v in w.items() if v}
    if False:
        w['l'] = pl['link']
    if not w:   # у Польщі немає — де законно є в інших країнах (підписка/безкоштовно)
        x = [[cc, names(res[cc], 'flatrate', 'free', 'ads')[:2]] for cc in ABROAD if res.get(cc)]
        x = [e for e in x if e[1]][:2]
        if x:
            w['x'] = x
    return w


def card(tid):
    """→ ('ok', запис) | ('rej', None) | ('err', None)"""
    j = tmdb(f'/movie/{tid}', language='uk-UA', append_to_response='watch/providers')
    if j is None:
        return 'err', None
    if j.get('success') is False:
        return 'rej', None
    y = (j.get('release_date') or '')[:4]
    rt, votes = j.get('runtime') or 0, int(j.get('vote_count') or 0)
    if j.get('adult') or not j.get('poster_path') or not y.isdigit() or (rt and rt < 40) or (not rt and votes < 50):
        return 'rej', None
    ov, ol = (j.get('overview') or '').strip(), 'uk'
    if not ov:
        e = tmdb(f'/movie/{tid}', language='en-US') or {}
        ov, ol = (e.get('overview') or '').strip(), 'en'
    if not ov:
        return 'rej', None
    if len(ov) > OV_MAX:
        ov = ov[:OV_MAX].rsplit(' ', 1)[0] + '…'
    x = {'k': 'm' + str(tid), 'u': j.get('title') or '', 'o': j.get('original_title') or '', 'y': y,
         'tm': round(float(j.get('vote_average') or 0), 1), 'v': votes, 'pop': round(float(j.get('popularity') or 0), 1),
         'g': [g['id'] for g in j.get('genres', [])][:3],
         'c': [c['iso_3166_1'] for c in j.get('production_countries', [])][:2],
         'rt': rt, 'p': j['poster_path'], 'w': providers(j.get('watch/providers')),
         'ov': ov, 'd': TODAY.isoformat()}
    if ol == 'en':
        x['ol'] = 'en'
    if x['u'] == x['o']:
        x['u'] = ''
    return 'ok', {k: v for k, v in x.items() if v not in ('', None, [], {}) or k in ('k', 'p', 'y')}


def score(x):
    """Зважений рейтинг: мало голосів — тягнемо до середнього (не плутаємо випадкові 9.0 з якістю)."""
    v, r, m, c = x.get('v', 0), x.get('tm', 0), 400, 6.2
    return v / (v + m) * r + m / (v + m) * c


# ---------- вихід ----------
def write_if_changed(path, obj):
    s = json.dumps(obj, ensure_ascii=False, separators=(',', ':'))
    try:
        if open(path, encoding='utf8').read() == s:
            return False
    except Exception:
        pass
    tmp = path + '.tmp'
    open(tmp, 'w', encoding='utf8').write(s)
    json.loads(open(tmp, encoding='utf8').read())
    os.replace(tmp, path)
    return True


def decade(y):
    y = int(y)
    return 'old' if y < 1950 else str(y // 10 * 10)


def write_site(items, genres):
    os.makedirs(OVD, exist_ok=True)
    by = {}
    for x in items.values():
        by.setdefault(decade(x['y']), []).append(x)
    chunks, keep, changed = [], set(), 0
    for dec in sorted(by, key=lambda d: (d == 'old', d), reverse=True):
        rows = sorted(by[dec], key=score, reverse=True)
        for n in range(0, len(rows), CHUNK):
            part = rows[n:n + CHUNK]
            f = f'{dec}-{n // CHUNK + 1}.json'
            keep.add(f)
            changed += write_if_changed(os.path.join(CAT, f), [{k: v for k, v in x.items() if k not in ('ov', 'd')} for x in part])
            write_if_changed(os.path.join(OVD, f), {x['k']: x['ov'] for x in part if x.get('ov')})
            chunks.append({'f': f, 'dec': dec, 'n': len(part)})
            for x in part:
                x['_f'] = f
    for d in (CAT, OVD):
        for f in os.listdir(d):
            if f.endswith('.json') and f[:1].isdigit() and f not in keep:
                os.remove(os.path.join(d, f))
    countries = {}
    for x in items.values():
        for c in x.get('c', []):
            countries[c] = countries.get(c, 0) + 1
    # Нові відкриття: свіжі (3 роки), мало оцінок, але добрі перші оцінки
    yr = TODAY.year - 3
    new = sorted((x for x in items.values() if int(x['y']) >= yr and 15 <= x.get('v', 0) <= 400 and x.get('tm', 0) >= 7.0),
                 key=lambda x: (x['tm'], x['v']), reverse=True)[:300]
    write_if_changed(os.path.join(CAT, 'new.json'), [{k: v for k, v in x.items() if k != 'd'} for x in new])
    # Безкоштовні в Польщі з усього каталогу — сайт додає їх у категорії (щоб у кожній був вибір)
    free = sorted((x for x in items.values() if (x.get('w') or {}).get('f')), key=score, reverse=True)
    write_if_changed(os.path.join(CAT, 'free.json'), [{k: v for k, v in x.items() if k not in ('ov', 'd')} for x in free])
    write_if_changed(os.path.join(CAT, 'index.json'), {
        'updated': TODAY.strftime('%d.%m.%Y'), 'total': len(items), 'chunks': chunks, 'genres': genres,
        'countries': sorted(countries, key=countries.get, reverse=True)[:30],
        'img': 'https://image.tmdb.org/t/p/w342'})
    log(f'сайт: {len(items)} фільмів, {len(chunks)} файлів, змінено {changed}')


# ---------- головне ----------
def main():
    if not TMDB_KEY:
        log('TMDB_KEY не задано — пропускаю')
        return
    g = tmdb('/genre/movie/list', language='uk-UA')
    if not g:
        log('TMDB недоступний — каталог лишається вчорашній')
        return
    genres = {str(x['id']): x['name'].capitalize() for x in g.get('genres', [])}
    items, rej = load_catalog(), load_rej()
    log(f'у каталозі: {len(items)}, відкинуто раніше: {len(rej)}')

    ids = all_ids()
    known = {int(k[1:]) for k in items}
    todo = [i for i in ids if i not in known and i not in rej][:NEW_PER_DAY]
    old = sorted(items.values(), key=lambda x: x.get('d', ''))[:REFRESH_PER_DAY]
    todo += [int(x['k'][1:]) for x in old]
    log(f'нових на перевірку: {len(todo) - len(old)}, оновити: {len(old)}')

    added = errs = 0
    new_rej = []
    with ThreadPoolExecutor(THREADS) as ex:
        for tid, (st, x) in zip(todo, ex.map(card, todo)):
            if st == 'ok':
                added += ('m' + str(tid)) not in items
                items['m' + str(tid)] = x
            elif st == 'rej':
                if ('m' + str(tid)) in items:
                    del items['m' + str(tid)]
                new_rej.append(tid)
            else:
                errs += 1
    log(f'додано: {added}, відкинуто: {len(new_rej)}, помилок мережі: {errs}')
    if errs > len(todo) * 0.5 and len(todo) > 50:
        log('забагато помилок — нічого не записую')
        return
    os.makedirs(os.path.dirname(REJ), exist_ok=True)
    with open(REJ, 'a') as f:
        f.writelines(f'{i}\n' for i in new_rej if i not in rej)
    write_site(items, genres)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        traceback.print_exc()
        log('помилка — каталог лишається попередній')
    sys.exit(0)
