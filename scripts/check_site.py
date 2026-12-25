#!/usr/bin/env python3
"""Checks a built site (./dist or a live base URL): JSON-LD parses, FAQPage text matches visible text,
ItemList items, no personal emails, table dash cells, title/description SERP length and repeated words, favicon markup,
duplicate headings, and H1 words in the page text.
Usage: python3 scripts/check_site.py [dist|https://...] [paths...]"""
import sys, re, json, html, os, urllib.request
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
from seo_width import title_px, desc_px, TITLE_MAX_PX, TITLE_MAX_CHARS, TITLE_MIN_CHARS, DESC_MAX_PX, DESC_MAX_CHARS, repeated_words

src = sys.argv[1] if len(sys.argv) > 1 else 'dist'
paths = sys.argv[2:] or None

def get(p):
    if src.startswith('http'):
        req = urllib.request.Request(src.rstrip('/') + p + ('?nocache=' + str(os.getpid())), headers={'User-Agent': 'Mozilla/5.0 site-check'})
        return urllib.request.urlopen(req, timeout=30).read().decode()
    fp = os.path.join(src, p.lstrip('/')); fp += 'index.html' if fp.endswith('/') else ''
    return open(fp).read()

if paths is None:
    paths = []
    walk_root = src if not src.startswith('http') else 'dist'
    for d, _, fs in os.walk(walk_root):
        for f in fs:
            if f == 'index.html':
                paths.append('/' + os.path.relpath(d, walk_root).replace('.', '').strip('/') + ('/' if d != walk_root else ''))
    paths = sorted(set(p.replace('//', '/') for p in paths))

def norm(t): return re.sub(r'\s+', ' ', html.unescape(t)).strip()
def visible(h):
    h = re.sub(r'<script.*?</script>|<style.*?</style>', ' ', h, flags=re.S)
    return norm(re.sub(r'<[^>]+>', '', h))

def attr(h, pattern):
    m = re.search(pattern, h, re.I | re.S)
    return html.unescape(m.group(1)) if m else ''

STOP = {
    'a', 'an', 'and', 'as', 'at', 'be', 'by', 'for', 'from', 'if', 'in', 'into', 'is', 'it',
    'of', 'on', 'or', 'the', 'to', 'vs', 'we', 'you', 'your', 'when', 'what', 'who', 'how',
    'why', 'with', 'our', 'this', 'that', 'are', 'was', 'were', 'not', 'its',
}

bad = 0; faqs = 0
title_map = {}
# Owner-approved exact meta, rendered verbatim by build.py's exact_meta bypass.
# Exempt only this exact path/title/description triple from SERP width/length
# caps; any change to the wording is checked normally again.
EXACT_META = {
    '/guides/hmrc-mtd-letter-april-2027-what-to-do/': (
        'HMRC Says I Need MTD Software From April 2027: What To Do Next',
        'Just received an HMRC letter or Self Assessment banner about Making Tax Digital for April 2027? Here is the plain-English checklist of what to do—and what not to waste money on.',
    ),
    '/guides/best-mtd-software-cis-subcontractors/': (
        'Best MTD Software for CIS Subcontractors (Checked 2027 Prices)',
        'Need Making Tax Digital software that handles Construction Industry Scheme (CIS) deductions on your tax return? Compare all price-checked HMRC-recognised options.',
    ),
    '/guides/xero-vs-quickbooks-vs-freeagent-mtd-sole-traders/': (
        'Xero vs QuickBooks vs FreeAgent for MTD Sole Traders (2027 Prices)',
        'Compare Xero, QuickBooks and FreeAgent for MTD sole traders: checked prices, VAT, free bank routes, tax return and CIS cover.',
    ),
    '/guides/best-free-mtd-bridging-software-spreadsheets/': (
        'Best Free MTD Bridging Software for Spreadsheets (Checked)',
        'Compare free MTD bridging software for spreadsheet records, including which plans cover quarterly updates and the tax return, limits and catches.',
    ),
    '/guides/cheapest-mtd-software-uk-landlords-under-10-month/': (
        'Cheapest MTD Software for UK Landlords Under £10/month',
        'Compare the cheapest MTD software for UK landlords under £10 a month, including free filing, annual plans, per-submission costs, VAT and tax return limits.',
    ),
}
personal = re.compile(r'danwyatt398|dthomas838485|@gmail\.com|@icloud\.com', re.I)
seen_favicon_files = False

