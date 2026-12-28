"""Generate dated Office reports from the same snapshot as Pages."""
from pathlib import Path
import re
from urllib.parse import urlsplit


def export_portal(data, directory):
    try:
        import docx
        import xlsxwriter
    except ImportError:
        import os
        if os.getenv('GITHUB_ACTIONS'):
            raise
        print('Для локального экспорта установите зависимости из requirements-office.txt')
        return
    directory = Path(directory)
    directory.mkdir(exist_ok=True, parents=True)
    emp = data.get('employers') or {}
    companies = sorted(emp.get('companies', []), key=lambda c: (
        not c['assessment']['ready'], -c['assessment']['total'], c['name'].casefold()))
    excel(directory/'employers.xlsx', emp, companies)
    for n, report in enumerate(data.get('reports', [])):
        if not re.fullmatch(r'\d{8}-\d{6}-weekly', report['id']):
            raise ValueError(report['id'])
        path = directory/(report['id']+'.docx')
        word(path, report, data['region'], emp, companies if not n else [])
        if not n:
            (directory/'rbi-summary.docx').write_bytes(path.read_bytes())


def word(path, report, region, emp, companies):
    from docx import Document
    from docx.shared import Pt, Mm, RGBColor
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Mm(210), Mm(297)
    sec.left_margin = sec.right_margin = Mm(17)
    sec.top_margin = sec.bottom_margin = Mm(19)
    style = doc.styles['Normal']
    style.font.name = 'Calibri'
    style.font.size = Pt(10.5)
    style.paragraph_format.space_after = Pt(5)
    style.paragraph_format.line_spacing = 1.12

    def tag(parent, name, **attrs):
        node = OxmlElement('w:'+name)
        for k, v in attrs.items():
            node.set(qn('w:'+k), str(v))
        parent.append(node)
        return node

    def run(p, value, size=10.5, bold=False, color='173348'):
        r = p.add_run(value)
        r.bold = bold
        r.font.size = Pt(size)
        r.font.color.rgb = RGBColor.from_string(color)
        return r

    def rich(p, text, size=10.5, bold=False):
        pos = 0
        text = text.replace('**','').replace(chr(96),'')
        for m in re.finditer(r'\[([^\]]+)\]\((https://[^\s]+?)\)(?=[.,;)\s]|$)|https://[^\s\]]+|\[(ФАКТ|ВЫВОД|ГИПОТЕЗА|РЕКОМЕНДАЦИЯ)\]', text):
            run(p,text[pos:m.start()],size,bold)
            if m[3]:
                run(p,m[3]+' ',size-1,True,'00734D')
            else:
                url = m[2] or m[0].rstrip('.,;)')
                h = OxmlElement('w:hyperlink')
                h.set(qn('r:id'),p.part.relate_to(url,RT.HYPERLINK,is_external=True))
                r = run(p,m[1] or urlsplit(url).netloc,size,False,'00734D')
                r.underline = True
                h.append(r._r)
                p._p.append(h)
            pos = m.end()
        run(p,text[pos:],size,bold)

    def box(text):
        p = doc.add_paragraph()
        props = p._p.get_or_add_pPr()
        tag(tag(props,'pBdr'),'left',val='single',sz=18,space=6,color='008352')
        tag(props,'shd',fill='EAF5EF')
        p.paragraph_format.left_indent = Mm(4)
        rich(p,text)

    def title(text):
        p = doc.add_paragraph()
        p.paragraph_format.keep_with_next = True
        p.paragraph_format.space_before = Pt(10)
        rich(p,text,14,True)

    stamp = report['id']
    date = stamp[6:8]+'.'+stamp[4:6]+'.'+stamp[:4]
    run(sec.header.paragraphs[0],'RBI KZ     /     РЕГИОНАЛЬНЫЙ ОБЗОР                                      '+date,9,True,'00734D')
    footer = sec.footer.paragraphs[0]
    run(footer,'Открытые источники     /     '+region+'                                      ',9)
    tag(footer._p,'fldSimple',instr='PAGE')
    title('Банковский рынок и экономика')
    box(region+'   /   '+date)
    lines = [v.strip() for v in report['body'].splitlines()]
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if not line or line.startswith(('# ','Регион:', 'Дата подготовки:', 'Подготовлено:')) or line == '---':
            continue
        if line.startswith('##'):
            title(line.lstrip('# '))
        elif line.startswith('|'):
            rows = [line]
            while i<len(lines) and lines[i].startswith('|'):
                rows.append(lines[i])
                i += 1
            rows = [[v.strip() for v in row.strip('|').split('|')] for row in rows if not re.fullmatch(r'[| :\-]+',row)]
            if not rows:
                continue
            width = max(map(len,rows))
            if width > 7:
                for values in rows[1:]:
                    box(values[0])
                    for label,value in zip(rows[0][1:],values[1:]):
                        rich(doc.add_paragraph(),label+' — '+value,9)
                continue
            t = doc.add_table(rows=0,cols=width)
            t.autofit = False
            for j,values in enumerate(rows):
                row = t.add_row()
                props = row._tr.get_or_add_trPr()
                tag(props,'cantSplit')
                if not j:
                    tag(props,'tblHeader')
                for cell,v in zip(row.cells,values):
                    tag(cell._tc.get_or_add_tcPr(),'shd',fill='D6EBE0' if not j else ('F1F7F4' if j%2 else 'FFFFFF'))
                    p = cell.paragraphs[0]
                    p.paragraph_format.space_before = Pt(3)
                    rich(p,v,8.5,j==0)
        elif '[РЕКОМЕНДАЦИЯ]' in line:
            box(line)
        else:
            rich(doc.add_paragraph(),re.sub(r'^[-*] ','•  ',line))
    if companies:
        title('Работодатели на '+emp['day'])
        box('Текущий срез. По приоритету показаны компании с сигналом и контактом. Интерес требует проверки.')
        ready = [c for c in companies if c['assessment']['ready']]
        if not ready:
            doc.add_paragraph('Подходящих компаний пока нет.')
        for c in ready[:4]:
            title(c['name'])
            doc.add_paragraph('БИН '+c['bin']+'   /   '+str(c['assessment']['total'])+' баллов')
            ai = emp.get('analysis',{}).get(c['bin'],{})
            box(ai.get('next_step') or c['assessment']['next_step'])
            for e in c['evidence']:
                rich(doc.add_paragraph(),e['source']+'  '+e['url'],9)
    doc.save(path)


