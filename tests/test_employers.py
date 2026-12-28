import unittest
from collectors.employers import procurement, vacancies, merge, score, reviewed_analysis, identity_name


class EmployerTests(unittest.TestCase):
    def test_registry_excludes_personal_identifiers(self):
        html = """<table id="search-result"><tr><td>1</td><td><a href="https://old.goszakup.gov.kz/ru/registry/show_supplier/1">ТОО Альфа</a></td><td>123456789012</td></tr>
        <tr><td>2</td><td><a href="https://old.goszakup.gov.kz/ru/registry/show_supplier/2">ИП Пример</a></td><td>123456789012</td></tr></table>"""
        rows = procurement(html, 'https://old.goszakup.gov.kz/', '2026-12-29')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['bin'], '123456789012')

    def test_vacancy_without_identity_stays_unmatched(self):
        html = '<a href="/ru/vacancy/test">Работа</a><span class="company-name">ТОО Альфа</span><li class="location">Алматы</li>'
        rows = vacancies(html, '2026-12-29')
        self.assertEqual(len(rows), 1)
        self.assertEqual(merge([], rows, []), [])
        self.assertEqual(identity_name('ТОО Альфа'), identity_name('Альфа'))

    def test_stale_signal_not_ready(self):
        row = dict(bin='123456789012', phone='corporate', contact_checked='2026-12-29',
                   signals=[dict(published='2026-10-01')])
        self.assertFalse(score(row, '2026-12-29')['ready'])

    def test_ai_requires_known_sources_and_fresh_date(self):
        state = dict(day='2026-12-29', companies=[dict(bin='123456789012', evidence=[dict(url='https://example.org/')])])
        item = dict(bin='123456789012', analyzed_at='2026-12-29', evidence_urls=['https://other.org/'],
                    hypothesis='h', proposal='p', reason='r', opening='o', next_step='n')
        self.assertEqual(reviewed_analysis(state, dict(items=[item])), {})
        item['evidence_urls'] = ['https://example.org/']
        self.assertIn(item['bin'], reviewed_analysis(state, dict(items=[item])))


if __name__ == '__main__':
    unittest.main()
