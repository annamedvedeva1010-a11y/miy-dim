"""Relax TV: безкоштовні повні фільми з офіційних YouTube-каналів правовласників.

Список відео каналу бере yt-dlp (без ключа YouTube API), фільм шукає в TMDB за назвою й роком,
щоб були постер, опис і рейтинг. Те, що TMDB не впізнав, не показуємо (лог каже, скільки).
Кеш відповідностей — у films_cache.json (ключ 'yt'), тож щодня шукаються лише нові відео.
Канал, який не відкрився (заблокований у PL, змінив адресу) — просто пропускається, лог про це каже.
"""
import json
import urllib.request
import re
import subprocess
import sys
import unicodedata
from difflib import SequenceMatcher

# (адреса каналу, мова звуку, мова пошуку TMDB)
CHANNELS = [
    ('https://www.youtube.com/user/FilmUaGroup/videos', 'ua', 'uk-UA'),
    ('https://www.youtube.com/user/mosfilm/videos', 'ru', 'ru-RU'),
    ('https://www.youtube.com/user/RVisionGorky/videos', 'ru', 'ru-RU'),
    ('https://www.youtube.com/user/starmedia/videos', 'ru', 'ru-RU'),          # тепер «КИНОХАБ»: фільми + серіали
    ('https://www.youtube.com/user/KinoKollekciya/videos', 'ru', 'ru-RU'),     # назви «Жанр "Назва" / 1939»
    # 19.12: ліцензована мережа Primefilms (як КИНОХАБ) + офіційний канал турецьких фільмів — російський переклад
    ('https://www.youtube.com/@Film_New/videos', 'ru', 'ru-RU'),
    ('https://www.youtube.com/@kinofilmtv6010/videos', 'ru', 'ru-RU'),
    ('https://www.youtube.com/@Films_HD/videos', 'ru', 'ru-RU'),
    ('https://www.youtube.com/@KinoRay/videos', 'ru', 'ru-RU'),
    ('https://www.youtube.com/@King-Size/videos', 'ru', 'ru-RU'),
    ('https://www.youtube.com/@Love_FILMS/videos', 'ru', 'ru-RU'),
    ('https://www.youtube.com/@best_film/videos', 'ru', 'ru-RU'),
    ('https://www.youtube.com/@PRIOR_GROUP/videos', 'ru', 'ru-RU'),
    ('https://www.youtube.com/@adventure-films/videos', 'ru', 'ru-RU'),
    ('https://www.youtube.com/@videosalon_24-7/videos', 'ru', 'ru-RU'),
    ('https://www.youtube.com/@film_films/videos', 'ru', 'ru-RU'),
    ('https://www.youtube.com/@fantasy_movies/videos', 'ru', 'ru-RU'),
    ('https://www.youtube.com/@FlamingoCinema/videos', 'ru', 'ru-RU'),
    ('https://www.youtube.com/@RussianDubbedTurkishMovies/videos', 'ru', 'ru-RU'),
    ('https://www.youtube.com/@FilmRiseMovies/videos', 'en', 'en-US'),
    ('https://www.youtube.com/@Popcornflix/videos', 'en', 'en-US'),
    ('https://www.youtube.com/@superfilmPL/videos', 'pl', 'pl-PL'),            # SUPERFILM (official), повні фільми
    ('https://www.youtube.com/@alefilmy/videos', 'pl', 'pl-PL'),               # Monolith, зараз «Zaraz wracam» — повернуться самі
    ('https://www.youtube.com/@bigtimedarmowefilmy/videos', 'pl', 'pl-PL'),
    ('https://www.youtube.com/@salakinowa/videos', 'pl', 'pl-PL'),
]
# Прибрано 19.12: LenfilmVideo (каналу більше немає), @StudioFilmoweTOR (такого каналу немає),
# @KinoSwiatVOD (лишилось 1 відео), FilmDirection1 (майже без фільмів).
PER_CHANNEL = 400        # найновіші відео каналу
MIN_SEC = 50 * 60        # повний фільм — від 50 хвилин
JUNK = r'(full\s*movie|cały\s*film|caly\s*film|film\s*pełnometrażowy|lektor\s*pl|napisy\s*pl|полный\s*фильм|' \
       r'фильм\s*целиком|повний\s*фільм|фильм|фільм|film|movie|full\s*hd|fullhd|ultra\s*hd|4k|hd|1080p|720p|' \
       r'smotret\w*|смотреть\w*|дивитис\w*|онлайн|online|бесплатно|безкоштовно|za\s*darmo|кино|кіно|official)'
SERIES = re.compile(r'(все\s*серии|усі\s*серії|всі\s*серії|\d+\s*-\s*\d+\s*сери|сезон|сериал|серіал|\bodcinek|\bepisode|\bs\d+\s*e\d+)', re.I)
EPN = re.compile(r'(\d+)\s*(?:-\s*\d+\s*)?(?:-?я\s*)?(?:серия|серія|серії|серии|odcinek|episode|ep\.?)\b', re.I)
PART = re.compile(r'(\d)\s*(?:-?я\s*)?(?:серия|серія|część|czesc|part|ч\.|часть|частина)', re.I)