def excel(path, emp, companies):
    import xlsxwriter
    with xlsxwriter.Workbook(path,{'strings_to_formulas':False,'strings_to_urls':False}) as book:
        def fmt(bg,fg='#153846',bold=False):
            return book.add_format(dict(bg_color=bg,font_color=fg,bold=bold,text_wrap=True,valign='vcenter',font_size=10))
        head = fmt('#006C49','#FFFFFF',True)
        body = [fmt('#FFFFFF'),fmt('#EDF6F1')]
        for name,subset in [('Организации',companies),('Приоритет недели',[c for c in companies if c['assessment']['ready']][:20])]:
            sh = book.add_worksheet(name)
            sh.hide_gridlines(2)
            sh.freeze_panes(3,2)
            sh.set_landscape()
            sh.fit_to_pages(1,0)
            sh.repeat_rows(0,2)
            labels = ['БИН','Организация','Баллы','Статус','Территория','Руководитель в реестре','Телефон','Почта','Источник','Проверено','Следующий шаг']
            for j,w in enumerate([18,46,11,24,28,37,26,36,18,17,65]):
                sh.set_column(j,j,w)
            sh.merge_range('A1:K1',f"RBI KZ    /    {name}     •     {emp.get('day','')}     /     {len(subset)} организаций",head)
            sh.merge_range('A2:K2','Баллы отражают приоритет проверки. Перед звонком сверьте контакт с официальным сайтом компании.',body[1])
            sh.write_row(2,0,labels,head)
            for i in range(3):
                sh.set_row(i,29)
            for i,c in enumerate(subset,3):
                a = c['assessment']
                ai = emp.get('analysis',{}).get(c['bin'],{})
                row = [c['bin'],c['name'],a['total'],'Сигнал и контакт' if a['ready'] else 'Нужна проверка',c.get('territory'),c.get('registry_head'),c.get('phone') or c.get('registry_phone'),c.get('email') or c.get('registry_email'), '—',c.get('registry_checked') or c.get('contact_checked'),ai.get('next_step') or a['next_step']]
                sh.write_row(i,0,[v if v is not None else '—' for v in row],body[i%2])
                sh.set_row(i,min(405,max(51,17*(1+max(len(str(v))//w for v,w in zip(row,[16,36,9,18,21,29,20,26,15,13,49]))))))
                url = c.get('registry_url') or c.get('contact_url') or c['evidence'][0]['url']
                if url.startswith('https://'):
                    sh.write_url(i,8,url,string='Открыть')
            if subset:
                sh.autofilter(2,0,2+len(subset),10)
