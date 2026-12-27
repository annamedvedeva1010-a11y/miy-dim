#!/usr/bin/env python3
"""«Релакс ТВ» для додатку «Мій дім»: полиці фільмів і серіалів за настроєм.

Джерела (безкоштовно, некомерційно):
  TMDB  — каталог, українські назви й описи, постери, де дивитися в Польщі (watch providers, PL).
  OMDb  — рейтинг IMDb (кеш films_cache.json, не більше OMDB_BUDGET нових запитів за запуск).
Запуск: раз на день — Action dnipro-photos стартує частіше, тож скрипт сам виходить,
якщо films.json уже зібрано сьогодні (FORCE=1 — зібрати ще раз).
Якщо TMDB/OMDb недоступні — старий films.json лишається як є, квартири не страждають.
This product uses the TMDB API but is not endorsed or certified by TMDB.
"""
import datetime as dt
import io
import json
import os
import sys
import time
import traceback
import urllib.parse
import urllib.request
import youtube
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(ROOT)                      # корінь репо miy-dim = сайт
OUT = os.environ.get('FILMS_OUT') or os.path.join(SITE, 'films.json')
POSTERS = os.path.join(SITE, 'posters')
CACHE = os.environ.get('FILMS_CACHE') or os.path.join(SITE, '.cache', 'films_cache.json')
SEED = os.path.join(ROOT, 'seed_cache.json')

TMDB_KEY = os.environ.get('TMDB_KEY', '').strip()
OMDB_KEY = os.environ.get('OMDB_KEY', '').strip()
OMDB_BUDGET = int(os.environ.get('OMDB_BUDGET', '900'))   # безкоштовний ліміт OMDb — 1000/добу
PER_SHELF = 100
CANDIDATES = 300     # запас кандидатів у категорії; на екрані — PER_SHELF
MAX_SHELVES = 3      # один фільм — не більше ніж на двох полицях розділу
IMDB_MIN = 5000      # фільм із меншою кількістю голосів IMDb не показуємо
IMG = 'https://image.tmdb.org/t/p/w342'
DETAILS_DAYS = 3      # як часто перечитувати картку TMDB (де дивитися змінюється)
OMDB_DAYS = 30        # як часто перечитувати рейтинг IMDb

TODAY = dt.datetime.now(ZoneInfo('Europe/Warsaw')).date()
UA = {'User-Agent': 'miy-dim-relax-tv/1.0 (non-commercial family app)'}


def log(*a):
    print('[films]', *a, flush=True)


