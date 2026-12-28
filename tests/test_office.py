import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from dashboard.exports import export_portal
from zipfile import ZipFile
from xml.etree import ElementTree as ET
from importlib.util import find_spec


@unittest.skipUnless(find_spec('docx') and find_spec('xlsxwriter'), 'install requirements-office.txt')
class OfficeTests(unittest.TestCase):
    def test_archive(self):
        with TemporaryDirectory() as folder:
            reports = [dict(id=f'2026120{i}-010101-weekly', body=f'## Раздел {i}\n|А|Б|\n|---|---|\n|1|2|') for i in (2,1)]
            export_portal(dict(region='РК', reports=reports), folder)
            for i in (1,2):
                with ZipFile(Path(folder)/f'2026120{i}-010101-weekly.docx') as z:
                    xml = z.read('word/document.xml').decode()
                    self.assertIn(f'Раздел {i}', xml)
                    self.assertIn('<w:tbl>', xml)
                    self.assertNotIn('|---', xml)
            with ZipFile(Path(folder)/'employers.xlsx') as z:
                for path in z.namelist():
                    if path.endswith('.xml'):
                        ET.fromstring(z.read(path))
