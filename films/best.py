"""Relax TV — «Найкраще за роками»: для кожного року топ серіалів і топ фільмів (рейтинг + голоси).
Результат: cat/best.json (папку cat/ сайт не чіпає). Тільки TMDB discover — ~250 запитів, безкоштовно."""
import json, os, sys, datetime
sys.path.insert(0, os.path.dirname(__file__))
from films import tmdb, log  # noqa: E402

OUT = os.path.join(os.path.dirname(__file__), '..', 'cat', 'best.json')
IMG = 'https://image.tmdb.org/t/p/w342'
TOP = 12
FIRST = 1970
NOW = datetime.date.today().year
MOVIE_SKIP = '16,10751'                 # мультики, сімейне
TV_SKIP = '16,10762,10763,10764,10766,10767'  # мульти, дитяче, новини, реаліті, мило, ток-шоу


def score(tm, v, m):
    return v / (v + m) * tm + m / (v + m) * 6.6


def pick(kind, year):
    cur = year >= NOW - 1
    if kind == 'movie':
        minv = 150 if year == NOW else 400 if cur else 1000 if year >= 1990 else 500
        base = {'primary_release_year': year, 'without_genres': MOVIE_SKIP}
        m = 3000
    else:
        minv = 40 if year == NOW else 120 if cur else 250 if year >= 1995 else 80
        base = {'first_air_date_year': year, 'without_genres': TV_SKIP}
        m = 800
    seen = {}
    for sort in ('vote_average.desc', 'vote_count.desc'):
        j = tmdb(f'/discover/{kind}', sort_by=sort, **{'vote_count.gte': minv}, include_adult='false', **base) or {}
        for r in j.get('results', []):
            if r.get('poster_path'):
                seen[r['id']] = r
    rows = sorted(seen.values(), key=lambda r: score(r.get('vote_average') or 0, r.get('vote_count') or 0, m), reverse=True)[:TOP]
    out = []
    for r in rows:
        t = kind == 'tv'
        ov = (r.get('overview') or '').strip()
        if len(ov) > 240:
            ov = ov[:240].rsplit(' ', 1)[0] + '…'
        x = {'k': ('t' if t else 'm') + str(r['id']), 'id': r['id'],
             'u': r.get('name' if t else 'title') or '', 'o': r.get('original_name' if t else 'original_title') or '',
             'y': str(year), 'p': IMG + r['poster_path'], 'tm': round(float(r.get('vote_average') or 0), 1),
             'v': int(r.get('vote_count') or 0), 'lg': r.get('original_language') or '', 'nw': 1}
        if ov:
            x['ov'] = ov
        out.append(x)
    return out


def main():
    if not os.environ.get('TMDB_KEY'):
        log('best: TMDB_KEY не задано')
        return
    years = []
    for y in range(NOW, FIRST - 1, -1):
        t, mv = pick('tv', y), pick('movie', y)
        if t or mv:
            years.append({'y': y, 't': t, 'm': mv})
    if len(years) < 10:
        log('best: замало даних — файл не чіпаю')
        return
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    tmp = OUT + '.tmp'
    json.dump({'updated': datetime.date.today().isoformat(), 'years': years}, open(tmp, 'w', encoding='utf8'),
              ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, OUT)
    log(f'best: {len(years)} років, {sum(len(y["t"]) + len(y["m"]) for y in years)} карток')


if __name__ == '__main__':
    main()