def http_json(url, headers=None, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={**UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404):
                return {'_error': e.code}
            if e.code == 429:
                time.sleep(2 + 2 * i)
        except Exception:
            time.sleep(1 + i)
    return None


def tmdb(path, **params):
    params.setdefault('language', 'uk-UA')
    headers = {}
    if len(TMDB_KEY) > 40:      # токен v4 (Bearer) замість ключа v3
        headers['Authorization'] = 'Bearer ' + TMDB_KEY
    else:
        params['api_key'] = TMDB_KEY
    j = http_json('https://api.themoviedb.org/3' + path + '?' + urllib.parse.urlencode(params), headers)
    return j if isinstance(j, dict) and '_error' not in j else None


def days_old(s):
    try:
        return (TODAY - dt.date.fromisoformat(s)).days
    except Exception:
        return 9999


# ---------- полиці ----------
# Розділ 1 (перевірочний): Фільми → Основні жанри. Далі масштабуємо на теми, документальне, серіали.
VERSION = 'genres-9-foreign'
KIDS = '16,10751'          # мультики й сімейне — низький пріоритет: у дорослі полиці не беремо


def keyword_ids(*words):
    ids = []
    for w in words:
        j = tmdb('/search/keyword', query=w, language='en-US')
        for k in (j or {}).get('results', []):
            if k.get('name', '').lower() == w:
                ids.append(str(k['id']))
                break
    return '|'.join(ids)


def shelves():
    g = lambda i, t, e, **p: {'id': i, 't': t, 'e': e, 'p': p} if p.get('with_keywords', 1) else None
    kw = keyword_ids
    ero = keyword_ids('erotic movie', 'erotica', 'erotic thriller', 'softcore')
    psy = keyword_ids('psychological thriller')
    bio = keyword_ids('biography', 'based on true story biography')
    spo = keyword_ids('sports', 'sport')
    s = [
        g('drama', 'Драми', '🎭', with_genres='18', without_genres=KIDS + ',10749'),
        g('comedy', 'Комедії', '😂', with_genres='35', without_genres=KIDS),
        g('melo', 'Мелодрами', '💔', with_genres='10749,18', without_genres=KIDS),
        g('romance', 'Романтичні', '💘', with_genres='10749', without_genres=KIDS + ',18'),
        g('ero', 'Еротичні 18+', '🔞', with_keywords=ero, minv=80) if ero else None,
        g('thriller', 'Трилери', '😱', with_genres='53', without_genres=KIDS + ',27'),
        g('psy', 'Психологічні трилери', '🧠', with_genres='53', with_keywords=psy, minv=300) if psy else None,
        g('detective', 'Детективи', '🔍', with_genres='9648', without_genres=KIDS + ',27'),
        g('crime', 'Кримінальні', '🕶', with_genres='80', without_genres=KIDS),
        g('action', 'Бойовики', '💥', with_genres='28', without_genres=KIDS),
        g('adventure', 'Пригодницькі', '🧭', with_genres='12', without_genres=KIDS),
        g('horror', 'Жахи', '👻', with_genres='27', without_genres=KIDS),
        g('scifi', 'Наукова фантастика', '🚀', with_genres='878', without_genres=KIDS),
        g('fantasy', 'Фентезі', '🐉', with_genres='14', without_genres=KIDS),
        g('history', 'Історичні', '🏛', with_genres='36', without_genres=KIDS),
        g('war', 'Військові', '🎖', with_genres='10752', without_genres=KIDS),
        g('bio', 'Біографічні', '👤', with_keywords=bio, without_genres=KIDS, minv=300) if bio else None,
        g('sport', 'Спортивні', '🏆', with_keywords=spo, without_genres=KIDS, minv=300) if spo else None,
        g('music', 'Музичні', '🎵', with_genres='10402', without_genres=KIDS),
        g('western', 'Вестерни', '🤠', with_genres='37', without_genres=KIDS, minv=300),
        # теми
        g('true', 'На реальних подіях', '📜', with_keywords=kw('based on true story', 'based on a true story'), without_genres=KIDS + ',99'),
        g('doc', 'Документальні', '🌍', with_genres='99', minv=300),
        g('disaster', 'Катастрофи', '🌋', with_keywords=kw('disaster', 'natural disaster', 'disaster movie'), without_genres=KIDS, minv=300),
        g('survival', 'Виживання', '🏔', with_keywords=kw('survival'), without_genres=KIDS + ',99', minv=300),
        g('spy', 'Шпигуни і спецслужби', '🕵', with_keywords=kw('spy', 'espionage', 'secret agent', 'cia'), without_genres=KIDS, minv=300),
        g('mafia', 'Мафія', '🎩', with_keywords=kw('mafia', 'organized crime', 'gangster'), without_genres=KIDS, minv=300),
        g('court', 'Судові справи', '⚖', with_keywords=kw('courtroom', 'trial', 'court case', 'lawyer'), without_genres=KIDS, minv=300),
        # особливі добірки
        g('top', 'Найвищий рейтинг', '🏅', without_genres=KIDS, minv=20000),
        g('boxoffice', 'Найкасовіші', '💰', without_genres=KIDS, minv=2000, sort='revenue.desc'),
        g('books', 'За книгами', '📚', with_keywords=kw('based on novel or book', 'based on novel'), without_genres=KIDS),
        g('twist', 'Несподівана розв\'язка', '🌀', with_keywords=kw('twist ending', 'plot twist'), without_genres=KIDS, minv=500),
        g('cult', 'Культові', '🕯', with_keywords=kw('cult film', 'cult classic'), without_genres=KIDS, minv=500),
        g('ua', 'Українське кіно', '🇺🇦', with_origin_country='UA', minv=15),
        g('pl', 'Польське кіно', '🇵🇱', with_origin_country='PL', minv=80),
        g('free', 'Безкоштовно в Польщі', '🆓', watch_region='PL', with_watch_monetization_types='free|ads', without_genres=KIDS, minv=300),
        g('short', 'Коротко, до 90 хв', '⏱', **{'with_runtime.lte': 90, 'with_runtime.gte': 60}, without_genres=KIDS),
        # для головної Relax TV
        g('fresh', 'Свіжі прем\'єри в PL', '🆕', region='PL', with_release_type='2|3|4', without_genres=KIDS, minv=40,
          sort='popularity.desc', **{'release_date.gte': (TODAY - dt.timedelta(days=150)).isoformat(),
                                     'release_date.lte': TODAY.isoformat()}),
        g('new', 'Новинки онлайн', '🆕', region='PL', with_release_type='4', watch_region='PL', minv=10,
          with_watch_monetization_types='flatrate|free|ads|rent|buy', without_genres=KIDS, sort='popularity.desc',
          **{'release_date.gte': (TODAY - dt.timedelta(days=60)).isoformat(), 'release_date.lte': TODAY.isoformat()}),
        g('gem', 'Неочікуване відкриття', '✨', without_genres=KIDS, minv=400, sort='vote_average.desc',
          **{'vote_count.lte': 4000, 'vote_average.gte': 7.3}),
    ]
    return [x for x in s if x]


def candidates(sh):
    """До CANDIDATES найвідоміших і найкраще оцінених фільмів категорії."""
    p = {k: v for k, v in sh['p'].items() if k not in ('minv', 'sort')}
    if sh['p'].get('sort'):
        plan = ((sh['p']['sort'], 10),)
    else:
        plan = (('vote_count.desc', 10), ('vote_average.desc', 6))
    minv = sh['p'].get('minv', 1000)
    base = {'include_adult': 'false', 'vote_count.gte': minv, **p}
    out, seen = [], set()
    for sort, pages in plan:
        for page in range(1, pages + 1):
            j = tmdb('/discover/movie', page=page, sort_by=sort, **base)
            for r in (j or {}).get('results', []):
                if r['id'] not in seen:
                    seen.add(r['id'])
                    out.append(r['id'])
            if not (j or {}).get('results') or page >= (j or {}).get('total_pages', 1):
                break
    return out[:CANDIDATES], minv


# ---------- картки ----------
ABROAD = ('UA', 'DE', 'GB', 'US', 'CZ', 'LT')   # де шукати, коли в Польщі фільму немає


def providers(wp):
    res = ((wp or {}).get('results') or {})
    pl = res.get('PL') or {}
    names = lambda d, *ks: list(dict.fromkeys(x['provider_name'] for k in ks for x in d.get(k, [])))
    w = {'s': names(pl, 'flatrate')[:6], 'f': names(pl, 'free', 'ads')[:6], 'r': names(pl, 'rent')[:6], 'b': names(pl, 'buy')[:6]}
    w = {k: v for k, v in w.items() if v}
    if w and pl.get('link'):
        w['l'] = pl['link']
    if not w:   # у Польщі немає — де законно є в інших країнах (підписка/безкоштовно)
        x = [[cc, names(res[cc], 'flatrate', 'free', 'ads')[:2]] for cc in ABROAD if res.get(cc)]
        x = [e for e in x if e[1]][:2]
        if x:
            w['x'] = x
    return w


def details(kind, tid, cache):
    key = ('m' if kind == 'movie' else 't') + str(tid)
    c = cache['d'].get(key)
    if c and days_old(c.get('d')) < DETAILS_DAYS and 'lg' in c['x']:
        return key, dict(c['x'])
    j = tmdb(f'/{kind}/{tid}', append_to_response='external_ids,watch/providers')
    if not j:
        return key, (c or {}).get('x')
    ov, ol = (j.get('overview') or '').strip(), 'uk'
    if not ov:
        en = tmdb(f'/{kind}/{tid}', language='en-US') or {}
        ov, ol = (en.get('overview') or '').strip(), 'en'
    if kind == 'movie':
        o, u, y = j.get('original_title'), j.get('title'), (j.get('release_date') or '')[:4]
        imdb = j.get('imdb_id') or (j.get('external_ids') or {}).get('imdb_id')
        extra = {'rt': j.get('runtime') or 0}
    else:
        o, u, y = j.get('original_name'), j.get('name'), (j.get('first_air_date') or '')[:4]
        imdb = (j.get('external_ids') or {}).get('imdb_id')
        extra = {'n': j.get('number_of_seasons') or 0}
    x = {'k': key[0], 'id': tid, 'o': o or u or '', 'u': u or '', 'y': y,
         'tm': round(float(j.get('vote_average') or 0), 1), 'tv': int(j.get('vote_count') or 0),
         'imdb': imdb or '', 'ov': ov[:700], 'ol': ol if ov else '',
         'g': [g['name'] for g in j.get('genres', [])][:3], 'pp': j.get('poster_path') or '',
         'lg': j.get('original_language') or '',
         'w': providers(j.get('watch/providers')), **extra}
    cache['d'][key] = {'d': TODAY.isoformat(), 'x': x}
    return key, dict(x)


class Omdb:
    def __init__(self, cache):
        self.c = cache['o']
        self.left = OMDB_BUDGET if OMDB_KEY else 0
        self.calls = 0

    def rating(self, imdb):
        if not imdb:
            return None
        c = self.c.get(imdb)
        if c and days_old(c.get('d')) < OMDB_DAYS:
            return c
        if self.left <= 0:
            return c
        self.left -= 1
        self.calls += 1
        j = http_json('https://www.omdbapi.com/?' + urllib.parse.urlencode({'i': imdb, 'apikey': OMDB_KEY}))
        if not j or j.get('Response') == 'False':
            if j and 'limit' in str(j.get('Error', '')).lower():
                log('OMDb: ліміт на сьогодні вичерпано — беру кеш')
                self.left = 0
            elif j is None:
                self.left = min(self.left, 3)   # OMDb лежить — не мучимо
            return c
        try:
            r = float(j.get('imdbRating'))
        except (TypeError, ValueError):
            r = None
        try:
            v = int(str(j.get('imdbVotes', '0')).replace(',', ''))
        except ValueError:
            v = 0
        self.c[imdb] = {'r': r, 'v': v, 'd': TODAY.isoformat()}
        return self.c[imdb]


# ---------- нагороди (Вікідані) ----------
# (id полиці, назва, емодзі, [(Q-код нагороди, перевірка англ. назви, підпис українською)])
AWARDS = [
    ('oscar', 'Оскароносні фільми', '🏆', [
        ('Q102427', 'best picture', 'Найкращий фільм'), ('Q103360', 'best director', 'Режисер'),
        ('Q103916', 'best actor', 'Актор'), ('Q103618', 'best actress', 'Актриса'),
        ('Q105304', 'international feature', 'Іноземний фільм'), ('Q106800', 'animated', 'Анімаційний фільм')]),
    ('bafta', 'BAFTA: Найкращий фільм', '🎭', [('Q139184', 'bafta', 'BAFTA: Найкращий фільм')]),
    ('cannes', 'Канни: Золота пальмова гілка', '🌴', [('Q179808', 'palme', 'Золота пальмова гілка')]),
    ('venice', 'Венеція: Золотий лев', '🦁', [('Q209459', 'golden lion', 'Золотий лев')]),
    ('berlin', 'Берлін: Золотий ведмідь', '🐻', [('Q154590', 'golden bear', 'Золотий ведмідь')]),
    ('globe', 'Золотий глобус', '🌐', [('Q1011547', 'golden globe', 'Найкращий фільм (драма)'),
                                       ('Q1257055', 'golden globe', 'Найкращий фільм (мюзикл або комедія)')]),
]


def wikidata_awards():
    """{imdb tt: [(рік, полиця, підпис)]} — переможці нагород."""
    qs = ' '.join('wd:' + q for _, _, _, aw in AWARDS for q, _, _ in aw)
    q = f"""SELECT ?aw ?awl ?imdb ?date WHERE {{
      VALUES ?aw {{ {qs} }}
      ?x p:P166 ?st. ?st ps:P166 ?aw. OPTIONAL {{ ?st pq:P585 ?date }} OPTIONAL {{ ?st pq:P1686 ?work }}
      BIND(COALESCE(?work, ?x) AS ?film) ?film wdt:P345 ?imdb. FILTER(STRSTARTS(?imdb, "tt"))
      ?aw rdfs:label ?awl FILTER(LANG(?awl) = "en") }}"""
    j = http_json('https://query.wikidata.org/sparql?' + urllib.parse.urlencode({'query': q, 'format': 'json'}),
                  {'Accept': 'application/sparql-results+json'})
    rows = ((j or {}).get('results') or {}).get('bindings') or []
    meta = {q_: (sid, chk, lab) for sid, _, _, aw in AWARDS for q_, chk, lab in aw}
    out = {}
    for r in rows:
        qid = r['aw']['value'].rsplit('/', 1)[-1]
        sid, chk, lab = meta.get(qid, (None, '', ''))
        if not sid or chk not in r['awl']['value'].lower():
            continue          # чужа нагорода (помилка в коді) — не беремо
        y = (r.get('date') or {}).get('value', '')[:4]
        if not y.isdigit():
            continue
        out.setdefault(r['imdb']['value'], set()).add((int(y), sid, lab))
    log(f'Вікідані: {len(rows)} рядків, {len(out)} фільмів-переможців')
    return {k: sorted(v, reverse=True) for k, v in out.items()}


def imdb_to_tmdb(tt, cache):
    m = cache.setdefault('tt', {})
    if tt in m:
        return m[tt]
    j = tmdb('/find/' + tt, external_source='imdb_id')
    r = ((j or {}).get('movie_results') or [None])[0]
    m[tt] = r['id'] if r else 0
    return m[tt]


def score(x):
    """Зважений рейтинг: мало голосів — тягне до середнього (захист від випадкових 9.0)."""
    if x.get('r') and x.get('rv', 0) >= 1000:
        v, r, m, c = x['rv'], x['r'], 25000, 6.8
    else:
        v, r, m, c = x.get('tv', 0), x.get('tm', 0), 1500, 6.5
    return v / (v + m) * r + m / (v + m) * c


DAILY = os.path.join(ROOT, 'state', 'daily.json')


def daily_pick(items, shelves_):
    """Добірка дня — 5 сильних фільмів різних жанрів, які можна дивитися в Польщі за підпискою/безкоштовно.
    Показаний фільм повертається не раніше ніж через 7 днів. Однакова для сайту й Telegram."""
    try:
        hist = json.load(open(DAILY, encoding='utf8'))
    except Exception:
        hist = {}
    free = lambda x: bool(x.get('yt') or (x.get('w') or {}).get('f'))
    if TODAY.isoformat() in hist and all(k in items and free(items[k]) for k in hist[TODAY.isoformat()]):
        return hist[TODAY.isoformat()]
    lim = (TODAY - dt.timedelta(days=7)).isoformat()
    recent = {k for d, ks in hist.items() if d >= lim for k in ks}
    ero = set(next((sh['ids'] for sh in shelves_ if sh['id'] == 'ero'), []))
    def sc(x):
        r, v = x.get('r') or x.get('tm') or 0, x.get('v') or 0
        s_ = v / (v + 20000) * r + 20000 / (v + 20000) * 6.8 if v else r * .92
        w = x.get('w') or {}
        return s_ + (.35 if x.get('aw') else 0) + (.3 if x.get('yt') else 0)
    import random
    rnd = random.Random(TODAY.isoformat())
    pool = sorted(((sc(x) + rnd.random() * .8, k) for k, x in items.items()
                   if k not in recent and k not in ero and x.get('p') and free(x)), reverse=True)[:60]
    out, gs, ds = [], set(), set()
    for strict in (2, 1, 0):
        for _, k in pool:
            if len(out) >= 5:
                break
            x = items[k]
            g, d = (x.get('g') or [''])[0], str(x.get('y', ''))[:3]
            if k in out or (strict >= 1 and g in gs) or (strict >= 2 and d in ds):
                continue
            out.append(k); gs.add(g); ds.add(d)
    hist[TODAY.isoformat()] = out
    hist = {d: v for d, v in hist.items() if d >= (TODAY - dt.timedelta(days=60)).isoformat()}
    os.makedirs(os.path.dirname(DAILY), exist_ok=True)
    json.dump(hist, open(DAILY, 'w', encoding='utf8'), ensure_ascii=False)
    return out


def pmap(fn, args, n=8):
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(n) as ex:
        return list(ex.map(fn, args))


# ---------- головне ----------
def main():
    if not TMDB_KEY:
        log('TMDB_KEY не задано — пропускаю')
        return
    if os.environ.get('FORCE') != '1':
        try:
            old = json.load(open(OUT, encoding='utf8'))
            if old.get('day') == TODAY.isoformat() and old.get('v') == VERSION and any(str(x.get('id', '')).startswith('yt_') for x in old.get('shelves', [])):
                log('вже оновлено сьогодні')
                return
        except Exception:
            pass
    if not tmdb('/genre/movie/list'):
        log('TMDB недоступний або ключ не підходить — films.json лишається попередній')
        return
    try:
        cache = json.load(open(CACHE, encoding='utf8'))
    except Exception:
        try:
            cache = json.load(open(SEED, encoding='utf8'))
        except Exception:
            cache = {}
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    cache.setdefault('d', {})
    cache.setdefault('o', {})
    omdb = Omdb(cache)

    shs = shelves()
    pools = pmap(candidates, shs, 4)
    try:
        aw = wikidata_awards()
    except Exception as e:
        log('Вікідані недоступні:', e)
        aw = {}
    aw_tm = {}
    for tt, wins in zip(list(aw), pmap(lambda tt: imdb_to_tmdb(tt, cache), list(aw))):
        if wins:
            aw_tm[wins] = aw[tt]
    ids = list(dict.fromkeys([t for ids_, _ in pools for t in ids_] + list(aw_tm)))
    log(f'кандидатів: {len(ids)}')
    cards = dict(pmap(lambda t: details('movie', t, cache), ids))

    # IMDb: спершу для найсильніших за TMDB, щоб ліміт OMDb ішов на тих, хто реально потрапить на екран
    order = sorted((x for x in cards.values() if x and x.get('imdb')), key=score, reverse=True)
    for x in order:
        o = omdb.rating(x['imdb'])
        if o:
            x['r'], x['rv'] = o.get('r'), o.get('v', 0)
    log(f'OMDb запитів: {omdb.calls}')

    # вузькі категорії розбирають фільми першими, широкі — потім
    used, picked = {}, {}
    for sh, (tids, minv) in sorted(zip(shs, pools), key=lambda z: len(z[1][0])):
        pool = []
        for t in tids:
            x = cards.get('m' + str(t))
            if not x or not x.get('pp'):
                continue
            if x.get('rv') and x['rv'] < min(IMDB_MIN, minv * 20):
                continue
            pool.append(x)
        pool.sort(key=score, reverse=True)
        keys = []
        for x in pool:
            k = 'm' + str(x['id'])
            if used.get(k, 0) >= MAX_SHELVES:
                continue
            used[k] = used.get(k, 0) + 1
            keys.append(k)
            if len(keys) >= PER_SHELF:
                break
        picked[sh['id']] = keys
        log(f"{sh['t']}: {len(keys)} (кандидатів {len(pool)})")

    items, out_shelves = {}, []
    for sid, t, e, _ in AWARDS:
        rows = sorted(((w[0], tid) for tid, ws in aw_tm.items() for w in ws if w[1] == sid), reverse=True)
        keys = list(dict.fromkeys('m' + str(tid) for _, tid in rows if (cards.get('m' + str(tid)) or {}).get('pp')))
        if len(keys) < 5:
            continue
        for k in keys:
            x = cards[k]
            y = {kk: v for kk, v in x.items() if kk not in ('pp', 'tv', 'rv', 'imdb') and v not in ('', None, [], {})}
            y['p'] = IMG + x['pp']
            y['v'] = x.get('rv') or x.get('tv') or 0
            items[k] = {**items.get(k, {}), **y}
            items[k].setdefault('aw', {})[sid] = [[w[0], w[2]] for w in aw_tm[x['id']] if w[1] == sid]
        out_shelves.append({'id': sid, 't': t, 'e': e, 'ids': keys, 'aw': 1})
        log(f'{t}: {len(keys)}')
    for sh in shs:
        keys = picked.get(sh['id'], [])
        if len(keys) < 5:
            continue
        for k in keys:
            x = cards[k]
            y = {kk: v for kk, v in x.items() if kk not in ('pp', 'tv', 'rv', 'imdb') and v not in ('', None, [], {})}
            y['p'] = IMG + x['pp']
            y['v'] = x.get('rv') or x.get('tv') or 0
            items[k] = {**y, **({'aw': items[k]['aw']} if k in items and 'aw' in items[k] else {})}
        out_shelves.append({'id': sh['id'], 't': sh['t'], 'e': sh['e'], 'ids': keys})

    # ---- безкоштовно на YouTube (офіційні канали) ----
    try:
        yt, ytv = youtube.collect(tmdb, cache, log)
    except Exception as e:
        log('YouTube: помилка', e)
        yt, ytv = {}, {}
    ytall = {**{'m' + str(t): y for t, y in yt.items()}, **{'t' + str(t): y for t, y in ytv.items()}}
    if ytall:
        jobs = [('movie', t) for t in yt] + [('tv', t) for t in ytv]
        for k, x in dict(pmap(lambda j: details(j[0], j[1], cache), jobs)).items():
            if x:
                cards[k] = x
        # «Зарубіжні з перекладом»: мова оригіналу не ru/uk, звук ru/ua, і лише сильні фільми (рейтинг + голоси)
        def strong(x):
            return (x.get('rv', 0) >= 5000 and (x.get('r') or 0) >= 6.4) or (x.get('tv', 0) >= 300 and (x.get('tm') or 0) >= 6.3)
        fk = sorted((k for k, y in ytall.items() if k[0] == 'm' and y['yl'] in ('ru', 'ua') and cards.get(k, {}).get('pp')
                     and cards[k].get('lg') not in ('ru', 'uk', 'be', '') and strong(cards[k])),
                    key=lambda k: score(cards[k]), reverse=True)
        for k in fk:
            x = cards[k]
            y = {kk: v for kk, v in x.items() if kk not in ('pp', 'tv', 'rv', 'imdb') and v not in ('', None, [], {})}
            y['p'] = IMG + x['pp']
            y['v'] = x.get('rv') or x.get('tv') or 0
            items[k] = {**y, **items.get(k, {})}
        if fk:
            out_shelves.append({'id': 'yt_foreign', 't': 'Зарубіжні з перекладом', 'e': '🎬', 'ids': fk})
            log(f'YouTube Зарубіжні з перекладом: {len(fk)}')
        YTS = [('ua', '🇺🇦 Українською', '🇺🇦', 'm'), ('ru', 'Російською', 'RU', 'm'), ('en', 'English', '🇬🇧', 'm'),
               ('pl', 'Po polsku', '🇵🇱', 'm'), ('tv', 'Серіали безкоштовно', '📺', 't')]
        for lang, t, e, kind in YTS:
            keys = sorted((k for k, y in ytall.items() if k[0] == kind and (kind == 't' or y['yl'] == lang)
                           and (cards.get(k) or {}).get('pp')),
                          key=lambda k: score(cards[k]), reverse=True)
            for k in keys:
                x = cards[k]
                y = {kk: v for kk, v in x.items() if kk not in ('pp', 'tv', 'rv', 'imdb') and v not in ('', None, [], {})}
                y['p'] = IMG + x['pp']
                y['v'] = x.get('rv') or x.get('tv') or 0
                items[k] = {**y, **items.get(k, {})}
            if keys:
                out_shelves.append({'id': 'yt_' + lang, 't': t, 'e': e, 'ids': keys})
                log(f'YouTube {t}: {len(keys)}')
        # «Щойно на YouTube»: що з'явилось на каналах за останні 14 днів (перший запуск — все вважаємо старим)
        seen = cache.setdefault('ytseen', {})
        first = not seen
        for k in ytall:
            seen.setdefault(k, '2000-01-01' if first else TODAY.isoformat())
        fresh = sorted((k for k in ytall if k in items and days_old(seen[k]) <= 14), key=lambda k: seen[k], reverse=True)
        if fresh:
            pos = next((i for i, z in enumerate(out_shelves) if z['id'].startswith('yt_')), len(out_shelves))
            out_shelves.insert(pos, {'id': 'yt_fresh', 't': 'Щойно на YouTube', 'e': '🆕', 'ids': fresh})
            log(f'YouTube щойно з\'явились: {len(fresh)}')
        for k, x in items.items():
            y = ytall.get(k)
            if y:
                x['yt'], x['yl'], x['hd'] = y['yt'], y['yl'], y.get('hd', 1)

    # «Новинки вже безкоштовно»: новинка, яку ми колись показували, тепер є безкоштовно (YouTube або TVP/Pluto…)
    ns = cache.setdefault('newseen', {})
    for k in next((z['ids'] for z in out_shelves if z['id'] == 'new'), []):
        ns.setdefault(k, TODAY.isoformat())
    for k in [k for k, d in ns.items() if days_old(d) > 365]:
        ns.pop(k)
    nowfree = [k for k, d in sorted(ns.items(), key=lambda kv: kv[1], reverse=True)
               if k in items and (items[k].get('yt') or (items[k].get('w') or {}).get('f'))]
    if nowfree:
        pos = next((i for i, z in enumerate(out_shelves) if z['id'].startswith('yt_')), len(out_shelves))
        out_shelves.insert(pos, {'id': 'yt_nowfree', 't': 'Новинки вже безкоштовно', 'e': '🎉', 'ids': nowfree})
        log(f'Новинки вже безкоштовно: {len(nowfree)}')

    cache['d'] = {k: v for k, v in cache['d'].items() if days_old(v.get('d')) < 30}
    cache.setdefault('tt', {})
    tmp = CACHE + '.tmp'
    json.dump(cache, open(tmp, 'w', encoding='utf8'), ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, CACHE)

    if len(out_shelves) < 4 or len(items) < 40:
        log(f'замало даних ({len(out_shelves)} полиць, {len(items)} карток) — films.json не чіпаю')
        return
    data = {'v': VERSION, 'day': TODAY.isoformat(), 'updated': TODAY.strftime('%d.%m.%Y'), 'region': 'PL',
            'section': 'Фільми', 'shelves': out_shelves, 'items': items}
    data['today'] = daily_pick(items, out_shelves)
    tmp = OUT + '.tmp'
    json.dump(data, open(tmp, 'w', encoding='utf8'), ensure_ascii=False, separators=(',', ':'))
    json.load(open(tmp, encoding='utf8'))
    os.replace(tmp, OUT)
    # постери тепер ідуть прямо з TMDB — старі локальні копії не потрібні
    if os.path.isdir(POSTERS):
        for f in os.listdir(POSTERS):
            os.remove(os.path.join(POSTERS, f))
        os.rmdir(POSTERS)
    log(f'готово: {len(out_shelves)} полиць, {len(items)} карток')


if __name__ == '__main__':
    try:
        main()
    except Exception:
        traceback.print_exc()
        log('помилка — films.json лишається попередній')
    sys.exit(0)
