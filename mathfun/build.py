#!/usr/bin/env python3
"""Build the Math-Fun hub data: your circle of mathematicians, their lives,
places and the items on your shelves (Intelligencer, TWF) about them.

Inputs
  mathfun/people.txt            your circle (see people.example.txt)
  mi/data/items.json            decrypted Intelligencer index  (MI_KEY=... node mi/encrypt.mjs --decrypt)
  twf/data/weeks.json           decrypted TWF index
  twf/cache/week*.html          TWF texts (fetched from math.ucr.edu if missing)
Sources (cached in mathfun/cache/)
  MacTutor   biography, summary, quotations, portrait
  Wikidata   dates, places with coordinates, study/work, advisors, students, notable works
Output
  mathfun/data/hub.json  ->  encrypt with  MF_KEY=... node mathfun/encrypt.mjs
"""
import base64, hashlib, html, json, os, re, sys, time, urllib.parse, urllib.request
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
CACHE = ROOT / 'cache'
UA = {'User-Agent': 'personal-library-builder/0.1 (static site generator)'}
MT = 'https://mathshistory.st-andrews.ac.uk/Biographies/'


def fetch(url, path, data=None, headers=None):
    path = Path(path)
    if path.exists() and path.stat().st_size:
        return path.read_bytes()
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.environ.get('MF_OFFLINE'):  # use only what is cached
        if 'wikidata.org' in url: raise RuntimeError('offline: ' + url)
        return b''
    for attempt in range(6):
        try:
            req = urllib.request.Request(url, data=data, headers={**UA, **(headers or {})})
            body = urllib.request.urlopen(req, timeout=120).read()
            path.write_bytes(body)
            time.sleep(0.3)
            return body
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return b''
            time.sleep(150 if e.code == 429 else 2 + 3 * attempt)
        except Exception:
            time.sleep(2 + 3 * attempt)
    raise RuntimeError('failed: ' + url)


# ---------------------------------------------------------------- people.txt
def read_people():
    src = ROOT / 'people.txt'
    if not src.exists():
        old = ROOT / 'data' / 'hub.json'
        if old.exists():
            src.write_text(json.loads(old.read_text())['source'])
        else:
            sys.exit('mathfun/people.txt is missing (see people.example.txt)')
    out = []
    for line in src.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        mid, _, rest = line.partition('|')
        mid = mid.strip()
        p = {'id': mid, 'match': [], 'facts': [], 'region': None, 'mt': True, 'search': None, 'obs': None}
        if mid.startswith('@'):  # not on MacTutor: found on Wikidata by name (or Q-id)
            p.update(mt=False, search=mid[1:].strip())
            p['id'] = re.sub(r'\W+', '_', p['search'].split()[-1] + '_' + p['search'].split()[0]).strip('_')
        for part in rest.split(';'):
            k, _, v = part.partition('=')
            k, v = k.strip(), v.strip()
            if k == 'match':
                p['match'] = [x.strip() for x in v.split(',') if x.strip()]
            elif k == 'fact':
                p['facts'].append(v)
            elif k == 'region':
                p['region'] = v
            elif k == 'id':
                p['id'] = v
            elif k == 'obs':
                p['obs'] = v
            elif k == 'country':
                p['country'] = v
            elif k == 'skip':
                p['skip'] = [x.strip() for x in v.split(',')]
        if not p['match']:
            p['match'] = [re.sub(r'^Al-', '', p['id'].split('_')[0])]
        if p['search'] and p['search'] not in p['match'] and not p['search'].startswith('Q'):
            p['match'].append(p['search'])
        out.append(p)
    return out, src.read_text()


