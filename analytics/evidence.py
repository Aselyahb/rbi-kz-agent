"""Count exact, independently reviewed claims. Model-supplied totals are ignored."""
import hashlib
import json
from datetime import date

FIELDS = {
    'indicators': ('name', 'value', 'unit', 'period', 'url'),
    'events': ('title', 'date', 'url'),
    'competitors': ('bank', 'category', 'condition', 'checked', 'url'),
}
BCC = 'https://www.bcc.kz/business/loans/ip-online-credit/'
CONFLICT = 'Расхождение BCC: блок условий — 25–32,5% (ГЭСВ 29,91–38,01%), описание — 25–35,5% (ГЭСВ 28,07–42,08%). Не сравнивать до уточнения.'


def key(region, group, item):
    values = [region, group] + [item.get(k) for k in FIELDS[group]]
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def audit(data, ledger, day):
    totals = dict(verified=0, mismatch=0, not_found=0, outdated=0, pending=0, archived=0)
    rows = []
    seen = set()
    for group, fields in FIELDS.items():
        for item in data.get(group, []):
            token = key(data['region'], group, item)
            if token in seen:
                continue
            seen.add(token)
            proof = ledger.get(token, {})
            state = proof.get('state', 'pending')
            if not proof.get('note') or state not in totals or not proof.get('date'):
                state = 'pending'
            if any(item.get(k) in (None, '') for k in fields):
                state = 'not_found'
            if state == 'verified' and group == 'competitors' and (day-date.fromisoformat(item['checked'])).days > 7:
                state = 'outdated'
            period = item.get('period', '')
            if group == 'indicators' and period.startswith('на ') and state == 'verified':
                try:
                    if (day-date.fromisoformat(period[3:])).days > 45:
                        state = 'outdated'
                except ValueError:
                    pass
            if group == 'indicators' and item.get('archived_since'):
                state = 'archived'
            totals[state] += 1
            rows.append(dict(token=token, label=item.get('name') or item.get('title') or
                             (item.get('bank','')+' · '+item.get('category','')),
                             url=item.get('url'), state=state, note=proof.get('note',''),
                             date=proof.get('date','')))
    return totals, rows


def retain_indicators(data, previous, ledger):
    if not previous or previous.get('region') != data.get('region'):
        return
    current = {i['name'] for i in data['indicators']}
    retired = set(data.get('retired_indicators', []))
    for item in previous.get('indicators', []):
        if item['name'] in current or item['name'] in retired:
            continue
        proof = ledger.get(key(data['region'], 'indicators', item), {})
        if proof.get('state') != 'verified' or not proof.get('date') or not proof.get('note'):
            continue
        data['indicators'].append(dict(item, archived_since=item.get('archived_since') or
            proof['date'], status='verified'))
        current.add(item['name'])


def with_offers(data, extra):
    offers = list(data['competitors'])
    if extra.get('region') == data.get('region'):
        existing = {(x['bank'], x['url']) for x in offers}
        offers.extend(x for x in extra.get('offers', []) if (x['bank'],x['url']) not in existing)
    return dict(data, competitors=offers)