if not src.startswith('http'):
    ico = os.path.join(src if src != 'dist' else 'dist', 'favicon.ico')
    # when src is 'dist'
    ico = os.path.join(ROOT, 'dist', 'favicon.ico') if src in ('dist', './dist') else os.path.join(src, 'favicon.ico')
    svg = os.path.join(os.path.dirname(ico), 'assets', 'favicon.svg')
    if not os.path.isfile(ico):
        print('MISSING FILE', ico); bad += 1
    if not os.path.isfile(svg):
        print('MISSING FILE', svg); bad += 1
    seen_favicon_files = True


# Semantic contradiction check (Dan rule 24 Dec 2026): genuinely-free list
# must not contain no-standalone-free / pay-per-filing products; Coconut row
# must not show genuinely free.
if not src.startswith('http'):
    import json as _json
    _gf = set(_json.load(open(os.path.join(ROOT, 'config/genuinely-free.json')))['genuinely_free'])
    _prods = _json.load(open(os.path.join(ROOT, 'dist/data/products.json')))['products']
    for _p in _prods:
        _pt = (_p.get('price_text') or '').lower(); _pn = (_p.get('price_note') or '').lower()
        if _p['slug'] in _gf and ('no standalone free' in _pt or 'no standalone free' in _pn):
            print('SEMANTIC FREE CONTRADICTION', _p['slug']); bad += 1
        if _p.get('genuinely_free') != (_p['slug'] in _gf):
            print('GENUINELY FREE MISMATCH', _p['slug']); bad += 1
    if 'coconut-free' in _gf or 'filethat' in _gf:
        print('SEMANTIC FREE CONTRADICTION coconut/filethat in free list'); bad += 1

# Count/years drift guard (25 Dec 2026): every rendered price-checked count
# must equal dist/data/products.json counts.price_checked (single build
# variable N_PRICE_CHECKED); experience is 25+ years everywhere.
if not src.startswith('http'):
    _counts = _json.load(open(os.path.join(ROOT, 'dist/data/products.json')))['counts']
    _n = _counts['price_checked']
    for _root, _dirs, _files in os.walk(os.path.join(ROOT, 'dist')):
        for _f in _files:
            if not _f.endswith(('.html', '.txt')): continue
            _t = open(os.path.join(_root, _f)).read()
            for _m in re.finditer(r'(\d+) (?:price-checked|prices were checked|product listings in our directory whose prices)', _t):
                if int(_m.group(1)) != _n:
                    print('PRICE-CHECKED COUNT DRIFT', os.path.join(_root, _f), _m.group(0), 'expected', _n); bad += 1
            if re.search(r'\b(?:20|25) years\b', _t):
                print('EXPERIENCE YEARS DRIFT (must be 25+ years)', os.path.join(_root, _f)); bad += 1

