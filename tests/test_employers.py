import unittest
from collectors.employers import procurement, vacancies, merge, score, reviewed_analysis, identity_name, registry_details, employer_fingerprint, analysis_queue


class EmployerTests(unittest.TestCase):
    def test_analysis_queue_resumes_and_reopens_on_change(self):
        company = dict(bin='123456789012', name='ТОО Альфа', evidence=[dict(url='https://example.kz/')])
        state = dict(day='2026-12-29', companies=[company])
        item = dict(bin=company['bin'], fingerprint=employer_fingerprint(company), analyzed_at=state['day'],
                    evidence_urls=['https://example.kz/'], hypothesis='h', proposal='p', reason='r', opening='o', next_step='n')
        self.assertEqual(analysis_queue(state, dict(items=[item]))['pending'], 1)
        item.update(focus='f', director_script='d', accountant_script='a', benefit='b', closing='c',
                    questions=['q'], talking_points=['t'], objections=[dict(objection='o', response='r')],
                    facts=[dict(fact='x', use='u', url='https://other.kz/')])
        self.assertEqual(analysis_queue(state, dict(items=[item]))['pending'], 1)
        item['facts'][0]['url'] = item['evidence_urls'][0]
        self.assertEqual(analysis_queue(state, dict(items=[item]))['pending'], 0)
        company['territory'] = 'Алматы'
        self.assertEqual(analysis_queue(state, dict(items=[item]))['pending'], 1)
        self.assertEqual(reviewed_analysis(state, dict(items=[item])), {})

    def test_analysis_queue_limit_includes_no_signal(self):
        companies = [dict(bin=f'{n:012}', name=str(n), evidence=[dict(url='https://example.kz/')]) for n in range(25)]
        queue = analysis_queue(dict(day='2026-12-29', companies=companies), {}, limit=20)
        self.assertEqual(queue['pending'], 25)
        self.assertEqual(len(queue['items']), 20)

    def test_queue_all_and_verified_size_priority(self):
        companies = [dict(bin=f'{n:012}', name=str(n), evidence=[dict(url='https://example.org/')]) for n in range(25)]
        state = dict(day='2026-12-29', companies=companies)
        item = dict(bin=companies[-1]['bin'], employee_count=800, size_source_url='https://example.org/')
        queue = analysis_queue(state, dict(items=[item]))
        self.assertEqual(len(queue['items']), 25)
        self.assertEqual(queue['items'][0]['bin'], item['bin'])
        item['size_source_url'] = 'https://unrelated.org/'
        self.assertIsNone(next(v for v in analysis_queue(state, dict(items=[item]))['items'] if v['bin'] == item['bin'])['employee_count'])

    def test_research_sources_published_with_valid_base_evidence(self):
        state = dict(day='2026-12-29', companies=[dict(bin='123456789012', evidence=[dict(url='https://example.org/')])])
        item = dict(bin='123456789012', analyzed_at=state['day'], evidence_urls=['https://example.org/'],
                    hypothesis='h', proposal='p', reason='r', opening='o', next_step='n',
                    research_sources=[dict(url='https://company.kz/news', title='Новость', checked=state['day'], claim='Открыт филиал'),
                                      dict(url='http://localhost/', title='x', checked='x', claim='x')],
                    employee_count=800, size_source_url='https://company.kz/news')
        result = reviewed_analysis(state, dict(items=[item]))[item['bin']]
        self.assertEqual(len(result['research_sources']), 1)
        self.assertEqual(result['employee_count'], 800)

    def test_registry_details_allowlist_and_bin(self):
        page = '''<table><tr><th>БИН участника</th><td>123456789012</td></tr>
        <tr><th>E-Mail:</th><td>office@example.kz</td></tr>
        <tr><th>Контактный телефон:</th><td>87272555555</td></tr>
        <tr><th>ИИН</th><td>111111111111</td></tr>
        <tr><th>ФИО</th><td>ИВАНОВ ИВАН ИВАНОВИЧ</td></tr></table>
        <!-- <tr><th>E-Mail:</th><td>wrong@example.kz</td></tr> -->'''
        result = registry_details(page, '123456789012', 'https://example.kz/', '2026-12-29')
        self.assertEqual(result['registry_email'], 'office@example.kz')
        self.assertEqual(result['registry_head'], 'ИВАНОВ ИВАН ИВАНОВИЧ')
        self.assertNotIn('111111111111', str(result))
        with self.assertRaises(ValueError):
            registry_details(page, '999999999999', '', '2026-12-29')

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