# ---------------------------------------------------------------- MacTutor
class Bio(HTMLParser):
    """Turn a MacTutor biography into a small whitelisted HTML string."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.links, self.skip, self.stack = [], [], 0, []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'a' and 'reference' in (a.get('class') or ''):
            self.skip += 1; self.stack.append('skip-a'); return
        if self.skip:
            if tag == 'a': self.stack.append('a')
            return
        if tag == 'a' and 'mlink' in (a.get('class') or ''):
            mid = (a.get('href') or '').strip('./').split('/')[0]
            self.links.append(mid)
            self.out.append(f'<a data-mt="{html.escape(mid)}">'); self.stack.append('a-open')
        elif tag == 'a':
            self.stack.append('a')
        elif tag == 'br':
            self.out.append('\n')
        elif tag in ('em', 'i'):
            self.out.append('<em>')
        elif tag == 'blockquote':
            self.out.append('\n<blockquote>')
        elif tag in ('sup', 'sub'):
            self.out.append(f'<{tag}>')

    def handle_endtag(self, tag):
        if tag == 'a' and self.stack:
            t = self.stack.pop()
            if t == 'skip-a': self.skip -= 1
            elif t == 'a-open': self.out.append('</a>')
            return
        if self.skip:
            return
        if tag in ('em', 'i'):
            self.out.append('</em>')
        elif tag == 'blockquote':
            self.out.append('</blockquote>\n')
        elif tag in ('sup', 'sub'):
            self.out.append(f'</{tag}>')

    def handle_data(self, d):
        if not self.skip:
            self.out.append(html.escape(d, quote=False))

    def html(self):
        text = ''.join(self.out)
        text = re.sub(r'\[\s*\]|\[\s*,?\s*\]', '', text)
        paras = [re.sub(r'\s+', ' ', p).strip() for p in re.split(r'\n\s*\n|\n(?=<blockquote>)|(?<=</blockquote>)\n', text)]
        res = []
        for p in paras:
            if not p:
                continue
            res.append(p if p.startswith('<blockquote>') else f'<p>{p}</p>')
        return '\n'.join(res)


def between(s, a, b):
    i = s.find(a)
    if i < 0: return ''
    j = s.find(b, i + len(a))
    return s[i + len(a): j if j >= 0 else None]


def plain(s):
    s = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s))).strip()
    return re.sub(r" ([,.;:!?)]|['’]s\b)", r'\1', re.sub(r'([(]) ', r'\1', s))


def mactutor(mid):
    page = fetch(MT + mid + '/', CACHE / 'mt' / f'{mid}.html').decode('utf8', 'replace')
    if not page:
        print('  ! no MacTutor page for', mid); return {}
    name = plain(between(page, '<h1>', '</h1>'))
    summary = plain(between(page, '<dt>Summary</dt>', '</dd>'))
    born = plain(between(page, '<dt>Born</dt>', '</dd>')).strip()
    died = plain(between(page, '<dt>Died</dt>', '</dd>')).strip()
    body = between(page, '<h3>Biography</h3>', '</div>\n</div>')
    p = Bio(); p.feed(body)
    thumb = fetch(MT + mid + '/thumbnail.jpg', CACHE / 'mt' / f'{mid}.jpg')
    q = fetch(MT + mid + '/quotations/', CACHE / 'mt' / f'{mid}-quotations.html').decode('utf8', 'replace')
    quotes = []
    for block in re.findall(r'<p class="quotation">(.*?)</p>', q, re.S) or re.findall(r'<blockquote[^>]*>(.*?)</blockquote>', q, re.S):
        t = plain(block)
        if 20 < len(t) < 400:
            quotes.append(t)
    return {
        'name': name, 'summary': summary, 'born_text': born, 'died_text': died,
        'bio': p.html(), 'mlinks': p.links, 'quotes': quotes[:4],
        'portrait': ('data:image/jpeg;base64,' + base64.b64encode(thumb).decode()) if thumb else None,
    }


# ---------------------------------------------------------------- Wikidata
def sparql(query, name):
    url = 'https://query.wikidata.org/sparql?' + urllib.parse.urlencode({'query': query})
    body = fetch(url, CACHE / 'wd' / f'{name}.json', headers={'Accept': 'application/sparql-results+json'})
    return json.loads(body)['results']['bindings']


def v(b, k):
    return b[k]['value'] if k in b else None


def year(s):
    if not s: return None
    m = re.match(r'(-?)(\d+)-', s)
    return (-1 if m.group(1) else 1) * int(m.group(2)) if m else None


def point(s):
    m = re.match(r'Point\(([-\d.eE]+) ([-\d.eE]+)\)', s or '')
    return (round(float(m.group(2)), 3), round(float(m.group(1)), 3)) if m else None


def resolve_qids(people):
    mt = [p['id'] for p in people if p['mt']]
    tag = hashlib.sha1('-'.join(sorted(mt)).encode()).hexdigest()[:10]
    rows = sparql('SELECT ?mt ?p WHERE { VALUES ?mt { %s } ?p wdt:P1563 ?mt }' % ' '.join(f'"{i}"' for i in mt), f'qid-{tag}')
    q = {v(b, 'mt'): v(b, 'p').rsplit('/', 1)[-1] for b in rows}
    for p in people:
        if p['mt']:
            continue
        if re.match(r'^Q\d+$', p['search']):
            q[p['id']] = p['search']; continue
        url = 'https://www.wikidata.org/w/api.php?' + urllib.parse.urlencode(
            {'action': 'wbsearchentities', 'search': p['search'], 'language': 'en', 'type': 'item', 'limit': 5, 'format': 'json'})
        try:
            hits = json.loads(fetch(url, CACHE / 'wd' / f"search-{p['id']}.json"))['search']
        except RuntimeError:
            print('  ! Wikidata search unavailable now, skipped:', p['search']); continue
        hit = next((h for h in hits if re.search(r'mathemat|topolog|physic|logic', h.get('description', ''), re.I)), hits[0] if hits else None)
        if hit:
            q[p['id']] = hit['id']
            print(f"  {p['search']} -> {hit['id']} ({hit.get('description', '')})")
        else:
            print('  ! not found on Wikidata:', p['search'])
    return q


def wikidata(qids):
    ids = list(qids)
    key = '-'.join(sorted(f'{i}={qids[i]}' for i in ids))
    tag = hashlib.sha1(key.encode()).hexdigest()[:10]
    vals = ' '.join(f'("{i}" wd:{qids[i]})' for i in ids)
    base = sparql(f'''
SELECT ?mt ?p ?pLabel ?desc ?birth ?death ?bpLabel ?bc ?bcountryLabel ?cs1 ?cs2 ?dpLabel ?dc WHERE {{
  VALUES (?mt ?p) {{ {vals} }}
  OPTIONAL {{ ?p wdt:P569 ?birth }} OPTIONAL {{ ?p wdt:P570 ?death }}
  OPTIONAL {{ ?p schema:description ?desc FILTER(lang(?desc) = "en") }}
  OPTIONAL {{ ?p wdt:P19 ?bp . OPTIONAL {{ ?bp wdt:P625 ?bc }} OPTIONAL {{ ?bp p:P17 ?cs . ?cs ps:P17 ?bcountry . OPTIONAL {{ ?cs pq:P580 ?cs1 }} OPTIONAL {{ ?cs pq:P582 ?cs2 }} }} }}
  OPTIONAL {{ ?p wdt:P20 ?dp . OPTIONAL {{ ?dp wdt:P625 ?dc }} }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
}}''', f'base-{tag}')
    places = sparql(f'''
SELECT ?mt ?kind ?orgLabel ?cityLabel ?coord ?start ?end WHERE {{
  VALUES (?mt ?p) {{ {vals} }}
  {{ ?p p:P108 ?st . ?st ps:P108 ?org . BIND("work" AS ?kind) }}
  UNION {{ ?p p:P69 ?st . ?st ps:P69 ?org . BIND("study" AS ?kind) }}
  UNION {{ ?p p:P551 ?st . ?st ps:P551 ?org . BIND("lived" AS ?kind) }}
  OPTIONAL {{ ?st pq:P580 ?start }} OPTIONAL {{ ?st pq:P582 ?end }}
  OPTIONAL {{ ?org wdt:P625 ?c1 }}
  OPTIONAL {{ ?org wdt:P131 ?city . OPTIONAL {{ ?city wdt:P625 ?c3 }} }}
  OPTIONAL {{ ?org wdt:P159 ?hq . ?hq wdt:P625 ?c2 }}
  BIND(COALESCE(?c1, ?c2, ?c3) AS ?coord)
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
}}''', f'places-{tag}')
    rel = sparql(f'''
SELECT ?mt ?rel ?oLabel ?omt WHERE {{
  VALUES (?mt ?p) {{ {vals} }}
  {{ ?p wdt:P184 ?o . BIND("advisor" AS ?rel) }} UNION {{ ?p wdt:P185 ?o . BIND("student" AS ?rel) }}
  UNION {{ ?o wdt:P184 ?p . BIND("student" AS ?rel) }} UNION {{ ?o wdt:P185 ?p . BIND("advisor" AS ?rel) }}
  UNION {{ ?p wdt:P800 ?o . BIND("work" AS ?rel) }}
  OPTIONAL {{ ?o wdt:P1563 ?omt }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
}}''', f'rel-{tag}')

    out = {i: {'places': [], 'advisors': {}, 'students': {}, 'works': set()} for i in ids}
    for b in base:
        d = out[v(b, 'mt')]
        d.setdefault('qid', v(b, 'p').rsplit('/', 1)[-1])
        d.setdefault('label', v(b, 'pLabel'))
        if v(b, 'desc'): d.setdefault('desc', v(b, 'desc'))
        if v(b, 'birth'): d.setdefault('born', year(v(b, 'birth'))); d.setdefault('born_date', v(b, 'birth')[:10])
        if v(b, 'death'): d.setdefault('died', year(v(b, 'death'))); d.setdefault('died_date', v(b, 'death')[:10])
        if v(b, 'bcountryLabel'):
            d.setdefault('countries', set()).add((v(b, 'bcountryLabel'), year(v(b, 'cs1')), year(v(b, 'cs2'))))
        for kind, lab, c in (('born', 'bpLabel', 'bc'), ('died', 'dpLabel', 'dc')):
            pt = point(v(b, c))
            if pt and not any(p['kind'] == kind for p in d['places']):
                d['places'].append({'kind': kind, 'name': v(b, lab), 'lat': pt[0], 'lon': pt[1]})
    seen = set()
    for b in places:
        pt = point(v(b, 'coord'))
        if not pt: continue
        k = (v(b, 'mt'), v(b, 'kind'), v(b, 'orgLabel'))
        if k in seen: continue
        seen.add(k)
        name = k[2] if not re.match(r'^Q\d+$', k[2] or 'Q') else v(b, 'cityLabel')
        if not name or re.match(r'^Q\d+$', name): continue
        out[k[0]]['places'].append({
            'kind': k[1], 'name': name, 'city': v(b, 'cityLabel'),
            'lat': pt[0], 'lon': pt[1], 'from': year(v(b, 'start')), 'to': year(v(b, 'end'))})
    for b in rel:
        d, r, lab = out[v(b, 'mt')], v(b, 'rel'), v(b, 'oLabel')
        if r == 'work':
            if lab and not re.match(r'^Q\d+$', lab): d['works'].add(lab)
        else:
            if lab and re.match(r'^Q\d+$', lab):
                if not v(b, 'omt'): continue
                lab = v(b, 'omt').replace('_', ' ')
            (d['advisors'] if r == 'advisor' else d['students'])[lab] = v(b, 'omt')
    for d in out.values():
        cs, born = d.pop('countries', set()), d.get('born')
        if not cs: continue
        then = [c for c, a, z in cs if born is not None and (a is not None or z is not None)
                and (a is None or a <= born) and (z is None or born <= z)]
        now = [c for c, a, z in cs if z is None]
        d['country'] = (then or now or [c for c, _, _ in cs])[0]
        d['country_now'] = (now or [d['country']])[0]
    return out


OLD_NAMES = [('Kaliningrad', None, 1946, 'Königsberg'), ('Saint Petersburg', 1914, 1924, 'Petrograd'),
             ('Saint Petersburg', 1924, 1991, 'Leningrad'), ('Volgograd', 1925, 1961, 'Stalingrad'),
             ('Nizhny Novgorod', 1932, 1990, 'Gorky'), ('Yekaterinburg', 1924, 1991, 'Sverdlovsk'),
             ('Wrocław', None, 1945, 'Breslau'), ('Gdańsk', None, 1945, 'Danzig'), ('Chemnitz', 1953, 1990, 'Karl-Marx-Stadt')]


def historical_name(name, y):
    if not name or y is None: return name
    for now, a, z, old in OLD_NAMES:
        if now in name and (a is None or a <= y) and y < z:
            return name.replace(now, old)
    return name


def region(p, lat, lon, born):
    if p.get('region'): return p['region']
    if lat is None: return 'Unknown'
    if lon < -30: return 'Americas'
    if lon > 110 and lat < 0: return 'Oceania'
    if lon > 95: return 'East Asia'
    if 60 < lon <= 95 and lat < 35: return 'India'
    if born is not None and born < 600 and 25 < lat < 46 and -10 < lon < 40: return 'Ancient Mediterranean'
    if born is not None and 600 <= born < 1600 and (lat < 42 and lon > -10) and not (lat > 36 and lon < 30): return 'Islamic world'
    if 25 < lat < 45 and 35 < lon <= 75: return 'Islamic world' if (born or 0) < 1800 else 'Middle East'
    if lat < 35 and lon > -20: return 'Africa'
    if lon >= 30 and lat > 44: return 'Russia & Eastern Europe'
    if lon >= 22 and lat > 44: return 'Russia & Eastern Europe'
    return 'Europe'


# ---------------------------------------------------------------- shelves
EPONYM = (r'(?:\'s)?[ -](?:characteristic|class(?:es)?|numbers?|theorems?|conjectures?|equations?|algebras?|spaces?|rings?|functions?|'
          r'formulas?|formulae|series|groups?|sequences?|products?|operators?|transforms?|polynomials?|integrals?|manifolds?|surfaces?|tensors?|'
          r'curvature|characters?|Simons|hypothesis|zeta|sums?|identit(?:y|ies)|method|metric|sphere|lemma|principle|problem|programs?|program|modules?|'
          r'categor(?:y|ies)|duality|symbols?|cohomology|homology|fields?|extensions?|bundles?|maps?|morphisms?|topology|measure|domain|'
          r'invariants?|curves?|variet(?:y|ies)|gamma|beta|angles?|paths?|points?|graphs?|lines?|filtration|towers?|tables?|elements?|'
          r'theory|theoretic|correspondences?|representations?|actions?|covers?|covering|descent|topos|toposes|connections?|'
          r'parallel|normal|distribution|plane|coordinates?|-[A-Z][a-z]+)')


CYR = re.compile('[а-яё]', re.I)


def term(t):
    # Russian names are declined: Квиллен, Квиллена, Квиллену...
    return rf'\b{re.escape(t)}\w*' if CYR.search(t) else rf'\b{re.escape(t)}\b'


def matcher(terms):
    parts = []
    for t in terms:
        parts.append(term(t) + (f'(?!{EPONYM})' if ' ' not in t and not CYR.search(t) else ''))
    return re.compile('|'.join(parts))


# ---------------------------------------------------------------- Obsidian
VAULT = ROOT / 'vault'
VAULT_NAME = 'Obsidian Vault'
SECTIONS = [('блог', 'Blogs'), ('nlab', 'nLab'), ('category caf', 'n-Category Café'), ('истори', 'History of mathematics'),
            ('исследовател', 'Advice for researchers'), ('fun', 'MathOverflow, fun'), ('stackexchange', 'Math StackExchange'),
            ('mathoverflow', 'MathOverflow')]
LINK = re.compile(r'(?:(\d\d)\.(\d\d)\.(\d\d)\s+)?\[([^\]]+)\]\((\S+?)(?:\s+"[^"]*")?\)')


TECHNICAL = {'nLab', 'n-Category Café', 'Math StackExchange', 'MathOverflow'}
DROP = {'The Baer-Specker group'}
KEEP_TECHNICAL = {'Which mathematicians have influenced you the most?': 'MathOverflow, fun'}


def obs_uri(rel):
    return 'obsidian://open?' + urllib.parse.urlencode({'vault': VAULT_NAME, 'file': rel[:-3] if rel.endswith('.md') else rel}, quote_via=urllib.parse.quote)


def oid(*parts):
    return 'o' + hashlib.sha1('|'.join(parts).encode()).hexdigest()[:10]


def obsidian():
    items = []
    if not VAULT.exists():
        print('  ! mathfun/vault missing: Articles shelf skipped'); return items
    links = VAULT / 'Математика' / 'Полезные ссылки.md'
    if links.exists():
        sec = 'Links'
        for line in links.read_text().splitlines():
            if line.startswith('#'):
                h = re.sub(r'[#*:]', '', line).strip()
                sec = next((name for k, name in SECTIONS if k in h.lower()), h)
                continue
            found = list(LINK.finditer(line))
            for i, m in enumerate(found):
                d, mo, y, title, url = m.groups()
                if not d and found and i == 0 and found[0].start() > 0 and re.match(r'\s*\d', line):
                    pass
                if not d:  # a date at the start of the line covers every link on it
                    lead = re.match(r'(\d\d)\.(\d\d)\.(\d\d)', line.strip())
                    if lead and i > 0: d, mo, y = lead.groups()
                end = found[i + 1].start() if i + 1 < len(found) else len(line)
                note = re.sub(r'^[\s|)(и]+|[\s|(]+$', '', line[m.end():end]).strip()
                title = re.sub(r'\*+', '', title).strip()
                items.append({'shelf': 'obs', 'id': oid(url), 'title': title, 'url': url, 'section': sec,
                              'date': f'20{y}-{mo}-{d}' if d else None, 'sub': note, 'status': 'saved',
                              'file': obs_uri('Математика/Полезные ссылки.md')})
    for rel, sec, status, need in (('Ридинг/Статьи/Прочтенные', 'Articles read', 'read', False),
                                   ('Ридинг/Книги/Прочтенные', 'Books read', 'read', True)):
        for f in sorted((VAULT / rel).glob('*.md')):
            for line in f.read_text().splitlines():
                m = re.match(r'\s*\d+\)\s*(.+)', line)
                if not m or len(m.group(1)) < 4: continue
                body = m.group(1)
                url = (re.search(r'\]\((\S+?)\)', body) or [None, None])[1]
                t = re.search(r'[«"“]([^»"”]+)[»"”]', body)
                title = t.group(1) if t else re.sub(r'\*', '', body).split(',')[0]
                rest = re.sub(r'\*+', '', body[t.end():] if t else '').lstrip('*)] ').strip()
                rest = re.sub(r'^\]?\(?https?://\S+?\)\s*', '', rest)
                y = re.search(r'\b(20\d\d)\b', rest)
                items.append({'shelf': 'obs', 'id': oid(title), 'title': title, 'url': url, 'section': sec, 'status': status,
                              'date': y.group(1) if y else None, 'sub': rest, 'file': obs_uri(f'{rel}/{f.name}'), 'need_person': need})
    for rel, sec in (('Ридинг/Книги/В процессе', 'Reading now'), ('Ридинг/Статьи/В процессе', 'Reading now')):
        for f in sorted((VAULT / rel).glob('*.md')):
            name = f.stem
            author, _, title = name.partition('. ') if '. ' in name else name.partition(', ')
            items.append({'shelf': 'obs', 'id': oid(name), 'title': title or name, 'url': None, 'section': sec, 'status': 'reading',
                          'date': None, 'sub': author, 'file': obs_uri(f'{rel}/{f.name}'), 'need_person': True})
    # Math-Fun is about mathematics from the side: blogs, history, people, fun.
    # Purely technical links (nLab, n-Category Café, StackExchange, most of MathOverflow) are left off the
    # Articles shelf but still appear on the cards of the people they are about.
    for x in items:
        if x['title'] in KEEP_TECHNICAL: x['section'] = KEEP_TECHNICAL[x['title']]
        elif x['section'] in TECHNICAL or x['title'] in DROP: x['technical'] = True  # still shown on person cards
    merged, seen = [], {}
    norm = lambda t: re.sub(r'\W+', '', t.lower())
    for x in items:
        k = norm(x['title'])
        if k in seen:
            y = seen[k]
            y['url'] = y.get('url') or x.get('url')
            if x['status'] == 'read':
                y.update(status='read', section=x['section'], sub=x['sub'] or y['sub'], file=x['file'])
                y['saved'] = y.get('saved') or y.get('date')
                y['date'] = x.get('date') or y.get('date')
            y['need_person'] = y.get('need_person', False) and x.get('need_person', False)
            continue
        seen[k] = x; merged.append(x)
    return merged


def obs_note(name):
    f = VAULT / 'Люди' / 'Математика' / f'{name}.md'
    if not f.exists(): return None
    out = []
    for block in re.split(r'\n\s*\n', f.read_text().strip()):
        b = html.escape(block.strip(), quote=False)
        b = re.sub(r'\[([^\]]+)\]\((https?://[^\s)]+)(?:\s+&quot;[^)]*)?\)', r'<a href="\2" target="_blank" rel="noopener">\1</a>', b)
        b = re.sub(r'\*([^*]+)\*', r'<em>\1</em>', b)
        if b.startswith('&gt;'):
            out.append('<blockquote>' + b.lstrip('&gt; ') + '</blockquote>')
        elif b:
            out.append(f'<p>{b}</p>')
    return '\n'.join(out) + f'<p class="obs-open"><a href="{obs_uri("Люди/Математика/" + name + ".md")}">Open in Obsidian</a></p>'


def author_is(a, p):
    """An Intelligencer author is this person: same surname and same first initial."""
    first, last = p.get('first'), p.get('last')
    parts = a.replace('.', ' ').split()
    if not parts or not last: return False
    return parts[-1] == last and (not first or parts[0][0] == first[0])


def shelves(people):
    out = {p['id']: [] for p in people}
    mi = REPO / 'mi' / 'data' / 'items.json'
    if mi.exists():
        items = json.loads(mi.read_text())['items']
        for p in people:
            rx = re.compile('|'.join(term(t) for t in p['match']))
            for x in items:
                by = any(author_is(a, p) for a in x['authors'])
                if by or rx.search(x['title'] + ' ' + (x.get('sub') or '')):
                    out[p['id']].append({'shelf': 'mi', 'id': x['doi'], 'title': x['title'], 'sub': x.get('sub') or '',
                                         'authors': x['authors'], 'year': x['year'], 'type': x['type'], 'by': by})
    else:
        print('  ! mi/data/items.json missing: Intelligencer links skipped')
    tw = REPO / 'twf' / 'data' / 'weeks.json'
    if tw.exists():
        weeks = json.loads(tw.read_text())['weeks']
        cache = REPO / 'twf' / 'cache'
        texts = {}
        for w in weeks:
            raw = fetch(w['url'], cache / f"week{w['n']}.html").decode('latin-1')
            texts[w['n']] = plain(raw)
        for p in people:
            if 'twf' in p.get('skip', []):
                continue
            rx, hits = matcher(p['match']), []
            for w in weeks:
                c = len(rx.findall(texts[w['n']]))
                if c >= 2:
                    hits.append((c, w))
            hits.sort(key=lambda h: -h[0])
            for c, w in hits[:30]:
                out[p['id']].append({'shelf': 'twf', 'id': w['n'], 'title': f"Week {w['n']}", 'sub': w['summary'],
                                     'year': int(w['date'][:4]) if w.get('date') else None, 'mentions': c})
    else:
        print('  ! twf/data/weeks.json missing: TWF links skipped')
    return out


# ---------------------------------------------------------------- land
def land():
    """World land outline as an SVG path in an equirectangular projection (x = lon, y = -lat)."""
    gj = json.loads(fetch('https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_land.geojson',
                          CACHE / 'ne_50m_land.geojson'))
    paths = []
    for f in gj['features']:
        g = f['geometry']
        polys = g['coordinates'] if g['type'] == 'MultiPolygon' else [g['coordinates']]
        for poly in polys:
            for ring in poly[:1]:
                pts, last = [], None
                for lon, lat in ring:
                    q = (round(lon * 5) / 5, round(-lat * 5) / 5)
                    if q != last:
                        pts.append(q); last = q
                if len(pts) < 4: continue
                xs = [a for a, _ in pts]; ys = [b for _, b in pts]
                if (max(xs) - min(xs)) * (max(ys) - min(ys)) < 0.3: continue
                fmt = lambda n: ('%g' % n)
                paths.append('M' + 'L'.join(f'{fmt(a)} {fmt(b)}' for a, b in pts) + 'Z')
    return ''.join(paths)


def main():
    people, source = read_people()
    print(f'{len(people)} people')
    wd = wikidata(resolve_qids(people))
    for p in people:
        label = (wd.get(p['id'], {}).get('label') or '').split()
        if label and not re.match(r'^Q\d+$', label[0]):
            p['first'], p['last'] = label[0], label[-1]
    shelf = shelves(people)
    obs = obsidian()
    done = {x['url'].split('doi.org/')[1].lower() for x in obs if x['status'] == 'read' and x.get('url') and 'doi.org/' in x['url']}
    linked = set()
    for p in people:
        rx = matcher(p['match'])
        for x in obs:
            if rx.search(x['title'] + ' ' + (x.get('sub') or '')):
                linked.add(x['id'])
                shelf[p['id']].insert(0, {k: x[k] for k in ('shelf', 'id', 'title', 'sub', 'url', 'section', 'status', 'date', 'file')})
        for st in shelf[p['id']]:
            if st['shelf'] == 'mi' and st['id'].lower() in done:
                st['done'] = True
        # an article read in Obsidian that is also in the Intelligencer appears once
        mi_ids = {st['id'].lower() for st in shelf[p['id']] if st['shelf'] == 'mi'}
        shelf[p['id']] = [st for st in shelf[p['id']] if not (st['shelf'] == 'obs' and st.get('url') and 'doi.org/' in st['url']
                                                               and st['url'].split('doi.org/')[1].lower() in mi_ids)]
    obs = [x for x in obs if not x.pop('need_person', False) or x['id'] in linked]
    circle = {p['id'] for p in people}
    out = []
    for p in people:
        print(' ', p['id'])
        m, w = (mactutor(p['id']) if p['mt'] else {}), wd.get(p['id'], {})
        places = w.get('places', [])
        for x in places:  # the city's name at the time
            y = w.get('born') if x['kind'] == 'born' else w.get('died') if x['kind'] == 'died' else x.get('from')
            x['name'] = historical_name(x['name'], y)
            if x.get('city'): x['city'] = historical_name(x['city'], y)
        # the region where most of their places are; a tie goes to the birthplace
        born = next((x for x in places if x['kind'] == 'born'), places[0] if places else None)
        votes = {}
        for x in {(x['name'], x['lat'], x['lon']) for x in places}:
            r = region(p, x[1], x[2], w.get('born'))
            votes[r] = votes.get(r, 0) + 1
        home = region(p, born['lat'], born['lon'], w.get('born')) if born else None
        best = max(votes.values()) if votes else 0
        reg = home or (max(votes, key=votes.get) if votes else region(p, None, None, None))  # by birthplace
        mentions = {}
        for mid in m.get('mlinks', []):
            if mid != p['id']:
                mentions[mid] = mentions.get(mid, 0) + 1
        out.append({
            'id': p['id'], 'qid': w.get('qid'),
            'name': (w.get('label') if not re.match(r'^Q\d+$', w.get('label') or 'Q1') else None) or m.get('name') or p['id'],
            'full_name': m.get('name'),
            'born': w.get('born'), 'died': w.get('died'), 'born_date': w.get('born_date'), 'died_date': w.get('died_date'),
            'born_text': m.get('born_text'), 'died_text': m.get('died_text'),
            'country': p.get('country') or w.get('country'), 'country_now': w.get('country_now'), 'region': p.get('region') or reg,
            'summary': m.get('summary') or (w.get('desc', '').capitalize() + '.' if w.get('desc') else ''), 'mactutor': p['mt'], 'bio': m.get('bio', ''), 'quotes': m.get('quotes', []),
            'portrait': m.get('portrait'), 'facts': p['facts'],
            'places': places,
            'advisors': [{'name': k, 'id': i} for k, i in sorted(w.get('advisors', {}).items())],
            'students': [{'name': k, 'id': i} for k, i in sorted(w.get('students', {}).items())],
            'works': sorted(w.get('works', [])),
            'note': obs_note(p['obs']) if p['obs'] else None,
            'mentions': sorted(([k, c] for k, c in mentions.items()), key=lambda t: (-(t[0] in circle), -t[1]))[:40],
            'stories': shelf[p['id']],
        })
    keys = {}
    for name, var in (('mi', 'MI_KEY'), ('twf', 'TWF_KEY')):
        if os.environ.get(var):
            keys[name] = os.environ[var]
    old = ROOT / 'data' / 'hub.json'
    if len(keys) < 2 and old.exists():
        keys = {**json.loads(old.read_text()).get('keys', {}), **keys}
    hub = {'generated': time.strftime('%Y-%m-%d'), 'keys': keys, 'people': out, 'source': source,
           'articles': [x for x in obs if not x.pop('technical', False)], 'done_mi': sorted(done)}
    (ROOT / 'data').mkdir(exist_ok=True)
    (ROOT / 'data' / 'hub.json').write_text(json.dumps(hub, ensure_ascii=False))
    (ROOT / 'data' / 'land.txt').write_text(land())
    print('wrote mathfun/data/hub.json and land.txt')


if __name__ == '__main__':
    main()
