"""Keep Claude evidence separate from parser observations and independent audit."""
from datetime import date
from urllib.parse import urlsplit
import re


def official(url, roots):
    if not isinstance(url, str) or len(url) > 1500 or re.search(r'[\s<>\\]', url):
        return False
    try:
        u = urlsplit(url)
        return (u.scheme == 'https' and u.netloc == u.hostname and u.path not in ('', '/')
                and any(u.hostname == h or u.hostname.endswith('.'+h) for h in roots))
    except (ValueError, TypeError):
        return False


def clean(entry, roots, today):
    if not isinstance(entry, dict):
        return None
    keys = ('product', 'condition', 'source', 'checked', 'evidence', 'kind')
    if any(not isinstance(entry.get(k), str) or not entry[k].strip() or len(entry[k]) > 1000 for k in keys):
        return None
    if entry.get('verified') is not True or not official(entry['source'], roots):
        return None
    try:
        age = (today-date.fromisoformat(entry['checked'])).days
        if not 0 <= age < 7 or date.fromisoformat(entry.get('valid_until','9999-12-31')) < today:
            return None
    except (TypeError, ValueError):
        return None
    if entry['kind'] not in ('gesv','individual','islamic'):
        return None
    proof = entry['evidence'].replace(',', '.')
    if entry['kind'] == 'gesv' and not all(re.search(r'ГЭСВ|ЖТСМ|эффективн', v, re.I) and
            re.search(r'\d\s*%', v) for v in (proof,entry['condition'])):
        return None
    numbers = lambda s: set(re.findall(r'\d+(?:\.\d+)?', s.replace(',', '.')))
    if not numbers(entry['condition']) <= numbers(proof):
        return None
    return {k: entry[k] for k in keys}


def attach(market, ledger, today):
    tasks = []
    for bank in market.get('banks', []):
        credit = bank.get('credit') or {}
        legal = bank['legal']
        roots = sorted({urlsplit(u).hostname.removeprefix('www.') for u in
                        (bank.get('url'), credit.get('url')) if u and urlsplit(u).hostname})
        records = ledger.get(legal, [])
        if not isinstance(records, list):
            records = []
        accepted = {}
        for entry in records:
            if not isinstance(entry,dict) or entry.get('bank') != bank['name']:
                continue
            product = entry.get('product')
            if isinstance(product,str) and product.strip():
                accepted[product.strip().casefold()] = clean(entry, roots, today)
        bank['research'] = [x for x in accepted.values() if x]
        missing = [v for v in [credit,*credit.get('products',[])] if not v.get('rates')]
        if missing:
            tasks.append(dict(bank=bank['name'],legal=legal,domains=roots,
                observations=[dict(url=v.get('url'),reason=v.get('status'),day=v.get('day')) for v in missing],
                last_verified=max((x['checked'] for x in bank['research']),default=None)))
    tasks.sort(key=lambda x: (x['last_verified'] or '',x['bank']))
    return dict(day=today.isoformat(),total=len(tasks),items=tasks)
