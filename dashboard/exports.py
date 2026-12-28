"""Small, dependency-free Office exports of the published dashboard data."""
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZipFile, ZIP_DEFLATED
import re

REL = 'http://schemas.openxmlformats.org/package/2006/relationships'
OFF = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
CT = 'http://schemas.openxmlformats.org/package/2006/content-types'
XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'


def xml_text(value):
    return escape(re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', str('' if value is None else value)))


def package(path, files):
    with ZipFile(path, 'w', ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, XML + content)


def export_portal(data, directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    report = (data.get('reports') or [{}])[0]
    paragraphs = ['RBI KZ · ' + data.get('region', ''), 'Исследование ' + report.get('id', '')]
    paragraphs += report.get('body', '').splitlines()
    paragraphs += ['Работодатели · открытые сведения']
    for c in sorted(data.get('employers', {}).get('companies', []),
                    key=lambda x: (-x.get('assessment', {}).get('total', 0), x.get('name', '')))[:4]:
        paragraphs += [f"{c.get('name', '')} · БИН {c.get('bin', '')} · {c.get('territory', '')}",
                       c.get('registry_url', '')]
    body = ''.join('<w:p><w:r><w:t xml:space="preserve">' + xml_text(p) + '</w:t></w:r></w:p>'
                   for p in paragraphs)
    package(directory / 'rbi-summary.docx', {
        '[Content_Types].xml': f'<Types xmlns="{CT}"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        '_rels/.rels': f'<Relationships xmlns="{REL}"><Relationship Id="rId1" Type="{OFF}/officeDocument" Target="word/document.xml"/></Relationships>',
        'word/document.xml': f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{body}<w:sectPr/></w:body></w:document>'
    })
    rows = [['БИН', 'Компания', 'Территория', 'Руководитель в реестре', 'Телефон', 'Email', 'Источник', 'Проверено', 'Баллы']]
    for c in data.get('employers', {}).get('companies', []):
        rows.append([c.get('bin'), c.get('name'), c.get('territory'), c.get('registry_head'),
                     c.get('phone') or c.get('registry_phone'), c.get('email') or c.get('registry_email'),
                     c.get('registry_url') or c.get('contact_url'), c.get('registry_checked') or c.get('contact_checked'),
                     c.get('assessment', {}).get('total')])
    sheet = ''.join('<row r="%d">%s</row>' % (i, ''.join(
        f'<c r="{chr(65+j)}{i}" t="inlineStr"><is><t xml:space="preserve">{xml_text(v)}</t></is></c>'
        for j, v in enumerate(row))) for i, row in enumerate(rows, 1))
    package(directory / 'employers.xlsx', {
        '[Content_Types].xml': f'<Types xmlns="{CT}"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>',
        '_rels/.rels': f'<Relationships xmlns="{REL}"><Relationship Id="rId1" Type="{OFF}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        'xl/workbook.xml': f'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="{OFF}"><sheets><sheet name="Работодатели" sheetId="1" r:id="rId1"/></sheets></workbook>',
        'xl/_rels/workbook.xml.rels': f'<Relationships xmlns="{REL}"><Relationship Id="rId1" Type="{OFF}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        'xl/worksheets/sheet1.xml': f'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>{sheet}</sheetData></worksheet>'
    })
