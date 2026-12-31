#!/usr/bin/env python3
"""Private stats dashboard for the MTD site. Writes stats/index.html (NOT in dist/, never published).

Real data only. With no provider/site_id/token it renders an empty "no data yet" dashboard.

  GOATCOUNTER_TOKEN=xxxx python3 scripts/stats.py            # last 30 days
  GOATCOUNTER_TOKEN=xxxx python3 scripts/stats.py --days 7
  python3 scripts/stats.py --from 2026-12-01 --to 2026-12-31
  python3 scripts/stats.py --csv path/to/goatcounter-export.csv[.gz]   # use an export you downloaded yourself
  python3 scripts/stats.py --sample  # FAKE demo numbers to preview the layout; loudly labelled, writes stats/sample.html

Data source: GoatCounter's CSV export API (needs Settings -> Data collection -> "Individual pageviews" switched on),
which gives one row per page view/event with a random session ID, so page views, visitors, bounce, time on page and
click-through rate can all be computed here. Docs: https://www.goatcounter.com/help/api , https://www.goatcounter.com/help/export

Email sign-ups: form submissions come from the GoatCounter 'signup:<role>:<page>' event. Confirmed subscribers come from
Brevo's API when BREVO_API_KEY is set and config/email.json has provider "brevo" and list_id (read-only use:
GET /v3/contacts/lists/{id} and GET /v3/contacts/lists/{id}/contacts, https://developers.brevo.com/reference/get-list).

Affiliate earnings: put real figures exported from the affiliate networks in stats/earnings.csv
(columns: date,network,product_slug,clicks,sales,commission_gbp). Never type estimates into it.
"""
import argparse, csv, datetime as dt, gzip, html, io, json, os, random, re, sys, time, urllib.request, urllib.error
from collections import Counter, defaultdict
from urllib.parse import urlsplit
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = {k: v for k, v in json.load(open(f'{ROOT}/config/analytics.json')).items() if not k.startswith('_')}
SITE = json.load(open(f'{ROOT}/config/site.json'))
ECFG = {k: v for k, v in json.load(open(f'{ROOT}/config/email.json')).items() if not k.startswith('_')}
LON = ZoneInfo('Europe/London')
E = html.escape
OUT_DIR = f'{ROOT}/stats'
AFFCFG = {k: v for k, v in json.load(open(f'{ROOT}/config/affiliates.json')).items() if not k.startswith('_')}
def _aff_host_map():
    """host (no www.) -> programme slug from config/affiliates.json (same rule as build.py's affiliate_host_map)."""
    m = {}
    for slug, url in AFFCFG.items():
        if not url: continue
        host = urlparse(url).netloc.lower().removeprefix('www.')
        if host and host not in m: m[host] = slug
    return m
AFF_HOSTS = _aff_host_map()

COUNTRIES = {'GB': 'United Kingdom', 'IE': 'Ireland', 'US': 'United States', 'DE': 'Germany', 'FR': 'France', 'NL': 'Netherlands',
             'ES': 'Spain', 'IN': 'India', 'CA': 'Canada', 'AU': 'Australia', 'PL': 'Poland', 'IT': 'Italy', 'PK': 'Pakistan',
             'NG': 'Nigeria', 'AE': 'United Arab Emirates', 'PT': 'Portugal', 'RO': 'Romania', 'JE': 'Jersey', 'GG': 'Guernsey', 'IM': 'Isle of Man'}
SEARCH = {'google': 'Google', 'bing': 'Bing', 'duckduckgo': 'DuckDuckGo', 'yahoo': 'Yahoo', 'ecosia': 'Ecosia', 'brave': 'Brave Search', 'yandex': 'Yandex', 'startpage': 'Startpage'}
AI = {'chatgpt': 'ChatGPT', 'openai': 'ChatGPT', 'perplexity': 'Perplexity', 'claude': 'Claude', 'anthropic': 'Claude', 'gemini': 'Gemini',
      'copilot': 'Copilot', 'grok': 'Grok', 'you.com': 'You.com', 'phind': 'Phind', 'deepseek': 'DeepSeek', 'mistral': 'Mistral'}
SOCIAL = {'reddit': 'Reddit', 'facebook': 'Facebook', 'fb.': 'Facebook', 't.co': 'X', 'twitter': 'X', 'x.com': 'X', 'linkedin': 'LinkedIn',
          'youtube': 'YouTube', 'instagram': 'Instagram', 'tiktok': 'TikTok', 'whatsapp': 'WhatsApp', 'mumsnet': 'Mumsnet', 'propertytribes': 'Property Tribes'}
FILTER_NAMES = {'free': 'Free version', 'bridging': 'Bridging (spreadsheets)', 'uk_property': 'Landlord (UK property)', 'sole_trader': 'Sole trader',
                'foreign_property': 'Foreign property', 'cis': 'CIS ready', 'tax_return': 'Files tax return too', 'joint': 'Joint property', 'checked': 'Price-checked'}

