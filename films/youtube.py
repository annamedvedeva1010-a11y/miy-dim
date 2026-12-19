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
    ('https://www.youtube.com/user/LenfilmVideo/videos', 'ru', 'ru-RU'),
    ('https://www.youtube.com/user/RVisionGorky/videos', 'ru', 'ru-RU'),
    ('https://www.youtube.com/user/starmedia/videos', 'ru', 'ru-RU'),
    ('https://www.youtube.com/user/FilmDirection1/videos', 'ru', 'ru-RU'),
    ('https://www.youtube.com/user/KinoKollekciya/videos', 'ru', 'ru-RU'),
    ('https://www.youtube.com/@FilmRiseMovies/videos', 'en', 'en-US'),
    ('https://www.youtube.com/@Popcornflix/videos', 'en', 'en-US'),
    ('https://www.youtube.com/@alefilmy/videos', 'pl', 'pl-PL'),
    ('https://www.youtube.com/@bigtimedarmowefilmy/videos', 'pl', 'pl-PL'),
    ('https://www.youtube.com/@KinoSwiatVOD/videos', 'pl', 'pl-PL'),
    ('https://www.youtube.com/@salakinowa/videos', 'pl', 'pl-PL'),
    ('https://www.youtube.com/@StudioFilmoweTOR/videos', 'pl', 'pl-PL'),
]
PER_CHANNEL = 400        # найновіші відео каналу
MIN_SEC = 50 * 60        # повний фільм — від 50 хвилин
JUNK = r'(full\s*movie|cały\s*film|caly\s*film|film\s*pełnometrażowy|lektor\s*pl|napisy\s*pl|полный\s*фильм|' \
       r'фильм\s*целиком|повний\s*фільм|фильм|фільм|film|movie|full\s*hd|fullhd|ultra\s*hd|4k|hd|1080p|720p|' \
       r'smotret\w*|смотреть\w*|дивитис\w*|онлайн|online|бесплатно|безкоштовно|za\s*darmo|кино|кіно|official)'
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
    base = re.split(r'[\(\[\|/]| - | – | — |#', title)[0]
    base = PART.sub(' ', base)
    base = re.sub(JUNK, ' ', base, flags=re.I)
    base = re.sub(r'(?<!\d)(19|20)\d\d(?!\d)', ' ', base)
    base = re.sub(r'[«»"“”„:!?.,]+', ' ', base)
    base = re.sub(r'\s+', ' ', base).strip(' -–—')
    return base, (int(years[-1]) if years else None), part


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
            if not year and (not ty or ty >= this_year - 1):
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
    """→ {tmdb_id: {'yt': [videoId, ...за частинами], 'yl': 'ru'}}, кожен фільм — одна мова (перший канал списку)."""
    cache.pop('yt', None)               # старі відповідності (до перевірки року) — перерахувати
    yc = cache.setdefault('yt2', {})
    found, stat = {}, []
    for url, lang, tl in CHANNELS:
        name = url.split('/')[-2]
        try:
            one(url, lang, tl, name, yc, found, stat, tmdb)
        except Exception as e:
            stat.append(f'{name}: ✕ помилка {type(e).__name__}: {e}'[:200])
    for s in stat:
        log('YouTube', s)
    out = {}
    hd = cache.setdefault('ythd', {})
    for tid, f in found.items():
        parts = [f['parts'][k] for k in sorted(f['parts'])]
        v = parts[0]
        if hd.get(v) is None:
            hd[v] = is_hd(v)
        out[tid] = {'yt': parts[:6], 'yl': f['yl'], 'hd': hd[v] if hd[v] is not None else 1}
    log(f'YouTube: фільмів разом {len(out)}, з них HD {sum(1 for o in out.values() if o["hd"])}')
    return out


def one(url, lang, tl, name, yc, found, stat, tmdb):
        ents, err = channel(url)
        if ents is None:
            stat.append(f'{name}: ✕ {err}')
            return
        n_long = n_ok = 0
        for e in ents:
            if not isinstance(e, dict) or (e.get('duration') or 0) < MIN_SEC:
                continue
            n_long += 1
            vid = e['id']
            c = yc.get(vid)
            if c is None:
                base, year, part = parse(e.get('title') or '')
                tid = match(tmdb, base, year, tl)
                c = yc[vid] = {'t': tid or 0, 'p': part}
            if not c['t']:
                continue
            n_ok += 1
            f = found.setdefault(c['t'], {'parts': {}, 'yl': lang})
            if f['yl'] == lang:
                f['parts'].setdefault(c.get('p', 1), vid)
        stat.append(f'{name}: відео {len(ents)}, фільмів ≥50 хв {n_long}, впізнано {n_ok}')
