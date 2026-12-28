"""Public employer discovery. No private registries or personal identifiers."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from html import unescape
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlencode
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET
import json
import re
import hashlib

from analytics.validation import plain, safe

PROC = 'https://old.goszakup.gov.kz/ru/registry/supplierreg'
ENBEK = 'https://enbek.kz/ru/search/vacancy'
EGOV = 'https://www.gov.kz/services/3006?lang=ru'
BNS = 'https://www.gov.kz/org/stat/faq/1?lang=ru'
EVENT = re.compile(r'откры[тц]|запущ|запуск|расшир|создан|рабочих мест|набор|производств', re.I)
BIN = re.compile(r'^\d{12}$')


def download(url):
    parts = urlsplit(url)
    if parts.scheme != 'https' or not parts.hostname or parts.username:
        raise ValueError('Недопустимый адрес')
    req = Request(url, headers={'User-Agent': 'RBI-Public-Research/1.0'})
    with urlopen(req, timeout=15) as response:
        if not safe(response.url, parts.netloc):
            raise ValueError('Неожиданное перенаправление')
        body = response.read(6_000_001)
        if len(body) > 6_000_000:
            raise ValueError('Слишком большой ответ')
        text = body.decode(response.headers.get_content_charset() or 'utf-8-sig')
    if re.search(r'<title>\s*(Request Rejected|Access Denied|Just a moment)', text, re.I):
        raise ValueError('Доступ отклонён')
    return text


class Registry(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = False
        self.row = None
        self.cell = None
        self.rows = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'table' and attrs.get('id') == 'search-result':
            self.active = True
        elif self.active and tag == 'tr':
            self.row = []
        elif self.active and tag == 'td' and self.row is not None:
            self.cell = []
        elif self.active and tag == 'a' and self.cell is not None:
            href = attrs.get('href', '')
            if re.fullmatch(r'https://old\.goszakup\.gov\.kz/ru/registry/show_supplier/\d+', href):
                self.row_url = href

    def handle_data(self, value):
        if self.cell is not None:
            self.cell.append(value)

    def handle_endtag(self, tag):
        if not self.active:
            return
        if tag == 'td' and self.cell is not None:
            self.row.append(' '.join(''.join(self.cell).split()))
            self.cell = None
        elif tag == 'tr' and self.row is not None:
            if len(self.row) >= 3 and getattr(self, 'row_url', ''):
                self.rows.append((self.row, self.row_url))
            self.row = None
            self.row_url = ''
        elif tag == 'table':
            self.active = False


def procurement(page, url, day):
    parser = Registry()
    parser.feed(page)
    result = []
    for row, link in parser.rows:
        # Only legal entities with BIN. Never publish IIN or contact-person fields.
        if not BIN.fullmatch(row[2]) or not re.search(r'\b(?:ТОО|АО|ГКП|РГП|КГП|ГУ|НАО)\b|товариществ|предприяти|учреждени|акционерн', row[1], re.I):
            continue
        result.append(dict(bin=row[2], name=row[1], source='Госзакупки', url=link, checked=day))
    if not parser.rows:
        raise ValueError('Реестр участников не распознан')
    return result


def registry_details(page, expected_bin, url, day):
    """Read only explicit public organisation fields, never IIN/RNN or employee tables."""
    page = re.sub(r'<!--.*?-->', '', page, flags=re.S)
    fields = {}
    for row in re.findall(r'<tr\b[^>]*>(.*?)</tr>', page, re.I | re.S):
        match = re.search(r'<th\b[^>]*>(.*?)</th>\s*<td\b[^>]*>(.*?)</td>', row, re.I | re.S)
        if match:
            fields.setdefault(plain(match[1]).rstrip(':').casefold(), plain(match[2]))
    if fields.get('бин участника') != expected_bin or not BIN.fullmatch(expected_bin):
        raise ValueError('БИН карточки не совпадает')
    result = dict(registry_checked=day, registry_url=url)
    email = fields.get('e-mail', '')
    if re.fullmatch(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', email):
        result['registry_email'] = email
    phone = fields.get('контактный телефон', '')
    if re.fullmatch(r'[+\d()\s-]{7,25}', phone) and 7 <= len(re.sub(r'\D', '', phone)) <= 15:
        result['registry_phone'] = phone
    head = fields.get('фио', '')
    if re.fullmatch(r'[A-ZА-ЯЁӘҒҚҢӨҰҮІҺ][A-ZА-ЯЁӘҒҚҢӨҰҮІҺа-яёәғқңөұүіһ\-]+(?:\s+[A-ZА-ЯЁӘҒҚҢӨҰҮІҺ][A-ZА-ЯЁӘҒҚҢӨҰҮІҺа-яёәғқңөұүіһ\-]+){1,2}', head):
        result['registry_head'] = head
    for label in ('юридический адрес', 'адрес местонахождения налогоплательщика'):
        if fields.get(label):
            result['registry_address'] = fields[label][:250]
            break
    return result


def vacancies(page, day):
    # A vacancy is a signal, never a headcount or evidence of intent to buy.
    links = list(re.finditer(r'<a\b[^>]*href="(/ru/vacancy/[^"]+)"[^>]*>', page, re.I))
    result = []
    for i, m in enumerate(links):
        chunk = page[m.end():links[i+1].start() if i+1 < len(links) else len(page)]
        name = re.search(r'<span class="company-name">(.*?)</span>', chunk, re.S)
        location = re.search(r'<li class="location[^"]*">(.*?)</li>', chunk, re.S)
        if not name:
            continue
        company = plain(name[1])
        if re.search(r'\b(?:ТОО|АО|ГКП|КГП|ГУ|НАО)\b|товариществ|предприяти|учреждени|акционерн', company, re.I):
            result.append(dict(name=company, territory=plain(location[1]) if location else '',
                               source='Enbek', url=urljoin(ENBEK, m[1]), checked=day,
                               signal='Опубликована вакансия'))
    if not links:
        raise ValueError('Список вакансий не распознан')
    return result


def government(page, region, day):
    root = ET.fromstring(page)
    items = root.findall('./channel/item')
    if not items:
        raise ValueError('Лента акимата пуста')
    rows = []
    for item in items:
        title = plain(item.findtext('title', ''))
        body = plain(item.findtext('description', ''))
        url = item.findtext('link', '')
        if not safe(url, 'www.gov.kz') or not EVENT.search(title):
            continue
        # Names are candidates until identity is verified against the registry.
        try:
            published = parsedate_to_datetime(item.findtext('pubDate', '')).date().isoformat()
        except (TypeError, ValueError, OverflowError):
            published = ''
        for name in re.findall(r'(?:ТОО|АО)\s*[«"]([^»"]{3,100})[»"]', title + ' ' + body, re.I):
            rows.append(dict(name=name.strip(), territory=region, source='Акимат', url=url,
                             checked=day, signal=title[:220], published=published))
    return rows


def company_site(page, config, day):
    content = plain(page).casefold()
    phone = config.get('corporate_phone', '')
    email = config.get('corporate_email', '')
    # Only the explicitly curated corporate contacts are extracted, never arbitrary numbers.
    digits = re.sub(r'\D', '', phone)
    page_digits = re.sub(r'\D', '', content)
    phone_ok = phone if digits and digits in page_digits else ''
    email_ok = email if email and email.casefold() in content else ''
    if not phone_ok and not email_ok:
        raise ValueError('Корпоративные контакты на странице не подтверждены')
    return dict(bin=config['bin'], name=config['name'], territory=config.get('territory', ''),
                source='Корпоративный канал', url=config['url'], checked=day,
                identity_source=config['identity_source'], phone=phone_ok, email=email_ok)


def normalized(name):
    return re.sub(r'[^a-zа-яёәғқңөұүі0-9]', '', name.casefold())


def identity_name(name):
    name = re.sub(r'^(?:ТОО|АО)\s+', '', name.strip(), flags=re.I)
    name = re.sub(r'^(?:Товарищество с ограниченной ответственностью|Акционерное общество)\s+', '', name, flags=re.I)
    return normalized(name)


def merge(previous, observations, sites):
    companies = {r['bin']: dict(r) for r in previous if BIN.fullmatch(r.get('bin', ''))}
    aliases = {}
    for site in sites:
        for name in [site['name'], *site.get('aliases', [])]:
            aliases.setdefault(normalized(name), set()).add(site['bin'])
    for row in [*previous, *observations]:
        if BIN.fullmatch(row.get('bin', '')) and row.get('name'):
            aliases.setdefault(normalized(row['name']), set()).add(row['bin'])
    for row in observations:
        bin_value = row.get('bin', '')
        if not BIN.fullmatch(bin_value):
            matches = aliases.get(normalized(row['name']), set())
            if len(matches) != 1:
                continue
            bin_value = next(iter(matches))
        entry = companies.setdefault(bin_value, dict(bin=bin_value, name=row['name'], evidence=[], signals=[]))
        if row.get('territory'):
            entry['territory'] = row['territory']
        evidence = entry.setdefault('evidence', [])
        if not any(e['url'] == row['url'] for e in evidence):
            evidence.append({k: row[k] for k in ('source', 'url', 'checked')})
        else:
            next(e for e in evidence if e['url'] == row['url'])['checked'] = row['checked']
        if row.get('signal'):
            signals = entry.setdefault('signals', [])
            signal = dict(text=row['signal'], url=row['url'], checked=row['checked'], source=row['source'],
                          published=row.get('published', row['checked'] if row['source']=='Enbek' else ''))
            if not any(s['url'] == row['url'] for s in signals):
                signals.append(signal)
            else:
                next(s for s in signals if s['url'] == row['url']).update(signal)
        if row.get('phone') or row.get('email'):
            entry.update(phone=row.get('phone', ''), email=row.get('email', ''), contact_url=row['url'],
                         contact_checked=row['checked'], identity_source=row['identity_source'])
    return list(companies.values())


def score(company, day):
    today = date.fromisoformat(day)
    def fresh(stamp, days):
        try:
            return 0 <= (today - date.fromisoformat(stamp)).days <= days
        except (TypeError, ValueError):
            return False
    contact = (bool(company.get('phone') or company.get('email')) and fresh(company.get('contact_checked'), 7)) or (
        bool(company.get('registry_phone') or company.get('registry_email')) and fresh(company.get('registry_checked'), 7))
    signals = [s for s in company.get('signals', []) if fresh(s.get('published'), 30)]
    # Observation date is not a publication date; no recency score without a dated event.
    points = dict(signal=30 if signals else 0, contact=20 if contact else 0,
                  freshness=25 if any(fresh(s.get('published'), 7) for s in signals) else 18 if signals else 0,
                  territory=15 if company.get('territory') else 0,
                  evidence=min(10, len(company.get('evidence', []))*3))
    ready = bool(contact and signals)
    return dict(points=points, total=sum(points.values()), ready=ready,
                recommendation='Обсудить зарплатный проект' if signals else 'Наблюдать за новыми событиями',
                reason='Есть сигнал активности работодателя; потребность и интерес нужно уточнить.' if signals
                else 'Подтверждённого свежего сигнала недостаточно.',
                next_step='Уточнить численность, способ выплаты зарплаты и ответственного за расчёты.' if ready
                else 'Проверить актуальный корпоративный канал и потребность.',
                opening='Здравствуйте. Хотели бы уточнить, кто отвечает за организацию зарплатных выплат. Можно обсудить удобный способ подключения зарплатного проекта?',
                questions=['Как сейчас организованы выплаты сотрудникам?',
                           'Какая бухгалтерская система используется?',
                           'Кто принимает решение о подключении?'])


def employer_fingerprint(company):
    """Identify material changes without treating each recheck as a new fact."""
    material = {k: company.get(k, '') for k in ('bin', 'name', 'territory', 'registry_head', 'registry_phone',
                'registry_email', 'registry_address', 'phone', 'email', 'contact_url')}
    material['evidence'] = sorted({e['url'] for e in company.get('evidence', []) if e.get('url')})
    material['signals'] = sorted((s.get('url', ''), s.get('text', '')) for s in company.get('signals', []))
    return hashlib.sha256(json.dumps(material, ensure_ascii=False, sort_keys=True).encode('utf8')).hexdigest()


def public_research_url(url):
    if not isinstance(url, str) or len(url) > 1500:
        return False
    try:
        parts = urlsplit(url)
        host = (parts.hostname or '').lower()
        return (parts.scheme == 'https' and not parts.username and not parts.password
                and '.' in host and not host.replace('.', '').isdigit()
                and not host.endswith(('.local', '.localhost', '.internal')))
    except ValueError:
        return False


def analysis_queue(state, document, limit=None):
    """Return all pending employers, with known larger employers first."""
    saved = {i.get('bin'): i for i in document.get('items', []) if isinstance(i, dict)}
    valid = reviewed_analysis(state, document)
    pending = []
    for company in state.get('companies', []):
        if not company.get('evidence'):
            continue
        fingerprint = employer_fingerprint(company)
        item = saved.get(company['bin'], {})
        try:
            age = (date.fromisoformat(state['day']) - date.fromisoformat(item['analyzed_at'])).days
        except (KeyError, ValueError, TypeError):
            age = 999
        if item.get('fingerprint') == fingerprint and 0 <= age <= 30 and valid.get(company['bin'], {}).get('complete'):
            continue
        count = item.get('employee_count')
        size_url = item.get('size_source_url')
        size_refs = {e.get('url') for e in company.get('evidence', [])}
        research = item.get('research_sources')
        if isinstance(research, list):
            size_refs.update(v['url'] for v in research if isinstance(v, dict) and public_research_url(v.get('url')))
        count = count if type(count) is int and count > 0 and public_research_url(size_url) and size_url in size_refs else None
        reason = 'нет анализа' if not item else 'обновить анализ'
        ready = score(company, state['day'])['ready']
        # Unknown size remains eligible for research. No inferred headcount from a company name.
        priority = 0 if count is not None and count >= 250 else 1 if count is None else 2
        pending.append((priority, -(count or 0), bool(item), not ready, company['bin'],
                        dict(bin=company['bin'], fingerprint=fingerprint, reason=reason, employee_count=count)))
    pending.sort(key=lambda p: p[:5])
    return dict(day=state.get('day'), pending=len(pending), total=len(state.get('companies', [])),
                items=[p[5] for p in (pending if limit is None else pending[:limit])])


def reviewed_analysis(state, document):
    """Publish only structured AI suggestions grounded in stored public evidence."""
    companies = {c['bin']: c for c in state.get('companies', [])}
    result = {}
    for item in document.get('items', []):
        if not isinstance(item, dict) or item.get('bin') not in companies:
            continue
        company = companies[item['bin']]
        urls = {e['url'] for e in company.get('evidence', [])}
        refs = item.get('evidence_urls', [])
        if not isinstance(refs, list) or not refs or not all(isinstance(u, str) and u in urls for u in refs):
            continue
        try:
            age = (date.fromisoformat(state['day']) - date.fromisoformat(item['analyzed_at'])).days
            if not 0 <= age <= (30 if item.get('fingerprint') == employer_fingerprint(company) else 7):
                continue
            if item.get('fingerprint') and item['fingerprint'] != employer_fingerprint(company):
                continue
        except (ValueError, TypeError, KeyError):
            continue
        fields = ('hypothesis', 'proposal', 'reason', 'opening', 'next_step')
        if not all(isinstance(item.get(k), str) and 0 < len(item[k].strip()) <= 1200 for k in fields):
            continue
        questions = item.get('questions', [])
        if not isinstance(questions, list) or len(questions) > 5 or not all(isinstance(q, str) and 0 < len(q.strip()) <= 300 for q in questions):
            continue
        result[item['bin']] = {k: item[k] for k in (*fields, 'analyzed_at', 'evidence_urls')}
        result[item['bin']]['questions'] = questions
        points = item.get('talking_points', [])
        if isinstance(points, list) and len(points) <= 5 and all(isinstance(v, str) and 0 < len(v.strip()) <= 500 for v in points):
            result[item['bin']]['talking_points'] = points
        objections = item.get('objections', [])
        if isinstance(objections, list) and len(objections) <= 5 and all(
            isinstance(v, dict) and all(isinstance(v.get(k), str) and 0 < len(v[k].strip()) <= 500 for k in ('objection', 'response'))
            for v in objections
        ):
            result[item['bin']]['objections'] = [{k: v[k] for k in ('objection', 'response')} for v in objections]
        sources = item.get('research_sources', [])
        if isinstance(sources, list):
            result[item['bin']]['research_sources'] = [
                {k: v[k] for k in ('url', 'title', 'checked', 'claim')}
                for v in sources[:10] if isinstance(v, dict) and public_research_url(v.get('url'))
                and all(isinstance(v.get(k), str) and 0 < len(v[k].strip()) <= 500 for k in ('title', 'checked', 'claim'))
            ]
        count = item.get('employee_count')
        size_url = item.get('size_source_url')
        refs = urls | {v['url'] for v in result[item['bin']].get('research_sources', [])}
        if type(count) is int and count > 0 and public_research_url(size_url) and size_url in refs:
            result[item['bin']].update(employee_count=count, size_source_url=size_url)
        plan = result[item['bin']]
        for key in ('focus', 'director_script', 'accountant_script', 'benefit', 'closing'):
            value = item.get(key)
            if isinstance(value, str) and 0 < len(value.strip()) <= 1200:
                plan[key] = value.strip()
        facts = item.get('facts')
        allowed = set(item['evidence_urls']) | {v['url'] for v in plan.get('research_sources', [])}
        if isinstance(facts, list) and 1 <= len(facts) <= 6 and all(
                isinstance(f, dict) and public_research_url(f.get('url')) and f['url'] in allowed
                and all(isinstance(f.get(k), str) and 0 < len(f[k].strip()) <= 600 for k in ('fact', 'use'))
                for f in facts):
            plan['facts'] = [{k: f[k] for k in ('fact', 'use', 'url')} for f in facts]
        plan['complete'] = bool(item.get('fingerprint') and all(plan.get(k) for k in (
            'focus', 'director_script', 'accountant_script', 'benefit', 'closing', 'questions',
            'talking_points', 'objections', 'facts')))
        if item.get('fingerprint'):
            result[item['bin']]['fingerprint'] = item['fingerprint']
    return result


def run(root, day, get=download):
    root = Path(root)
    cfg = json.loads((root/'config/employer-sources.json').read_text(encoding='utf8'))
    target = root/'data/employers/latest.json'
    old = json.loads(target.read_text(encoding='utf8')) if target.exists() else {}
    cursor = old.get('procurement_cursor', 1)
    jobs = []
    for _ in range(cfg['procurement_pages_per_run']):
        url = PROC + f'?count_record=50&page={cursor}'
        jobs.append(('Госзакупки · ' + str(cursor), url, 'proc', ''))
        cursor = cursor % cfg['procurement_page_limit'] + 1
    jobs.append(('Enbek', ENBEK, 'enbek', ''))
    for region, slug in cfg['regions'].items():
        jobs.append(('Акимат · ' + region, f'https://www.gov.kz/api/v1/public/rss/{slug}/news/ru', 'gov', region))
    for i, site in enumerate(cfg['company_sites']):
        jobs.append(('Сайт · ' + site['name'], site['url'], 'site', i))
    jobs.extend([('eGov · справочная услуга', EGOV, 'reference', ''),
                 ('БНС · справка о регистре', BNS, 'reference', '')])
    def execute(job):
        name, url, kind, arg = job
        try:
            page = get(url)
            if kind == 'proc':
                rows = procurement(page, url, day)
            elif kind == 'enbek':
                rows = vacancies(page, day)
            elif kind == 'gov':
                rows = government(page, arg, day)
            elif kind == 'site':
                rows = [company_site(page, cfg['company_sites'][arg], day)]
            else:
                rows = []
            return rows, dict(name=name, url=url, checked=day, status='справочная проверка' if kind == 'reference' else 'собрано', count=len(rows))
        except (OSError, ValueError, ET.ParseError, ArithmeticError) as exc:
            return [], dict(name=name, url=url, checked=day, status='ошибка', error=str(exc)[:120], count=0)
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(execute, jobs))
    rows = [r for records, _ in results for r in records]
    # Resolve public vacancy/news names against the public supplier registry.
    # Exact normalized name matching avoids merging similarly named businesses.
    unresolved = list(dict.fromkeys(r['name'] for r in rows if r.get('signal') and not r.get('bin')))
    unresolved.sort(key=lambda n: not any(r['name']==n and r['source']=='Акимат' for r in rows))
    offset = old.get('lookup_cursor', 0) % max(1, len(unresolved))
    ordered = unresolved[offset:] + unresolved[:offset]
    def lookup(name):
        url = PROC + '?' + urlencode({'filter[name]': name, 'count_record': 50})
        try:
            matches = procurement(get(url), url, day)
            exact = [m for m in matches if identity_name(m['name']) == identity_name(name)]
            return name, exact if len({m['bin'] for m in exact}) == 1 else []
        except (OSError, ValueError):
            return name, []
    with ThreadPoolExecutor(max_workers=6) as pool:
        resolved = dict(pool.map(lookup, ordered[:20]))
    for name, matches in resolved.items():
        if not matches:
            continue
        rows.extend(matches)
        for row in list(rows):
            if row.get('name') == name and row.get('signal') and not row.get('bin'):
                rows.append(dict(row, bin=matches[0]['bin']))
    companies = merge(old.get('companies', []), rows, cfg['company_sites'])
    # Refresh detail pages gradually, prioritising unchecked records and recent signals.
    candidates = []
    for company in companies:
        links = [e['url'] for e in company.get('evidence', []) if re.fullmatch(
            r'https://old\.goszakup\.gov\.kz/ru/registry/show_supplier/\d+', e.get('url', ''))]
        if links:
            candidates.append((company, links[0]))
    candidates.sort(key=lambda pair: (pair[0].get('registry_checked', ''), not bool(pair[0].get('signals')), pair[0]['bin']))
    def detail(pair):
        company, url = pair
        try:
            return company, registry_details(get(url), company['bin'], url, day), ''
        except (OSError, ValueError) as exc:
            return company, {}, str(exc)[:120]
    with ThreadPoolExecutor(max_workers=6) as pool:
        details = list(pool.map(detail, candidates[:cfg.get('registry_details_per_run', 40)]))
    for company, values, error in details:
        if values:
            for key in ('registry_phone', 'registry_email', 'registry_head', 'registry_address'):
                company.pop(key, None)
            company.update(values)
    results.append(([], dict(name='Карточки Госзакупок', url=PROC, checked=day,
                            status='частично' if any(err for _, _, err in details) else 'собрано',
                            count=sum(bool(values) for _, values, _ in details),
                            error=next((err for _, _, err in details if err), ''))))
    state = dict(day=day, companies=companies, sources=[s for _, s in results],
                 procurement_cursor=cursor, lookup_cursor=offset+min(20, len(unresolved)),
                 scope='Частичный охват открытых источников')
    known = {normalized(r['name']) for r in companies}
    for site in cfg['company_sites']:
        known.update(normalized(n) for n in site.get('aliases', []))
    state['unmatched'] = [r for r in rows if not r.get('bin') and normalized(r['name']) not in known][:200]
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix('.tmp')
    tmp.write_text(json.dumps(state, ensure_ascii=False, separators=(',', ':'))+'\n', encoding='utf8')
    tmp.replace(target)
    print('Работодатели:', len(companies), 'Источников:', len(jobs), 'Ошибок:', sum(s['status']=='ошибка' for _, s in results))
    return 0 if any(s['status']=='собрано' for _, s in results) else 1