# ---------------- data fetching ----------------
def gc_export(code, token):
    api = f'https://{code}.goatcounter.com/api/v0'
    def req(method, path, data=None, raw=False):
        r = urllib.request.Request(api + path, method=method, data=json.dumps(data).encode() if data is not None else None,
                                   headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'})
        with urllib.request.urlopen(r, timeout=60) as resp:
            body = resp.read()
        return body if raw else json.loads(body or b'{}')
    exp = req('POST', '/export', {})
    for _ in range(120):
        info = req('GET', f'/export/{exp["id"]}')
        if info.get('finished_at'): break
        time.sleep(2)
    else:
        raise RuntimeError('GoatCounter export did not finish in 4 minutes')
    data = req('GET', f'/export/{exp["id"]}/download', raw=True)
    os.makedirs(f'{OUT_DIR}/data', exist_ok=True)
    open(f'{OUT_DIR}/data/goatcounter-export-latest.csv.gz', 'wb').write(data)
    return gzip.decompress(data).decode('utf-8') if data[:2] == b'\x1f\x8b' else data.decode('utf-8')

def read_csv_text(path):
    raw = open(path, 'rb').read()
    return gzip.decompress(raw).decode('utf-8') if raw[:2] == b'\x1f\x8b' else raw.decode('utf-8')

def parse_rows(text):
    rd = csv.reader(io.StringIO(text))
    header = next(rd)
    m = re.match(r'^(\d+),?(.*)$', header[0])          # GoatCounter writes the version before "Path", e.g. "2Path"
    if m and m.group(2) == '' and len(header) > 1 and header[1] == 'Path':
        header = [header[0] + header[1]] + header[2:]    # tolerate "2,Path" split into two cells
        m = re.match(r'^(\d+),?(.*)$', header[0])
    if not m or m.group(1) != '2':
        raise SystemExit(f'Unexpected GoatCounter export format {header[0]!r}; this script understands version 2 (see https://www.goatcounter.com/help/export).')
    cols = ['Path'] + header[1:]
    rows = []
    for r in rd:
        if not r: continue
        d = dict(zip(cols, r))
        if d.get('Bot', '0') not in ('0', ''): continue
        try:
            d['_t'] = dt.datetime.fromisoformat(d['Date'].replace('Z', '+00:00')).astimezone(LON)
        except Exception:
            continue
        d['_event'] = d.get('Event', '').lower() == 'true'
        rows.append(d)
    return rows

def sample_rows(start, end):
    """FAKE data for previewing the layout only."""
    rnd = random.Random(42)
    pages = ['/', '/do-i-need-mtd/', '/software/xero/', '/software/hammock-for-landlords/', '/software/freeagent/', '/software/quickbooks-intuit/', '/methodology/']
    refs = [('Google', 'g'), ('', ''), ('https://www.reddit.com/r/TaxUK/', 'h'), ('https://chatgpt.com/', 'h'), ('Bing', 'g'), ('https://www.propertytribes.com/', 'h')]
    rows = []
    days = (end - start).days + 1
    for i in range(days * 25):
        t = dt.datetime.combine(start + dt.timedelta(days=rnd.randrange(days)), dt.time(rnd.randrange(7, 23), rnd.randrange(60)), LON)
        sid = f's{i}'; ref = rnd.choice(refs); size = rnd.choice(['390,844,3', '1366,768,1', '1920,1080,1', '820,1180,2'])
        loc = rnd.choice(['GB'] * 9 + ['IE', 'US']); n = rnd.choice([1, 1, 2, 3])
        path = rnd.choice(pages)
        for j in range(n):
            base = dict(Session=sid, Browser='Chrome 131', System=rnd.choice(['iOS 18', 'Windows 11', 'Android 15', 'macOS 15']), Location=loc,
                        **{'Screen size': size}, Bot='0')
            tt = t + dt.timedelta(minutes=j * 2)
            rows.append(dict(base, Path=path, Title=path, _event=False, _t=tt, Referrer=ref[0] if j == 0 else '', **{'Referrer scheme': ref[1] if j == 0 else ''}))
            rows.append(dict(base, Path=f'time:{rnd.choice([5, 15, 30, 45, 60, 90, 120, 180])}:{path}', _event=True, _t=tt, Referrer='', **{'Referrer scheme': ''}))
            if path.startswith('/software/') and rnd.random() < .25:
                rows.append(dict(base, Path=f'out:site:{path.split("/")[2]}:{path}', _event=True, _t=tt, Referrer='', **{'Referrer scheme': ''}))
            if path in ('/', '/do-i-need-mtd/', '/software/xero/') and rnd.random() < .06:
                rows.append(dict(base, Path=f'signup:{rnd.choice(["landlord", "sole_trader", "both", "none", "accountant"])}:{path}', _event=True, _t=tt, Referrer='', **{'Referrer scheme': ''}))
            if path == '/' and rnd.random() < .3:
                rows.append(dict(base, Path=f'start:{rnd.choice(["uk_property", "sole_trader", "free", "bridging"])}:/', _event=True, _t=tt, Referrer='', **{'Referrer scheme': ''}))
                rows.append(dict(base, Path=f'filter:{rnd.choice(["free+uk_property", "cis+sole_trader", "bridging", "joint+uk_property"])}:/', _event=True, _t=tt, Referrer='', **{'Referrer scheme': ''}))
            path = rnd.choice(pages)
    return rows

# ---------------- analysis ----------------
def channel(ref, scheme):
    if not ref: return 'Direct / unknown', 'Direct / unknown'
    low = ref.lower()
    if scheme == 'c': return 'Campaign', ref
    host = urlsplit(ref).netloc.lower().removeprefix('www.') if scheme == 'h' or '://' in ref else low
    for k, v in AI.items():
        if k in low: return 'AI assistants', v
    for k, v in SEARCH.items():
        if k in low: return 'Search engines', v
    for k, v in SOCIAL.items():
        if k in low: return 'Social & forums', v
    if 'mail' in low: return 'Email', ref
    return 'Other websites', host or ref

def device(size):
    try:
        w = int(size.split(',')[0])
    except Exception:
        return 'Unknown'
    return 'Mobile' if w < 768 else 'Tablet' if w < 1100 else 'Desktop'

def split_event(path):
    """'out:aff:xero:/software/xero/' -> ('out', ['aff', 'xero'], '/software/xero/')"""
    i = path.find(':/')
    page = path[i + 1:] if i >= 0 else ''
    head = path[:i] if i >= 0 else path
    parts = head.split(':')
    return parts[0], parts[1:], page

def analyse(rows, start, end):
    rows = [r for r in rows if start <= r['_t'].date() <= end]
    pv = [r for r in rows if not r['_event'] and r['Path'].startswith('/')]
    ev = [r for r in rows if r['_event']]
    A = {'pageviews': len(pv), 'visitors': len({r['Session'] for r in pv}), 'events': len(ev)}
    sess_pv = Counter(r['Session'] for r in pv)
    interact = {r['Session'] for r in ev if split_event(r['Path'])[0] in ('out', 'start', 'filter', 'signup')}
    A['bounce'] = (sum(1 for s, n in sess_pv.items() if n == 1 and s not in interact) / len(sess_pv)) if sess_pv else None
    A['pages_per_visit'] = (len(pv) / len(sess_pv)) if sess_pv else None
    # daily
    daily = defaultdict(lambda: [0, set()])
    for r in pv:
        d = daily[r['_t'].date()]; d[0] += 1; d[1].add(r['Session'])
    A['daily'] = [(start + dt.timedelta(days=i), daily[start + dt.timedelta(days=i)][0], len(daily[start + dt.timedelta(days=i)][1])) for i in range((end - start).days + 1)]
    # per page
    pg = defaultdict(lambda: {'views': 0, 'visitors': set(), 'time': defaultdict(int), 'clickers': set(), 'clicks': 0, 'aff': 0, 'entr': 0})
    for r in pv:
        p = pg[r['Path']]; p['views'] += 1; p['visitors'].add(r['Session'])
    first = {}
    for r in sorted(pv, key=lambda r: r['_t']):
        first.setdefault(r['Session'], r)
    for r in first.values(): pg[r['Path']]['entr'] += 1
    prod = defaultdict(lambda: {'clicks': 0, 'aff': 0, 'clickers': set(), 'from': Counter(), 'cta': Counter()})
    outlinks = Counter(); starts = Counter(); filt = Counter(); combos = Counter(); searches = 0
    su_page = Counter(); su_role = Counter(); su_sess = set()
    legacy_aff = [0]; aff_prog = defaultdict(Counter); aff_pages = Counter()
    for r in ev:
        kind, args, page = split_event(r['Path'])
        if kind == 'time' and args:
            try: pg[page]['time'][r['Session']] += int(args[0])
            except ValueError: pass
        elif kind == 'out' and len(args) >= 2:
            if args[0] in ('aff', 'site'):
                pr = prod[args[1]]; pr['clicks'] += 1; pr['aff'] += args[0] == 'aff'; pr['clickers'].add(r['Session']); pr['from'][page] += 1; pr['cta'][args[2] if len(args) > 2 else 'visit'] += 1
                p = pg[page]; p['clicks'] += 1; p['aff'] += args[0] == 'aff'; p['clickers'].add(r['Session'])
                if args[0] == 'aff': aff_prog[args[1]][page] += 1; aff_pages[page] += 1
            elif args[0] == 'link' and args[1].lower().removeprefix('www.') in AFF_HOSTS:
                # older tracking (before 16 Dec 2026) logged inline affiliate links in guides as out:link:<host>:<page>
                slug = AFF_HOSTS[args[1].lower().removeprefix('www.')]
                pr = prod[slug]; pr['clicks'] += 1; pr['aff'] += 1; pr['clickers'].add(r['Session']); pr['from'][page] += 1
                p = pg[page]; p['clicks'] += 1; p['aff'] += 1; p['clickers'].add(r['Session'])
                legacy_aff[0] += 1
                aff_prog[slug][page] += 1; aff_pages[page] += 1
            else:
                outlinks[args[1]] += 1
        elif kind == 'signup':
            su_page[page] += 1; su_role[(args[0] if args else 'none')] += 1; su_sess.add(r['Session'])
        elif kind == 'start' and args:
            starts[args[0]] += 1
        elif kind == 'filter' and args:
            fs = [f for f in args[0].split('+') if f and f != 'none']
            for f in fs: filt[f] += 1
            combos[' + '.join(FILTER_NAMES.get(f, f) for f in fs) or '(all filters cleared)'] += 1
            if 'search' in args[1:]: searches += 1
    alltimes = [t for p in pg.values() for t in p['time'].values()]
    A['avg_time'] = (sum(alltimes) / len(alltimes)) if alltimes else None
    A['time_samples'] = len(alltimes)
    A['pages'] = sorted(({'path': k, 'views': v['views'], 'visitors': len(v['visitors']), 'entries': v['entr'],
                          'avg_time': (sum(v['time'].values()) / len(v['time'])) if v['time'] else None,
                          'clicks': v['clicks'], 'aff': v['aff'],
                          'ctr': (len(v['clickers'] & v['visitors']) / len(v['visitors'])) if v['visitors'] else None}
                         for k, v in pg.items() if v['views']), key=lambda x: -x['views'])
    A['products'] = sorted(({'slug': k, 'clicks': v['clicks'], 'aff': v['aff'], 'people': len(v['clickers']),
                             'from': v['from'].most_common(3), 'cta': v['cta'].most_common()} for k, v in prod.items()), key=lambda x: -x['clicks'])
    # Paid Featured clicks (e.g. TradeKit, January #1) are reportable separately from affiliate clicks.
    A['featured_clicks'] = sorted(({'slug': k, 'clicks': v['cta'].get('featured', 0), 'total_clicks': v['clicks'],
                                    'cta': v['cta'].most_common(), 'from': v['from'].most_common(3)}
                                   for k, v in prod.items() if v['cta'].get('featured')), key=lambda x: -x['clicks'])
    A['out_clicks'] = sum(p['clicks'] for p in A['products']); A['aff_clicks'] = sum(p['aff'] for p in A['products'])
    A['site_ctr'] = (len({r['Session'] for r in ev if split_event(r['Path'])[0] == 'out' and split_event(r['Path'])[1][:1] in (['aff'], ['site'])}) / A['visitors']) if A['visitors'] else None
    A['outlinks'] = outlinks.most_common(10)
    A['legacy_aff'] = legacy_aff[0]
    A['aff_by_programme'] = sorted(({'slug': k, 'clicks': sum(v.values()), 'pages': v.most_common()} for k, v in aff_prog.items()), key=lambda x: -x['clicks'])
    A['aff_by_page'] = aff_pages.most_common()
    A['aff_matrix'] = {k: dict(v) for k, v in aff_prog.items()}
    ch = Counter(); src = Counter()
    for r in first.values():
        c, s = channel(r.get('Referrer', ''), r.get('Referrer scheme', ''))
        ch[c] += 1; src[(c, s)] += 1
    A['channels'] = ch.most_common(); A['sources'] = src.most_common(15)
    A['devices'] = Counter(device(r.get('Screen size', '')) for r in first.values()).most_common()
    A['systems'] = Counter((r.get('System') or 'Unknown').split(' ')[0] for r in first.values()).most_common(6)
    A['countries'] = Counter(COUNTRIES.get((r.get('Location') or '')[:2], (r.get('Location') or 'Unknown')[:2] or 'Unknown') for r in first.values()).most_common(10)
    A['signups'] = sum(su_page.values()); A['signup_roles'] = su_role.most_common()
    A['signup_rate'] = (len(su_sess) / A['visitors']) if A['visitors'] else None
    A['signup_pages'] = [(pgp, n, len(pg[pgp]['visitors']) if pgp in pg else 0) for pgp, n in su_page.most_common(10)]
    A['starts'] = starts.most_common(); A['filters'] = filt.most_common(); A['combos'] = combos.most_common(8); A['searches'] = searches
    return A

def brevo_signups(start, end):
    """Confirmed subscribers from Brevo (read-only). Returns dict or a string explaining why there's no data."""
    if ECFG.get('provider') != 'brevo':
        return 'Email sign-up isn\'t switched on yet (config/email.json has no provider), so there are no subscribers.'
    key = os.environ.get('BREVO_API_KEY', '').strip(); lid = str(ECFG.get('list_id') or '').strip()
    if not lid: return 'Set <code>list_id</code> in <code>config/email.json</code> to your Brevo list ID to show confirmed subscribers.'
    if not key: return 'Run with <code>BREVO_API_KEY=…</code> set to load confirmed subscribers from Brevo.'
    def get(path):
        r = urllib.request.Request('https://api.brevo.com/v3' + path, headers={'api-key': key, 'accept': 'application/json'})
        return json.load(urllib.request.urlopen(r, timeout=30))
    try:
        lst = get(f'/contacts/lists/{lid}')
        new, roles, off = 0, Counter(), 0
        since = dt.datetime.combine(start, dt.time(0), LON).astimezone(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')
        while True:
            page = get(f'/contacts/lists/{lid}/contacts?limit=500&offset={off}&modifiedSince={since}')
            cs = page.get('contacts', [])
            for c in cs:
                try: cd = dt.datetime.fromisoformat(c.get('createdAt', '').replace('Z', '+00:00')).astimezone(LON).date()
                except ValueError: continue
                if start <= cd <= end:
                    new += 1; roles[(c.get('attributes') or {}).get(ECFG.get('fields', {}).get('role', 'MTD_ROLE')) or 'Not given'] += 1
            off += len(cs)
            if len(cs) < 500 or off >= page.get('count', 0): break
        return {'total': lst.get('totalSubscribers'), 'blacklisted': lst.get('totalBlacklisted'), 'new': new, 'roles': roles.most_common()}
    except Exception as e:
        return f'Could not read Brevo: {E(str(e))[:200]}'

def earnings(start, end):
    path = f'{OUT_DIR}/earnings.csv'
    if not os.path.exists(path): return None
    rows = []
    for r in csv.DictReader(open(path)):
        try:
            d = dt.date.fromisoformat(r['date'])
        except Exception:
            continue
        if start <= d <= end: rows.append(r)
    tot = Counter(); by = defaultdict(Counter)
    for r in rows:
        for k in ('clicks', 'sales', 'commission_gbp'):
            try: v = float(r.get(k) or 0)
            except ValueError: v = 0
            tot[k] += v; by[(r.get('network', ''), r.get('product_slug', ''))][k] += v
    return {'tot': tot, 'by': sorted(by.items(), key=lambda x: -x[1]['commission_gbp'])}

# ---------------- rendering ----------------
CSS = """:root{--ink:#14213d;--muted:#5b6475;--line:#dfe3ea;--bg:#f6f7f9;--brand:#0b6e4f;--warn:#fff7e0}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;color:var(--ink);background:var(--bg)}
.wrap{max-width:1180px;margin:0 auto;padding:18px}header{display:flex;justify-content:space-between;align-items:flex-end;flex-wrap:wrap;gap:8px;margin-bottom:6px}
h1{margin:0;font-size:1.6rem}h1 span{color:var(--brand)}h2{font-size:1.05rem;margin:0 0 10px}.muted{color:var(--muted);font-size:.88rem}
.banner{border-radius:10px;padding:14px 16px;margin:12px 0;font-size:.95rem}.empty{background:#eef3fb;border:1px solid #c9d8f0}.sample{background:#ffe9e9;border:2px solid #d33;font-weight:700;color:#8a1010}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px;margin:14px 0}
.kpi{background:#fff;border:1px solid var(--line);border-radius:10px;padding:14px}.kpi small{display:block;color:var(--muted);font-size:.8rem;text-transform:uppercase;letter-spacing:.04em}
.kpi b{font-size:1.7rem;display:block;margin-top:2px}.kpi b.na{color:#a0a7b4;font-size:1.25rem}.kpi i{font-style:normal;color:var(--muted);font-size:.78rem}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:14px}.card{background:#fff;border:1px solid var(--line);border-radius:10px;padding:16px;overflow:auto}
.card.wide{grid-column:1/-1}table{width:100%;border-collapse:collapse;font-size:.9rem}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line)}
th{font-size:.78rem;color:var(--muted);text-transform:uppercase;letter-spacing:.03em}td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
.none{color:#8a93a3;font-style:italic;padding:18px 0;text-align:center}.bar{height:8px;background:var(--brand);border-radius:4px;opacity:.75}
ol.steps li{margin:4px 0}code{background:#f0f2f5;padding:1px 5px;border-radius:4px}svg{display:block}
@media(max-width:600px){.grid{grid-template-columns:1fr}}"""

def fmt_n(x): return '—' if x is None else f'{x:,}'
def fmt_pct(x): return '—' if x is None else f'{x * 100:.1f}%'
def fmt_s(x):
    if x is None: return '—'
    x = round(x); return f'{x // 60}m {x % 60:02d}s' if x >= 60 else f'{x}s'

def table(head, rows, empty):
    if not rows: return f'<div class="none">{empty}</div>'
    th = ''.join(f'<th class="{"n" if i else ""}">{E(h)}</th>' for i, h in enumerate(head))
    tr = ''.join('<tr>' + ''.join(f'<td class="{"n" if i else ""}">{c}</td>' for i, c in enumerate(r)) + '</tr>' for r in rows)
    return f'<table><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table>'

def share_rows(items, total):
    return [(E(str(k)), f'{v:,}', f'<div style="display:flex;align-items:center;gap:6px;justify-content:flex-end"><div class="bar" style="width:{max(2, int(80 * v / total))}px"></div>{v / total * 100:.0f}%</div>') for k, v in items] if total else []

def chart(daily):
    if not daily or not any(v for _, v, _ in daily): return '<div class="none">No visits recorded in this date range yet.</div>'
    W, H, n = 1100, 160, len(daily); mx = max(v for _, v, _ in daily) or 1; bw = W / n
    bars = ''.join(f'<rect x="{i * bw + 1:.1f}" y="{H - 18 - (v / mx) * (H - 30):.1f}" width="{max(bw - 2, 1):.1f}" height="{(v / mx) * (H - 30):.1f}" fill="#0b6e4f" opacity=".75"><title>{d:%a %d %b}: {v} page views, {u} visitors</title></rect>' for i, (d, v, u) in enumerate(daily))
    lab = f'<text x="0" y="{H - 3}" font-size="11" fill="#5b6475">{daily[0][0]:%d %b}</text><text x="{W}" y="{H - 3}" font-size="11" fill="#5b6475" text-anchor="end">{daily[-1][0]:%d %b}</text><text x="0" y="10" font-size="11" fill="#5b6475">max {mx} views/day</text>'
    return f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="Page views per day">{bars}{lab}</svg>'

def render(A, start, end, state, note, earn, brevo=None):
    now = dt.datetime.now(LON)
    empty = A is None
    A = A or {}
    g = lambda k: A.get(k)
    nd = 'No data yet'
    banner = {'empty': f'<div class="banner empty"><strong>No data yet.</strong> {note}</div>',
              'sample': '<div class="banner sample">⚠ SAMPLE DATA – these numbers are made up to preview the layout. They are NOT real visits, clicks or earnings.</div>',
              'live': f'<div class="banner empty" style="background:#eef6f2;border-color:#cfe5da">Real data from {E(note)}.</div>'}[state]
    def kpi(label, val, hint=''):
        return f'<div class="kpi"><small>{label}</small><b class="{"na" if empty else ""}">{nd if empty else val}</b><i>{hint}</i></div>'
    kpis = ''.join([kpi('Visitors', fmt_n(g('visitors')), 'unique visits (random session ID)'), kpi('Page views', fmt_n(g('pageviews'))),
                    kpi('Avg engaged time / page', fmt_s(g('avg_time')), f'from {fmt_n(g("time_samples"))} page visits' if not empty else 'active, visible time'),
                    kpi('Pages per visit', '—' if g('pages_per_visit') is None else f'{g("pages_per_visit"):.2f}'),
                    kpi('Bounce rate', fmt_pct(g('bounce')), 'one page, no clicks'),
                    kpi('"Visit site" clicks', fmt_n(g('out_clicks')), f'{fmt_n(g("aff_clicks"))} on affiliate links' if not empty else 'clicks to software providers'),
                    kpi('Click-through rate', fmt_pct(g('site_ctr')), 'visitors who clicked to a provider')])
    pages = [(f'<code>{E(p["path"])}</code>', fmt_n(p['views']), fmt_n(p['visitors']), fmt_n(p['entries']), fmt_s(p['avg_time']), fmt_n(p['clicks']), fmt_n(p['aff']), fmt_pct(p['ctr'])) for p in (g('pages') or [])[:25]]
    prods = [(E(p['slug']), fmt_n(p['clicks']), fmt_n(p['aff']), fmt_n(p['people']), ', '.join(f'{E(k)} ({v})' for k, v in p.get('cta', [])), ', '.join(f'<code>{E(a)}</code> ({b})' for a, b in p['from'])) for p in (g('products') or [])]
    vis = sum(v for _, v in (g('channels') or [])) or 0
    starts = [(E(k.replace('+', ' + ')), f'{v:,}') for k, v in (g('starts') or [])]
    filt = [(E(FILTER_NAMES.get(k, k)), f'{v:,}') for k, v in (g('filters') or [])]
    combos = [(E(k), f'{v:,}') for k, v in (g('combos') or [])]
    if earn:
        t = earn['tot']
        earn_html = (f'<p><b>£{t["commission_gbp"]:,.2f}</b> commission from {t["sales"]:,.0f} sales ({t["clicks"]:,.0f} clicks counted by the networks) in this period. Source: <code>stats/earnings.csv</code>.</p>'
                     + table(['Network / product', 'Network clicks', 'Sales', 'Commission'], [(E(f'{a} / {b}'), f'{v["clicks"]:,.0f}', f'{v["sales"]:,.0f}', f'£{v["commission_gbp"]:,.2f}') for (a, b), v in earn['by']], 'No rows in range.'))
    else:
        earn_html = ('<div class="none">No earnings data yet – no affiliate programme has been joined.</div><p class="muted">Once you are accepted (QuickBooks via FlexOffers, Xero via PartnerStack, Sage via Impact, Zoho), '
                     'export each network\'s performance report and add the real figures to <code>stats/earnings.csv</code> with columns '
                     '<code>date,network,product_slug,clicks,sales,commission_gbp</code>. FlexOffers, PartnerStack and Impact all have reporting APIs, so this can be automated later with your API keys. '
                     'Only confirmed figures from the networks go here – never estimates.</p>')
    rl = {'landlord': 'Landlord', 'sole_trader': 'Sole trader', 'both': 'Both', 'accountant': 'Accountant', 'none': 'Not given'}
    sp = [(f'<code>{E(a)}</code>', f'{n:,}', f'{v:,}', fmt_pct(n / v if v else None)) for a, n, v in (g('signup_pages') or [])]
    sr = [(E(rl.get(k, k)), f'{v:,}') for k, v in (g('signup_roles') or [])]
    if isinstance(brevo, dict):
        bh = (f'<p><b>{fmt_n(brevo["new"])}</b> new confirmed subscribers in this period · <b>{fmt_n(brevo["total"])}</b> on the list in total'
              f' ({fmt_n(brevo["blacklisted"])} unsubscribed or blocked). Confirmation rate: '
              f'{fmt_pct(brevo["new"] / g("signups") if g("signups") else None)} of form submissions. Source: Brevo API.</p>'
              + table(['"I am a…" (confirmed, this period)', 'Subscribers'], [(E(str(k)), f'{v:,}') for k, v in brevo['roles']], 'No new confirmed subscribers in this period.'))
    else:
        bh = f'<p class="muted">Confirmed subscribers: {brevo or "not loaded."}</p>'
    signup_html = (f'<div class="kpis" style="margin-top:0">{kpi("Form submissions", fmt_n(g("signups")), "people who sent the form (before confirming)")}'
                   f'{kpi("Sign-up rate", fmt_pct(g("signup_rate")), "visitors who sent the form")}</div>'
                   + table(['Page the form was sent from', 'Submissions', 'Page visitors', 'Conversion'], sp, nd)
                   + table(['"I am a…" answer (submissions)', 'Submissions'], sr, '') + bh)
    _n = SITE["name"]
    if " " in _n:
        _lead, _accent = _n.rsplit(" ", 1)
        LOGO = f'{E(_lead)} <span>{E(_accent)}</span>'
    else:
        LOGO = f'<span>{E(_n)}</span>'
    progs = sorted({p['slug'] for p in (g('aff_by_programme') or [])}, key=lambda x: -sum((g('aff_matrix') or {}).get(x, {}).values()))
    aff_prog_html = table(["Programme", "Affiliate clicks", "Pages clicked from"], [(E(p['slug']), f"{p['clicks']:,}", ', '.join(f'<code>{E(a)}</code> ({b})' for a, b in p['pages'][:4])) for p in (g('aff_by_programme') or [])], 'No affiliate clicks in this period')
    aff_pages_html = table(["Page", "Affiliate clicks"], [(f'<code>{E(a)}</code>', f"{b:,}") for a, b in (g('aff_by_page') or [])], 'No affiliate clicks in this period')
    mpages = [a for a, _ in (g('aff_by_page') or [])]
    aff_matrix_html = table(["Page"] + [E(x) for x in progs] + ["Total"], [[f'<code>{E(pg_)}</code>'] + [f"{(g('aff_matrix') or {}).get(x, {}).get(pg_, 0):,}" for x in progs] + [f"{b:,}"] for pg_, b in (g('aff_by_page') or [])], 'No affiliate clicks in this period') if progs else '<div class="none">No affiliate clicks in this period.</div>'
    legacy_html = f'<p class="muted">Includes {g("legacy_aff"):,} older inline-link clicks that were recorded as ordinary outbound links to an affiliate website.</p>' if g('legacy_aff') else ''
    return f'''<!doctype html><html lang="en-GB"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow"><title>Private stats – {E(SITE["name"])}</title><style>{CSS}</style></head><body><div class="wrap">
<header><div><h1>{LOGO} · private stats</h1>
<div class="muted">{start:%d %b %Y} – {end:%d %b %Y} (UK time) · generated {now:%d %b %Y, %H:%M} UK time · provider: {E(CFG.get("provider") or "not set")}</div></div>
<div class="muted">Private: this file is not part of the published site.</div></header>
{banner}
<div class="kpis">{kpis}</div>
<div class="grid">
<div class="card wide"><h2>Page views per day</h2>{chart(g("daily")) if not empty else '<div class="none">No data yet.</div>'}</div>
<div class="card wide"><h2>Top pages</h2>{table(["Page", "Views", "Visitors", "Entrances", "Avg time", "Visit-site clicks", "Affiliate clicks", "Click-through"], pages, nd)}
<p class="muted">Click-through = share of a page's visitors who clicked a "Visit …" button to a software provider. This is the conversion rate that drives affiliate income.</p></div>
<div class="card wide"><h2>"Visit site" clicks per product</h2>{table(["Product", "Clicks", "Affiliate clicks", "People", "By placement (featured = Featured card)", "Top pages clicked from"], prods, nd)}</div>
<div class="card"><h2>Affiliate clicks by programme</h2>{aff_prog_html}</div>
<div class="card"><h2>Affiliate clicks by page</h2>{aff_pages_html}</div>
<div class="card wide"><h2>Affiliate clicks: programme × page</h2>{aff_matrix_html}{legacy_html}</div>
<div class="card"><h2>Where visitors came from</h2>{table(["Channel", "Visits", "Share"], share_rows(g("channels") or [], vis), nd)}</div>
<div class="card"><h2>Top referrers / search sources</h2>{table(["Source", "Channel", "Visits"], [(E(s), E(c), f"{v:,}") for (c, s), v in (g("sources") or [])], nd)}</div>
<div class="card"><h2>Devices</h2>{table(["Device", "Visits", "Share"], share_rows(g("devices") or [], vis), nd)}{table(["Operating system", "Visits", "Share"], share_rows(g("systems") or [], vis), "") if not empty else ""}</div>
<div class="card"><h2>Countries</h2>{table(["Country", "Visits", "Share"], share_rows(g("countries") or [], vis), nd)}</div>
<div class="card"><h2>"Start here" buttons</h2>{table(["Button (preset)", "Clicks"], starts, nd)}</div>
<div class="card"><h2>Filter usage</h2>{table(["Filter", "Times switched on"], filt, nd)}{table(["Most-used combinations", "Times"], combos, "") if not empty else ""}
<p class="muted">{"" if empty else f"Search box used {g('searches'):,} times (we never record what was typed). "}</p></div>
<div class="card"><h2>Other outbound links</h2>{table(["Website", "Clicks"], [(E(h), f"{v:,}") for h, v in (g("outlinks") or [])], nd)}</div>
<div class="card wide"><h2>Email sign-ups (Free MTD Ready Kit)</h2>{signup_html}</div>
<div class="card wide"><h2>Affiliate earnings</h2>{earn_html}</div>
</div>
<p class="muted">Avg engaged time counts only seconds when the tab was visible and the visitor had scrolled, clicked or typed in the last minute, so it is usually lower than "time on page" in Google Analytics. Bots are excluded. Visitors are counted by GoatCounter's random session ID (resets after 8 hours), not cookies.</p>
</div></body></html>'''

# ---------------- aggregated stats API (weekly report) ----------------
import time as _time
import urllib.parse as _up

def _gc_get(code, token, path, params):
    """GET from GoatCounter's aggregated stats API, staying under the 4 requests/second limit."""
    url = f'https://{code}.goatcounter.com/api/v0{path}?' + _up.urlencode(params, doseq=True)
    for attempt in range(5):
        _time.sleep(0.3)
        req = urllib.request.Request(url, headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.loads(resp.read() or b'{}')
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 4:
                _time.sleep(2 * (attempt + 1)); continue
            raise

def _utc_range(start, end):
    """London dates start..end (inclusive) -> UTC start/end timestamps for the API."""
    s = dt.datetime.combine(start, dt.time(0), LON).astimezone(dt.timezone.utc)
    e = dt.datetime.combine(end + dt.timedelta(days=1), dt.time(0), LON).astimezone(dt.timezone.utc) - dt.timedelta(seconds=1)
    return s.strftime('%Y-%m-%dT%H:%M:%SZ'), e.strftime('%Y-%m-%dT%H:%M:%SZ')

def gc_hits(code, token, start, end):
    """All paths (pages and events) with their counts for start..end, following pagination (exclude_paths)."""
    s, e = _utc_range(start, end)
    hits, seen = [], []
    while True:
        params = {'start': s, 'end': e, 'limit': 100}
        if seen: params['exclude_paths'] = ','.join(str(i) for i in seen)
        d = _gc_get(code, token, '/stats/hits', params)
        batch = d.get('hits') or []
        hits += batch
        seen += [h['path_id'] for h in batch]
        if not d.get('more') or not batch: break
    tot = _gc_get(code, token, '/stats/total', {'start': s, 'end': e})
    return hits, tot

def _norm_page(p):
    if p and p.startswith('/') and not p.endswith('/') and '.' not in p.rsplit('/', 1)[-1]: p += '/'
    return p or '/'

def analyse_hits(hits, tot):
    """Build the subset of analyse() results the weekly report needs, from aggregated hits.
    GoatCounter's aggregated counts are visits (unique visitors per path per period), not raw clicks."""
    pages = defaultdict(lambda: {'views': 0, 'visitors': 0})
    prod = defaultdict(lambda: {'clicks': 0, 'aff': 0, 'cta': Counter(), 'from': Counter()})
    aff_prog = defaultdict(Counter); aff_pages = Counter(); legacy = 0; signups = 0; events = 0
    for h in hits:
        path, n = h['path'], h['count']
        if not h.get('event'):
            p = _norm_page(path); pages[p]['views'] += n; pages[p]['visitors'] += n
            continue
        events += n
        kind, args, page = split_event(path)
        page = _norm_page(page) if page else page
        if kind == 'signup': signups += n
        elif kind == 'out' and len(args) >= 2:
            if args[0] in ('aff', 'site'):
                slug, is_aff = args[1], args[0] == 'aff'
            elif args[0] == 'link' and args[1].lower().removeprefix('www.') in AFF_HOSTS:
                slug, is_aff = AFF_HOSTS[args[1].lower().removeprefix('www.')], True; legacy += n
            else:
                continue
            prod[slug]['clicks'] += n; prod[slug]['aff'] += n if is_aff else 0
            prod[slug]['cta'][args[2] if len(args) > 2 else 'visit'] += n; prod[slug]['from'][page] += n
            if is_aff: aff_prog[slug][page] += n; aff_pages[page] += n
    total = tot.get('total', 0); total_ev = tot.get('total_events', 0)
    page_sum = sum(p['views'] for p in pages.values())
    return {
        'visitors': max(total - total_ev, 0), 'pageviews': page_sum, 'gc_total_incl_events': total,
        'events': events, 'signups': signups, 'legacy_aff': legacy,
        'pages': sorted(({'path': k, 'views': v['views'], 'visitors': v['visitors']} for k, v in pages.items()), key=lambda x: -x['views']),
        'out_clicks': sum(p['clicks'] for p in prod.values()), 'aff_clicks': sum(p['aff'] for p in prod.values()),
        'aff_by_programme': sorted(({'slug': k, 'clicks': sum(v.values()), 'pages': v.most_common()} for k, v in aff_prog.items()), key=lambda x: -x['clicks']),
        'aff_by_page': aff_pages.most_common(), 'aff_matrix': {k: dict(v) for k, v in aff_prog.items()},
        'products': sorted(({'slug': k, 'clicks': v['clicks'], 'aff': v['aff'], 'cta': v['cta'].most_common(),
                             'from': v['from'].most_common(3)} for k, v in prod.items()), key=lambda x: -x['clicks']),
        'featured_clicks': sorted(({'slug': k, 'clicks': v['cta'].get('featured', 0), 'total_clicks': v['clicks'],
                                    'cta': v['cta'].most_common(), 'from': v['from'].most_common(3)}
                                   for k, v in prod.items() if v['cta'].get('featured')), key=lambda x: -x['clicks']),
    }

# ---------------- weekly report ----------------
def _chg(cur, prev):
    if prev in (None, 0): return 'new' if cur else 'no change'
    d = cur - prev; pct = d / prev * 100
    return f'{"+" if d > 0 else ""}{d:,} ({"+" if pct > 0 else ""}{pct:.0f}%)'

def weekly_report(rows, start, end, source, precomputed=None):
    """Returns (html, text) for the 7 days start..end compared with the 7 days before."""
    p_start = start - dt.timedelta(days=7); p_end = end - dt.timedelta(days=7)   # same weekdays the week before
    if precomputed is not None:
        A, P = precomputed
    else:
        A = analyse(rows, start, end) if rows is not None else None
        P = analyse(rows, p_start, p_end) if rows is not None else None
    gen = dt.datetime.now(LON)
    title = f'{SITE["name"]}: weekly report, {start:%a %d %b} to {end:%a %d %b %Y}'
    if (end - start).days != 6: title = title.replace('weekly report,', 'weekly report (week so far),', 1)
    if A is None:
        msg = 'No data: ' + source
        return (f'<!doctype html><html><body><h1>{E(title)}</h1><p>{E(msg)}</p></body></html>', f'{title}\n{msg}\n')
    kpis = [('Visitors', A['visitors'], P['visitors'])]
    if 'gc_total_incl_events' not in A: kpis.append(('Page views', A['pageviews'], P['pageviews']))
    kpis += [
            ('Affiliate clicks', A['aff_clicks'], P['aff_clicks']),
            ('All "Visit site" clicks (affiliate + non-affiliate)', A['out_clicks'], P['out_clicks']),
            ('Email sign-up form submissions', A['signups'], P['signups'])]
    if 'gc_total_incl_events' in A:
        kpis.append(('GoatCounter dashboard total (visits incl. event visits)', A['gc_total_incl_events'], P['gc_total_incl_events']))
    top = A['pages'][:10]
    prev_views = {p['path']: p['views'] for p in P['pages']}
    progs = [p['slug'] for p in A['aff_by_programme']]
    for p in P['aff_by_programme']:
        if p['slug'] not in progs: progs.append(p['slug'])
    cur_prog = {p['slug']: p['clicks'] for p in A['aff_by_programme']}
    prev_prog = {p['slug']: p['clicks'] for p in P['aff_by_programme']}
    pages = [a for a, _ in A['aff_by_page']]
    for a, _ in P['aff_by_page']:
        if a not in pages: pages.append(a)
    cur_pg, prev_pg = dict(A['aff_by_page']), dict(P['aff_by_page'])
    matrix_pages = [a for a, _ in A['aff_by_page']]

    # plain text
    t = [title, f'Compared with the previous week, {p_start:%a %d %b} to {p_end:%a %d %b %Y}. Source: {source}.', '']
    t.append('SUMMARY')
    for lab, c, p in kpis: t.append(f'  {lab}: {c:,}  (previous week {p:,}; change {_chg(c, p)})')
    t += ['', 'TOP PAGES (views)']
    for i, p in enumerate(top, 1): t.append(f'  {i}. {p["path"]}: {p["views"]:,} views, {p["visitors"]:,} visitors (previous week {prev_views.get(p["path"], 0):,})')
    if not top: t.append('  none')
    feat = {p['slug']: p for p in A.get('featured_clicks', [])}
    feat_prev = {p['slug']: p for p in P.get('featured_clicks', [])}
    feat_slugs = sorted(set(feat) | set(feat_prev) | {'tradekit'})
    t += ['', 'FEATURED PRODUCT CLICKS (paid Featured placement, e.g. TradeKit January #1)']
    for s_ in feat_slugs:
        cur = feat.get(s_, {}); prv = feat_prev.get(s_, {})
        cta_txt = ', '.join(f'{k} {v:,}' for k, v in cur.get('cta', [])) or 'none recorded'
        t.append(f"  {s_}: {cur.get('clicks', 0):,} Featured-card clicks, {cur.get('total_clicks', 0):,} total Visit-site clicks "
                 f"(previous week {prv.get('clicks', 0):,} Featured-card; change {_chg(cur.get('clicks', 0), prv.get('clicks', 0))}); by placement: {cta_txt}")
    t += ['', 'AFFILIATE CLICKS BY PROGRAMME']
    for s_ in progs: t.append(f'  {s_}: {cur_prog.get(s_, 0):,} (previous week {prev_prog.get(s_, 0):,}; change {_chg(cur_prog.get(s_, 0), prev_prog.get(s_, 0))})')
    if not progs: t.append('  none')
    t += ['', 'AFFILIATE CLICKS BY PAGE']
    for a in pages: t.append(f'  {a}: {cur_pg.get(a, 0):,} (previous week {prev_pg.get(a, 0):,})')
    if not pages: t.append('  none')
    t += ['', 'AFFILIATE CLICKS: PROGRAMME x PAGE']
    for a in matrix_pages: t.append(f'  {a}: ' + ', '.join(f'{s_} {A["aff_matrix"].get(s_, {}).get(a, 0)}' for s_ in progs if A['aff_matrix'].get(s_, {}).get(a, 0)))
    if not matrix_pages: t.append('  none')
    if A['legacy_aff']: t.append(f'\nNote: includes {A["legacy_aff"]} older inline affiliate-link clicks recorded as ordinary outbound links.')
    t += ['', f'Generated {gen:%d %b %Y %H:%M} UK time. Affiliate networks report their own clicks and sales; these are clicks on our site.']
    text = '\n'.join(t) + '\n'

    # html
    def tbl(head, rows_, empty='none'):
        if not rows_: return f'<p style="color:#5b6475">{E(empty)}</p>'
        th = ''.join(f'<th style="text-align:{"left" if i == 0 else "right"};border-bottom:2px solid #dfe3ea;padding:4px 8px">{E(h)}</th>' for i, h in enumerate(head))
        tr = ''.join('<tr>' + ''.join(f'<td style="text-align:{"left" if i == 0 else "right"};border-bottom:1px solid #eee;padding:4px 8px">{c}</td>' for i, c in enumerate(r)) + '</tr>' for r in rows_)
        return f'<table style="border-collapse:collapse;width:100%;font-size:14px"><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table>'
    h = [f'<!doctype html><html lang="en-GB"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{E(title)}</title></head>',
         '<body style="margin:0;padding:16px;font:15px/1.5 -apple-system,Segoe UI,Roboto,Arial,sans-serif;color:#14213d">',
         f'<h1 style="font-size:20px;margin:0 0 4px">{E(title)}</h1>',
         f'<p style="color:#5b6475;margin:0 0 12px">Compared with the previous week, {p_start:%a %d %b} to {p_end:%a %d %b %Y}.</p>',
         '<h2 style="font-size:16px">Summary</h2>',
         tbl(['Metric', 'This week', 'Previous week', 'Change'], [(E(l), f'{c:,}', f'{p:,}', E(_chg(c, p))) for l, c, p in kpis]),
         '<h2 style="font-size:16px">Top pages</h2>',
         tbl(['Page', 'Views', 'Visitors', 'Views previous week'], [(f'<code>{E(p["path"])}</code>', f'{p["views"]:,}', f'{p["visitors"]:,}', f'{prev_views.get(p["path"], 0):,}') for p in top], 'No visits this week'),
         '<h2 style="font-size:16px">Featured product clicks</h2>',
         tbl(['Product', 'Featured-card clicks', 'Total Visit-site clicks', 'Previous week Featured-card', 'By placement'],
             [(E(s_), f"{feat.get(s_, {}).get('clicks', 0):,}", f"{feat.get(s_, {}).get('total_clicks', 0):,}",
               f"{feat_prev.get(s_, {}).get('clicks', 0):,}",
               E(', '.join(f'{k} {v:,}' for k, v in feat.get(s_, {}).get('cta', [])) or 'none recorded')) for s_ in feat_slugs],
             'No Featured clicks'),
         '<h2 style="font-size:16px">Affiliate clicks by programme</h2>',
         tbl(['Programme', 'Clicks', 'Previous week', 'Change'], [(E(s_), f'{cur_prog.get(s_, 0):,}', f'{prev_prog.get(s_, 0):,}', E(_chg(cur_prog.get(s_, 0), prev_prog.get(s_, 0)))) for s_ in progs], 'No affiliate clicks'),
         '<h2 style="font-size:16px">Affiliate clicks by page</h2>',
         tbl(['Page', 'Clicks', 'Previous week'], [(f'<code>{E(a)}</code>', f'{cur_pg.get(a, 0):,}', f'{prev_pg.get(a, 0):,}') for a in pages], 'No affiliate clicks'),
         '<h2 style="font-size:16px">Affiliate clicks: programme × page</h2>',
         tbl(['Page'] + progs + ['Total'], [[f'<code>{E(a)}</code>'] + [f'{A["aff_matrix"].get(s_, {}).get(a, 0):,}' for s_ in progs] + [f'{cur_pg.get(a, 0):,}'] for a in matrix_pages], 'No affiliate clicks')]
    if A['legacy_aff']: h.append(f'<p style="color:#5b6475">Includes {A["legacy_aff"]} older inline affiliate-link clicks recorded as ordinary outbound links.</p>')
    h.append(f'<p style="color:#5b6475;font-size:13px">Generated {gen:%d %b %Y %H:%M} UK time from {E(source)}. Affiliate networks report their own clicks and sales; these are clicks on our site.</p></body></html>')
    return '\n'.join(h), text

def weekly_range(to=None):
    """Last complete Monday-Sunday week before today (or the week ending on --to)."""
    if to: end = dt.date.fromisoformat(to)
    else:
        today = dt.datetime.now(LON).date()
        end = today - dt.timedelta(days=today.weekday() + 1)   # most recent Sunday
    return end - dt.timedelta(days=6), end

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--days', type=int, default=30); ap.add_argument('--from', dest='frm'); ap.add_argument('--to')
    ap.add_argument('--csv'); ap.add_argument('--sample', action='store_true'); ap.add_argument('--out')
    ap.add_argument('--report', choices=['weekly'], help='write a weekly report (stats/weekly-report.html and .txt) for the last complete Mon-Sun week, compared with the week before')
    a = ap.parse_args()
    end = dt.date.fromisoformat(a.to) if a.to else dt.datetime.now(LON).date()
    start = dt.date.fromisoformat(a.frm) if a.frm else end - dt.timedelta(days=a.days - 1)
    if a.report == 'weekly' and not a.frm:
        start, end = weekly_range(a.to)
    os.makedirs(OUT_DIR, exist_ok=True)
    out = a.out or (f'{OUT_DIR}/sample.html' if a.sample else f'{OUT_DIR}/index.html')
    token = os.environ.get('GOATCOUNTER_TOKEN', '').strip()
    prov, code = CFG.get('provider'), CFG.get('site_id')
    A, state, note = None, 'empty', ''
    ROWS = [None]
    if a.sample:
        ROWS[0] = sample_rows(start - dt.timedelta(days=7), end); A, state = analyse(ROWS[0], start, end), 'sample'
    elif a.csv:
        ROWS[0] = parse_rows(read_csv_text(a.csv)); A, state, note = analyse(ROWS[0], start, end), 'live', f'GoatCounter export file {os.path.basename(a.csv)}'
    elif a.report == 'weekly' and token and prov == 'goatcounter' and code and not a.sample and not a.csv:
        state = 'agg'   # handled below with the aggregated stats API
    elif not prov or not code:
        note = 'Analytics isn\'t switched on yet, so nothing has been collected. To start: (1) create a free GoatCounter account and pick a site code; (2) put <code>"provider": "goatcounter"</code> and <code>"site_id": "&lt;your code&gt;"</code> in <code>config/analytics.json</code>, rebuild and publish; (3) in GoatCounter, switch on Settings → Data collection → "Individual pageviews" and create an API key (read/export permission); (4) run <code>GOATCOUNTER_TOKEN=… python3 scripts/stats.py</code>.'
    elif prov != 'goatcounter':
        note = f'Provider "{E(prov)}" is set, but this dashboard script only knows how to read GoatCounter so far.'
    elif not token:
        note = f'Tracking is configured for GoatCounter site <code>{E(code)}</code>, but no API token was given. Run with <code>GOATCOUNTER_TOKEN=…</code> set to load real numbers.'
    else:
        try:
            ROWS[0] = parse_rows(gc_export(code, token)); A, state, note = analyse(ROWS[0], start, end), 'live', f'GoatCounter ({code}.goatcounter.com)'
        except urllib.error.HTTPError as e:
            msg = e.read().decode('utf-8', 'replace')[:300]
            note = f'Could not read GoatCounter (HTTP {e.code}): {E(msg)}. If it mentions individual pageviews, switch on Settings → Data collection → "Individual pageviews".'
        except Exception as e:
            note = f'Could not read GoatCounter: {E(str(e))}'
    if state == 'live' and A and A['pageviews'] == 0 and A['events'] == 0:
        A, state, note = None, 'empty', f'Connected to {E(note)}, but nothing was recorded between {start:%d %b} and {end:%d %b %Y}.'
    if a.report == 'weekly' and state == 'agg':
        p_start = start - dt.timedelta(days=7); p_end = end - dt.timedelta(days=7)
        try:
            h1, t1 = gc_hits(code, token, start, end)
            h2, t2 = gc_hits(code, token, p_start, p_end)
            A1, P1 = analyse_hits(h1, t1), analyse_hits(h2, t2)
            src = (f'GoatCounter aggregated stats API ({code}.goatcounter.com). Counts are GoatCounter visits '
                   '(unique visitors per path), so a visitor who views a page or clicks a link several times counts once')
            html_r, text_r = weekly_report(None, start, end, src, precomputed=(A1, P1))
            state = 'live'
        except urllib.error.HTTPError as e:
            msg = e.read().decode('utf-8', 'replace')[:300]
            html_r, text_r = weekly_report(None, start, end, f'Could not read GoatCounter (HTTP {e.code}): {msg}')
            state = 'error'
        except Exception as e:
            html_r, text_r = weekly_report(None, start, end, f'Could not read GoatCounter: {e}')
            state = 'error'
        base = a.out[:-5] if a.out and a.out.endswith('.html') else (a.out[:-4] if a.out and a.out.endswith('.txt') else (a.out or f'{OUT_DIR}/weekly-report'))
        os.makedirs(os.path.dirname(os.path.abspath(base)), exist_ok=True)
        open(base + '.html', 'w').write(html_r); open(base + '.txt', 'w').write(text_r)
        print(f'Wrote {base}.html and {base}.txt (weekly report {start} to {end}, {state})')
        if state != 'live': sys.exit(2)
        return
    brevo = brevo_signups(start, end) if state != 'sample' else 'sample mode (Brevo not contacted).'
    open(out, 'w').write(render(A, start, end, state, note, earnings(start, end) if state != 'sample' else None, brevo))
    print(f'Wrote {out} ({state})')
    if a.report == 'weekly':
        src = note if state == 'live' else ('SAMPLE DATA (made up)' if state == 'sample' else re.sub('<[^>]+>', '', note) or 'no data')
        html_r, text_r = weekly_report(ROWS[0], start, end, src)
        base = a.out[:-5] if a.out and a.out.endswith('.html') else (a.out or f'{OUT_DIR}/weekly-report')
        open(base + '.html', 'w').write(html_r); open(base + '.txt', 'w').write(text_r)
        print(f'Wrote {base}.html and {base}.txt (weekly report {start} to {end}, {state})')
        if state not in ('live', 'sample'): sys.exit(2)

if __name__ == '__main__':
    main()