def norm(s):
    s = unicodedata.normalize('NFKD', s or '').lower().replace('ё', 'е')
    s = ''.join(c for c in s if not unicodedata.combining(c))
    return re.sub(r'[^\w]+', ' ', s).strip()


def parse(title):
    """'Ирония судьбы, или С легким паром! 1 серия (FullHD, комедия, 1975 г.)' → ('Ирония судьбы или С легким паром', 1975, 1)"""
    years = re.findall(r'(?<!\d)(19[2-9]\d|20[0-3]\d)(?!\d)', title)
    m = PART.search(title)
    part = int(m.group(1)) if m else 1
    g = re.findall(r'«([^«»]{2,80})»', title)
    q = re.search(r'[«"“„]([^«»"“”„]{2,80})[»"”“]', title)
    if g and len(title.split('«')[0].split()) >= 3:
        title = g[-1]                                    # «КЛІКБЕЙТ! «Назва» Жанр» → «Назва» (рік уже взято з усієї назви)
    elif q and len(title.split(q.group(0))[0].split()) <= 4:
        title = q.group(1) + ' ' + title.split(q.group(0), 1)[1]   # «Жанр "Назва" / 1939» → «Назва / 1939»
    base = re.split(r'[\(\[\|/]| - | – | — |#', title)[0]
    base = re.split(r'(?<=\w{4})\.\s+(?=[А-ЯЁІЇЄA-Z0-9])', base)[0]                   # «Назва. Драма. Лучшие фильмы» → «Назва»
    base = PART.sub(' ', base)
    base = re.sub(JUNK, ' ', base, flags=re.I)
    base = re.sub(r'(?<!\d)(19|20)\d\d(?!\d)', ' ', base)
    base = re.sub(r'[«»"“”„:!?.,]+', ' ', base)
    base = re.sub(r'\s+', ' ', base).strip(' -–—')
    return base, (int(years[-1]) if years else None), part


def episode(title, dur=0):
    """Серіал? → (сезон, серія); 'Все серии' або відео довше 4 год → серія 0 (одне довге відео). Не серіал → None."""
    if dur > 4 * 3600 and not SERIES.search(title):
        return (1, 0)
    if not SERIES.search(title):
        return None
    se = re.search(r'(\d+)\s*(?:-?й\s*)?(?:сезон|sezon|season)', title, re.I)
    m = EPN.search(title)
    return (int(se.group(1)) if se else 1, 0 if re.search(r'вс[еі]\s*сер|усі\s*сер', title, re.I) else (int(m.group(1)) if m else 0))


TV_LANGS = {'ru-RU': {'ru', 'uk'}, 'uk-UA': {'uk', 'ru'}, 'en-US': {'en'}, 'pl-PL': {'pl'}}


def match_tv(tmdb, base, lang):
    """Серіал у TMDB за назвою: беремо лише найкращий однозначний збіг."""
    if len(base) < 2:
        return None
    good = []
    for x in ((tmdb('/search/tv', query=base, language=lang) or {}).get('results') or [])[:10]:
        sc = max(SequenceMatcher(None, norm(base), norm(x.get('name'))).ratio(),
                 SequenceMatcher(None, norm(base), norm(x.get('original_name'))).ratio())
        if sc >= 0.85 and x.get('original_language') in TV_LANGS.get(lang, {x.get('original_language')}):
            good.append((sc, x['id']))       # «Суррогатная мать» ≠ бразильський серіал: мова оригіналу має збігатися
    good.sort(reverse=True)
    if not good or (len(good) > 1 and good[1][0] == good[0][0] and good[1][1] != good[0][1]):
        return None
    return good[0][1]


def channel(url):
    try:
        r = subprocess.run([sys.executable, '-m', 'yt_dlp', '--flat-playlist', '-J', '--playlist-end', str(PER_CHANNEL),
                            '--no-warnings', '--extractor-args', 'youtubetab:approximate_date', url],
                           capture_output=True, text=True, timeout=300)
        j = json.loads(r.stdout or '{}') or {}
        if not isinstance(j, dict):
            j = {}
    except Exception as e:
        return None, str(e)[:120]
    ents = [e for e in (j.get('entries') or []) if e and e.get('id')]
    if not ents:
        return None, ((r.stderr or '').strip().splitlines() or ['порожньо'])[-1][:160]
    return ents, ''


