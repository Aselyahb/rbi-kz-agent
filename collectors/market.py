"""Official directory, product discovery and changes. Observations require review."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from http.client import HTTPException

from analytics.validation import fetch, plain, safe
from collectors.news import parse as headlines

REGISTER = 'https://www.gov.kz/org/ardfm/financial-organizations/24?lang=ru'
FIELDS = {
    'Премиальное обслуживание': r'premium|private.bank|премиальн|привилегии',
    'Аванс до зарплаты': r'аванс онлайн|аванс до зарплат|salary.advance',
    'Расчётный лист': r'расч[её]тн.*лист|payslip',
    'Ипотека': r'ипотек|жилищн.*за[её]м|mortgage',
    'Автокредиты': r'авто.?кредит|автонеси|car.loan|autocredit',
    'Лизинг': r'лизинг|leasing',
    'Эквайринг': r'эквайринг|acquiring|pos.терминал|qr.?оплат',
    'Гарантии': r'гаранти[ияйю]|guarantee|кепілдік',
    'Зарплатные проекты': r'зарплат|жалақы|payroll',
    'РКО': r'рко\b|открытие сч[её]та|расч[её]тно.кассов|account.opening|тарифные пакеты',
    'Депозиты': r'депозит|вклад|deposit|салым',
    'Карты': r'карт[аыуео]|карточ|cards?\b',
    'Цифровые сервисы': r'мобильн.*прилож|интернет.банк|онлайн.банк|mobile.bank|digital.bank',
    'Кредиты МСБ': r'кредит.*(?:бизнес|мсб|ип\b)|бизнес.*кредит|business.*(?:loan|credit)|(?:loan|credit).*sme|микрокредит',
    'Потребкредиты': r'потребительск.*(?:кредит|за[её]м)|кредит наличными|consumer.loan|cash.loan|кредит без залога',
}
EXTRA = {'Отделения': r'отделени|филиал|банкомат|branches|бөлімше|/map/atm|банк на карте',
         'Новости': r'новост|пресс.центр|news|жаңалық',
         'Тарифы': r'тариф|tariff|тарифы|\.pdf\b'}
ERRORS = (OSError, HTTPException, ValueError, ArithmeticError, LookupError)


def directory(page):
    titles = re.findall(r'<span[^>]*collapse__header__title[^>]*>(.*?)</span>', page, re.S)
    names = [re.sub(r'^\d+\.\s*', '', plain(t)) for t in titles]
    total = re.search(r'Всего:\s*(\d+)', plain(page))
    if not total or int(total[1]) != len(set(names)) or len(names) < 15 or len(names) > 80:
        raise ValueError('Неполная выгрузка АРРФР')
    return list(dict.fromkeys(names))


class Catalog(HTMLParser):
    def __init__(self, base):
        super().__init__()
        self.base = base
        self.items = {}
        self.href = None

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            attr = dict(attrs)
            self.href = attr.get('href')
            self.label = [attr.get('aria-label') or '']

    def handle_data(self, text):
        if self.href:
            self.label.append(text)

    def handle_endtag(self, tag):
        if tag != 'a' or not self.href:
            return
        href, self.href = self.href, None
        if href.startswith(('#', '?')):
            return
        url = urljoin(self.base, href).split('#')[0]
        if not safe(url, urlsplit(self.base).netloc) or url == self.base or len(url) > 400:
            return
        label = ' '.join(' '.join(self.label).split())[:110]
        if not label:
            return
        path = urlsplit(url).path
        if re.search(r'/news/[^/]|/exchange|zayavka|application|informatsionnye-soobshcheniya|/login|/auth/', path, re.I):
            return
        if re.search('заявк|корпоратив|кешбэк|реструктуризац',label,re.I):
            return
        key = label + ' ' + path
        for field, regex in {**EXTRA, **FIELDS}.items():
            if field == 'Кредиты МСБ' and re.search('аккредитив|garantii|юридическим лицам',key,re.I):
                continue
            if field == 'Гарантии' and re.search('deposit|вклад|салым|гаранти[яр].*депозит', key, re.I):
                continue
            if field not in self.items and re.search(regex, key, re.I):
                self.items[field] = {'title': label, 'url': url}
                break


def extract(page, base):
    parser = Catalog(base)
    parser.feed(page)
    parser.close()
    if len(plain(page)) < 100:
        raise ValueError('нет содержимого')
    return parser.items


def terms(page, field):
    """Extract explicit local rate excerpts only, never infer a product or rate."""
    text = plain(page)
    number = r'\d{1,3}(?:[.,]\d{1,4})?'
    prefix = r'(?:ГЭСВ|ЖТСМ)\s*(?:\)\s*по Бизнес Кредиту от Kaspi Pay\s*)?[:(–—-]*\s*\(?\s*(?:от |жылдығы )?'
    matches = re.finditer(prefix + number + r'\s*(?:%?\s*(?:до|-дан|-ден|[~—–-])\s*' + number + r'\s*)?%', text, re.I)
    result = []
    for match in matches:
        context = text[max(0, match.start()-45):match.start()]
        if re.search(r'(?<![0-9])0\s*₸|калькулятор', context, re.I):
            continue
        if field != 'Депозиты' and re.search(r'депозит|вклад|салым', context, re.I):
            continue
        if re.search(r'(?<![\d.,])0(?:[,.]0+)?\s*%', match[0]):
            continue
        excerpt = match[0]
        tail = re.match(r'\s*[-–—]\s*(' + number + r')\s*\)', text[match.end():])
        if tail and '(' in excerpt:
            excerpt += ' – ' + tail[1] + '%'
        excerpt = re.sub(r'ГЭСВ\) по Бизнес Кредиту от Kaspi Pay — ', 'ГЭСВ ', excerpt, flags=re.I)
        excerpt = re.sub(r'ГЭСВ:\s*\(', 'ГЭСВ ', excerpt, flags=re.I)
        result.append(excerpt)
    return list(dict.fromkeys(result))[:20]


def inspect_bank(config, previous, day, download):
    row = dict(config)
    events = []
    if not config.get('url'):
        return dict(row, status='Нужна сверка сайта', links={}), events
    old = previous.get('links', {})
    try:
        links = extract(download(row['url']), row['url'])
    except ERRORS as exc:
        return dict(row, detail=failure(exc), status='Нет обновления', checked=previous.get('checked'), links=old), events
    if not links and old:
        return dict(row, status='Нет обновления', checked=previous.get('checked'), links=old), events
    for field, item in links.items():
        prior = old.get(field, {})
        if prior and prior['url'] != item['url']:
            events.append(dict(day=day, bank=row['name'], field=field, kind='Новая ссылка', url=item['url']))
        if field == 'Новости':
            try:
                articles = headlines(download(item['url']), item['url'], r'.*/(?:news(?:-inner)?|articles)/[^/]+/?')
                item['articles'] = [a for a in articles if len(a['name']) >= 30 and a['url'] != item['url']][:3]
            except ERRORS:
                pass
        if field not in FIELDS or '.pdf' in item['url'].lower():
            continue
        if not re.search('кредит|Ипотека|Депозиты|Кредиты',field,re.I):
            continue
        try:
            rates = terms(download(item['url']), field)
        except ERRORS:
            rates = []
        if rates:
            item.update(rates=rates, checked=day)
            if prior.get('rates') and prior['url'] == item['url'] and rates != prior['rates']:
                events.append(dict(day=day, bank=row['name'], field=field, kind='Изменился текст ГЭСВ',
                                   before=prior['rates'], after=rates, url=item['url']))
        elif prior.get('rates') and prior['url'] == item['url']:
            item.update(rates=prior['rates'], checked=prior['checked'], stale=True)
    return dict(row, checked=day, links=links, status='Каталог найден' if links else 'Нет распознанных ссылок'), events


def failure(exc):
    if getattr(exc, 'code', None):
        return {403:'HTTP 403 · сервер отказал в доступе',404:'HTTP 404 · страница не найдена',
                429:'HTTP 429 · лимит запросов'}.get(exc.code, f'Ошибка HTTP {exc.code}')
    if 'CERTIFICATE_VERIFY_FAILED' in str(exc):
        return 'Не удалось проверить сертификат TLS'
    if 'timed out' in str(exc).lower():
        return 'Время ожидания истекло'
    if isinstance(exc, ValueError):
        return str(exc)[:95]
    return 'Нет доступа · ошибка соединения'


def rendered_bnk(url):
    import shutil, subprocess, tempfile
    chrome = shutil.which('google-chrome') or shutil.which('chromium') or r'C:\Program Files\Google\Chrome\Application\chrome.exe'
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        try:
            proc = subprocess.run([chrome,'--headless=new','--user-data-dir='+folder,
                                   '--virtual-time-budget=9000','--dump-dom',url],
                                  capture_output=True,timeout=30,check=True)
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError('Не удалось загрузить динамическую страницу') from exc
        html = proc.stdout.decode('utf8','replace')
        if 'Кредит на инвестиционные цели' not in plain(html):
            raise ValueError('Условия кредита не загрузились')
        return html


def credit_check(bank, pages, day, download):
    direct = pages.get(bank['name']) or bank['links'].get('Кредиты МСБ', {}).get('url')
    url = direct or bank.get('url')
    result = dict(day=day, url=url, status='Нет адреса')
    if not url:
        return result
    try:
        page = download(url)
        if not direct:
            item = extract(page, url).get('Кредиты МСБ')
            if not item:
                return dict(result, status='Страница кредита МСБ не найдена')
            result['url'] = item['url']
            page = download(item['url'])
        if len(plain(page)) < 100 and download is fetch and url == 'https://bnkcommercialbank.kz/product-details/investmentPurposeRealEstateLoan':
            page = rendered_bnk(url)
        if len(plain(page)) < 100:
            raise ValueError('Нет текста условий в HTML')
        if 'bcc.kz/business/loans/ip-online-credit' in result['url']:
            return dict(result, status='Расхождение условий BCC — нужна сверка')
        rates = terms(page, 'Кредиты МСБ')
        if 'индивидуально по каждому проекту' in plain(page):
            return dict(result, status='Индивидуальная ставка')
        status = 'ГЭСВ · сверить условия' if rates else 'ГЭСВ не найдена в тексте продукта'
        if not rates and bank['name'] in ('Заман-Банк','Исламский банк ADCB'):
            status = 'Исламское финансирование · проверить наценку и условия'
        return dict(result, rates=rates, status=status)
    except ERRORS as exc:
        return dict(result, status=failure(exc))


def check_all(banks, root, day, download=fetch):
    path = Path(root)/'config/credit-pages.json'
    pages = json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        checks = pool.map(lambda b: credit_check(b, pages, day, download), banks)
        for bank, check in zip(banks, checks):
            if bank['name']=='Alatau City Bank' and check.get('rates'):
                check['product']='Онлайн-кредит для ИП'
                check['products']=[]
                for slug,title in [('online-too','Онлайн-кредит для ТОО'),('light','Бизнес Лайт'),('standard','Бизнес Стандарт')]:
                    item=credit_check(bank,{bank['name']:check['url'].rsplit('/',1)[0]+'/'+slug},day,download)
                    check['products'].append(dict(item,product=title))
            bank['credit'] = check


def run(root, day, download=fetch):
    root = Path(root)
    config = json.loads((root/'config/banks.json').read_text(encoding='utf8'))
    path = root/'data/daily/market.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    prev = json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
    # The pilot used different link selection rules. Compare only like-for-like scans.
    if prev.get('schema') != 1:
        prev = {}
    prior = {b['legal']: b for b in prev.get('banks', [])}
    try:
        names = directory(download(REGISTER))
        checked = day
    except ERRORS:
        names = list(prior or config)
        checked = prev.get('registry_checked')
    def scan(name):
        entry = dict(config.get(name, {'name': name}), legal=name)
        return inspect_bank(entry, prior.get(name, {}), day, download)
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(scan, names))
    cutoff = str(date.fromisoformat(day)-timedelta(days=29))
    changes = [e for e in prev.get('changes', []) if e['day'] >= cutoff]
    for _, events in results:
        changes.extend(e for e in events if e not in changes)
    for name in (set(names)^set(prior)) if prior else []:
        event = dict(day=day, bank=name, field='Реестр', url=REGISTER,
                     kind='Добавлена запись' if name in names else 'Запись отсутствует')
        if event not in changes:
            changes.append(event)
    data = dict(schema=1, day=day, registry=REGISTER, registry_checked=checked, categories=list(FIELDS),
                banks=[b for b,_ in results], changes=changes)
    check_all(data['banks'], root, day, download)
    for bank in data['banks']:
        old = prior.get(bank['legal'],{}).get('credit',{})
        current = bank['credit']
        if old.get('url') == current.get('url') and not current.get('rates') and 'Расхождение' not in current['status']:
            archive = old if old.get('rates') else old.get('archive')
            if archive and archive.get('url') == current.get('url'):
                current['archive'] = {k:archive[k] for k in ('day','url','rates')}
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=1)+'\n',encoding='utf8')
    tmp.replace(path)
    print('Банки:',len(names),'Каталоги:',sum(bool(b['links']) for b,_ in results))