for p in paths:
    h = get(p); vis = visible(h)
    # Google tag duplicate guard (24 Dec 2026): exact snippet once, after <head>.
    if h.count('GTM-K4B3GR9J') != 1 or h.count('googletagmanager.com/gtm.js?id=GTM-K4B3GR9J') != 1 or h.count("gtag('js', new Date())") != 1 or '<head><script async src="https://www.googletagmanager.com/gtm.js?id=GTM-K4B3GR9J"></script>' not in h:
        print('GOOGLE TAG COUNT/POSITION FAIL', p, h.count('GTM-K4B3GR9J')); bad += 1
    for raw in re.findall(r'<script type="application/ld\+json">(.*?)</script>', h, re.S):
        try: j = json.loads(raw)
        except Exception as e: print('JSON-LD PARSE FAIL', p, e); bad += 1; continue

        # Structured-data rich-result guard (24 Dec 2026, after CIS Missing field image)
        def _walk(o):
            if isinstance(o, dict):
                yield o
                for v in o.values(): yield from _walk(v)
            elif isinstance(o, list):
                for v in o: yield from _walk(v)
        for node in _walk(j):
            t = node.get('@type')
            for k in ('url','image','logo'):
                v = node.get(k)
                if isinstance(v, str) and v and not v.startswith(('https://','http://')):
                    print('JSON-LD NON-ABSOLUTE', k, p, v); bad += 1
            if t == 'Product':
                for k in ('name','image','description','brand'):
                    if not node.get(k): print('PRODUCT MISSING', k, p, node.get('name')); bad += 1
                if not (node.get('offers') or node.get('review') or node.get('aggregateRating')):
                    print('PRODUCT MISSING offers/review/rating', p, node.get('name')); bad += 1
            if t == 'Offer':
                if node.get('price') is None or not node.get('priceCurrency') or not str(node.get('availability','')).startswith('https://schema.org/'):
                    print('OFFER INCOMPLETE', p, node); bad += 1
            if t in ('Article','BlogPosting'):
                for k in ('headline','image','datePublished','author','publisher'):
                    if not node.get(k): print('ARTICLE MISSING', k, p, node.get('headline')); bad += 1
                pub = node.get('publisher') or {}
                if isinstance(pub, dict) and not pub.get('logo'):
                    print('ARTICLE PUBLISHER MISSING logo', p, node.get('headline')); bad += 1
            if t == 'Organization' and not node.get('logo'):
                print('ORGANIZATION MISSING logo', p, node.get('name')); bad += 1
            if t == 'FAQPage' and not node.get('mainEntity'):
                print('FAQPAGE MISSING mainEntity', p); bad += 1
            if t == 'BreadcrumbList':
                for it in node.get('itemListElement') or []:
                    if it.get('position') is None or not it.get('name') or not str(it.get('item','')).startswith('https://'):
                        print('BREADCRUMB INCOMPLETE', p, it); bad += 1
        if j.get('@type') == 'FAQPage':
            faqs += 1
            for q in j['mainEntity']:
                for t in (q['name'], q['acceptedAnswer']['text']):
                    if norm(t) not in vis: print('FAQ TEXT NOT VISIBLE', p, norm(t)[:90]); bad += 1
        if j.get('@type') == 'SoftwareApplication' and 'offers' in j:
            print('THIRD-PARTY OFFER IN SOFTWAREAPPLICATION', p, j.get('name')); bad += 1
        if j.get('@type') == 'Product' and 'offers' in j:
            offer = j.get('offers') or {}
            ship = offer.get('shippingDetails') or {}
            rate = ship.get('shippingRate') or {}
            dest = ship.get('shippingDestination') or {}
            dtime = ship.get('deliveryTime') or {}
            if not (rate.get('value') == 0 and rate.get('currency') == 'GBP'
                    and dest.get('addressCountry') == 'GB'
                    and (dtime.get('handlingTime') or {}).get('maxValue') == 0
                    and (dtime.get('transitTime') or {}).get('maxValue') == 0):
                print('DIGITAL SHIPPING DETAILS INVALID', p, j.get('name')); bad += 1
            ret = offer.get('hasMerchantReturnPolicy') or {}
            if not (ret.get('applicableCountry') == 'GB'
                    and ret.get('returnPolicyCategory') == 'https://schema.org/MerchantReturnNotPermitted'
                    and str(ret.get('merchantReturnLink','')).endswith('/terms/')
                    and 'merchantReturnDays' not in ret and 'returnFees' not in ret):
                print('MERCHANT RETURN POLICY INVALID', p, j.get('name')); bad += 1
        if j.get('@type') == 'ItemList':
            for it in j['itemListElement']:
                s = it.get('item', {})
                if s.get('@type') == 'SoftwareApplication':
                    for k in ('name', 'url', 'applicationCategory', 'operatingSystem'):
                        if not s.get(k): print('ITEM MISSING', k, s.get('name')); bad += 1
                    if s['name'] not in vis: print('ITEM NAME NOT VISIBLE', s['name']); bad += 1
                    if 'offers' in s: print('THIRD-PARTY OFFER IN ITEMLIST', s['name']); bad += 1
    m = personal.findall(h)
    if m: print('PERSONAL EMAIL', p, set(m)); bad += 1
    emails = {e.rstrip('.') for e in re.findall(r'[\w.+-]+@[\w-]+\.[\w.]+', h)} - {'help@mtdsoftwarecompare.co.uk'}
    emails = {e for e in emails if not e.endswith(('.png', '.js', '.css'))}
    if emails: print('OTHER EMAIL', p, emails); bad += 1

    title = attr(h, r'<title>(.*?)</title>')
    desc = attr(h, r'<meta\s+name="description"\s+content="(.*?)"')
    if not desc:
        desc = attr(h, r'<meta\s+content="(.*?)"\s+name="description"')
    tw, dw = title_px(title), desc_px(desc)
    exact_meta = EXACT_META.get(p) == (title, desc)
    if tw > TITLE_MAX_PX and not exact_meta:
        print(f'TITLE TOO WIDE {tw:.0f}px>{TITLE_MAX_PX} {p} {title}')
        bad += 1
    if len(title) > TITLE_MAX_CHARS and not exact_meta:
        print(f'TITLE TOO LONG {len(title)}>{TITLE_MAX_CHARS} {p} {title}')
        bad += 1
    reps = repeated_words(title)
    if reps and not exact_meta:
        print(f'TITLE REPEATED WORDS {reps} {p} {title}')
        bad += 1
    if title and len(title) < TITLE_MIN_CHARS:
        print(f'TITLE SHORT {len(title)}<{TITLE_MIN_CHARS} {p} {title}')
    title_map.setdefault(title.lower(), []).append((p, title))
    if dw > DESC_MAX_PX and not exact_meta:
        print(f'DESC TOO WIDE {dw:.0f}px>{DESC_MAX_PX} {p} {desc[:140]}')
        bad += 1
    if len(desc) > DESC_MAX_CHARS and not exact_meta:
        print(f'DESC TOO LONG {len(desc)}>{DESC_MAX_CHARS} {p} {desc[:140]}')
        bad += 1
    if 'og:image' not in h:
        print('NO OG IMAGE', p); bad += 1
    if not re.search(r'<link[^>]+rel=["\'][^"\']*icon', h, re.I):
        print('NO FAVICON MARKUP', p); bad += 1

    heads = re.findall(r'<h([1-6])\b[^>]*>(.*?)</h\1>', h, re.S | re.I)
    texts = [norm(re.sub(r'<[^>]+>', '', body)) for _, body in heads]
    for text, c in Counter(t for t in texts if t).items():
        if c > 1:
            print('DUP HEADING', p, c, text); bad += 1

    # Seobility flagged this on the homepage ("words from H1 heading not found in text").
    # Applied to '/' only: long guide/kit H1s are descriptive titles, not a homepage-style hook.
    if p == '/':
        h1s = [norm(re.sub(r'<[^>]+>', '', body)) for level, body in heads if level == '1']
        main = re.search(r'<main\b[^>]*>(.*?)</main>', h, re.S | re.I)
        main_html = main.group(1) if main else h
        main_wo_h1 = re.sub(r'<h1\b[^>]*>.*?</h1>', ' ', main_html, flags=re.S | re.I)
        body_vis = visible(main_wo_h1).lower()
        body_words = set(re.findall(r"[a-z0-9']+", body_vis))
        for h1 in h1s:
            missing = []
            for w in re.findall(r"[A-Za-z0-9']+", h1):
                lw = w.lower()
                if len(lw) <= 1 or lw in STOP:
                    continue
                if lw not in body_words:
                    missing.append(w)
            if missing:
                print('H1 WORDS NOT IN TEXT', p, missing, 'from', h1)
                bad += 1

for title_key, items in sorted(title_map.items()):
    if len(items) > 1:
        pages = ', '.join(p for p, _ in items)
        print(f'DUPLICATE TITLE {pages} {items[0][1]}')
        bad += 1

print(f'Checked {len(paths)} pages, {faqs} FAQPage blocks, problems: {bad}')
sys.exit(1 if bad else 0)