def match(tmdb, base, year, lang):
    """Рік у назві відео — шукаємо з ним (±1). Року немає — беремо лише однозначний збіг назви:
    два різні фільми з такою назвою (ремейк) → пропускаємо. Новинки цього/минулого року на YouTube безкоштовно не бувають."""
    if len(base) < 2:
        return None
    this_year = __import__('datetime').date.today().year
    for y in ([year, None] if year else [None]):
        p = {'query': base, 'language': lang, 'include_adult': 'false'}
        if y:
            p['year'] = y
        good = []
        for x in ((tmdb('/search/movie', **p) or {}).get('results') or [])[:10]:
            ty = int((x.get('release_date') or '0000')[:4] or 0)
            if year and ty and abs(ty - year) > 1:
                continue
            if not ty or (not year and ty >= this_year - 1):   # без року в назві новинку не беремо (Одіссея, Вантаж…)
                continue
            sc = max(SequenceMatcher(None, norm(base), norm(x.get('title'))).ratio(),
                     SequenceMatcher(None, norm(base), norm(x.get('original_title'))).ratio())
            if sc >= (0.78 if year else 0.92):
                good.append((sc, x['id']))
        if good:
            if not year and len({i for _, i in good}) > 1:
                return None
            return max(good)[1]
    return None


def is_hd(vid):
    """Є обкладинка maxresdefault → відео щонайменше 720p (HD). Немає → старий розмитий запис."""
    try:
        req = urllib.request.Request(f'https://i.ytimg.com/vi/{vid}/maxresdefault.jpg', method='HEAD')
        with urllib.request.urlopen(req, timeout=10) as r:
            return 1 if r.status == 200 else 0
    except urllib.error.HTTPError as e:
        return 0 if e.code == 404 else None
    except Exception:
        return None


def collect(tmdb, cache, log):
    """→ ({tmdb_id фільму: {'yt': [...частини], 'yl', 'hd'}}, {tmdb_id серіалу: {'yt': [...серії], 'yl', 'hd'}}).
    Кожен фільм/серіал — одна мова (перший канал списку)."""
    for old in ('yt', 'yt2', 'yt3', 'yt3v'):
        cache.pop(old, None)             # старі відповідності — перерахувати (19.12: мова серіалів, рік новинок)
    yc = cache.setdefault('yt4', {})
    found, tv, stat = {}, {}, []
    for url, lang, tl in CHANNELS:
        name = url.split('/')[-2]
        try:
            one(url, lang, tl, name, yc, found, tv, stat, tmdb)
        except Exception as e:
            stat.append(f'{name}: ✕ помилка {type(e).__name__}: {e}'[:200])
    for s in stat:
        log('YouTube', s)
    hd = cache.setdefault('ythd', {})

    def hd_of(v):
        if hd.get(v) is None:
            hd[v] = is_hd(v)
        return hd[v] if hd[v] is not None else 1
    out = {}
    for tid, f in found.items():
        parts = [f['parts'][k] for k in sorted(f['parts'])]
        out[tid] = {'yt': parts[:6], 'yl': f['yl'], 'hd': hd_of(parts[0])}
    out_tv = {}
    for tid, f in tv.items():
        eps = [f['eps'][k] for k in sorted(f['eps'])]
        if len(eps) < 2 and not any(k[1] == 0 for k in f['eps']):
            continue                          # одна випадкова серія — не показуємо; «Все серии» одним відео — так
        out_tv[tid] = {'yt': eps[:60], 'yl': f['yl'], 'hd': hd_of(eps[0])}
    log(f'YouTube: фільмів разом {len(out)}, з них HD {sum(1 for o in out.values() if o["hd"])}; '
        f'серіалів {len(out_tv)}, з них HD {sum(1 for o in out_tv.values() if o["hd"])}')
    return out, out_tv


def one(url, lang, tl, name, yc, found, tv, stat, tmdb):
        ents, err = channel(url)
        if ents is None:
            stat.append(f'{name}: ✕ {err}')
            return
        n_long = n_ok = n_ser = n_ser_ok = 0
        for e in ents:
            if not isinstance(e, dict):
                continue
            title, dur, vid = e.get('title') or '', e.get('duration') or 0, e['id']
            ep = episode(title, dur)
            if ep is not None:
                if dur < 20 * 60:                      # серія — від 20 хв (мультики й уривки не беремо)
                    continue
                n_ser += 1
                c = yc.get(vid)
                if c is None:
                    base, _, _ = parse(title)
                    c = yc[vid] = {'s': match_tv(tmdb, base, tl) or 0, 'e': list(ep)}
                if not c.get('s'):
                    continue
                n_ser_ok += 1
                f = tv.setdefault(c['s'], {'eps': {}, 'yl': lang})
                if f['yl'] == lang:
                    f['eps'].setdefault(tuple(c['e']), vid)
                continue
            if dur < MIN_SEC:
                continue
            n_long += 1
            c = yc.get(vid)
            if c is None:
                base, year, part = parse(title)
                tid = match(tmdb, base, year, tl)
                c = yc[vid] = {'t': tid or 0, 'p': part}
            if not c.get('t'):
                continue
            n_ok += 1
            f = found.setdefault(c['t'], {'parts': {}, 'yl': lang})
            if f['yl'] == lang:
                f['parts'].setdefault(c.get('p', 1), vid)
        stat.append(f'{name}: відео {len(ents)}, фільмів ≥50 хв {n_long}, впізнано {n_ok}; серій {n_ser}, впізнано {n_ser_ok}')
