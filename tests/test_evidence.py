import unittest
from datetime import date
from analytics.evidence import audit, key, retain_indicators, with_offers
from collectors.market import credit_check


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(name='NPL', value=3.9, unit='%', period='на 2026-11-01', url='https://example.org/')
        self.data = dict(region='РК', indicators=[self.row, self.row], verification={'verified': 999})
        self.proof = {key('РК','indicators', self.row): dict(state='verified', date='2026-12-05', note='Таблица')}

    def test_scope_and_dedup(self):
        counts, rows = audit(self.data, self.proof, date(2026,12,5))
        self.assertEqual((counts['verified'], len(rows)), (1,1))
        self.row['value'] = 4
        self.assertEqual(audit(self.data, self.proof, date(2026,12,5))[0]['pending'], 1)

    def test_stale(self):
        self.assertEqual(audit(self.data, self.proof, date(2026,12,27))[0]['outdated'], 1)

    def test_blocked(self):
        def blocked(url):
            raise OSError()
        result = credit_check(dict(name='A', links={}, url='https://example.org'), {}, '2026-12-27', blocked)
        self.assertNotIn('rates', result)
        self.assertIn('Нет доступа', result['status'])

    def test_conflicting_product(self):
        result = credit_check(dict(name='BCC'), {'BCC':'https://www.bcc.kz/business/loans/ip-online-credit/'},
                              '2026-12-27', lambda url: 'ГЭСВ от 28% до 42% ' * 10)
        self.assertNotIn('rates', result)
        self.assertIn('Расхождение', result['status'])

    def test_archive_requires_proof_and_matching_region(self):
        for region, ledger, expected in [('РК', self.proof, 1), ('РК', {}, 0), ('ВКО', self.proof, 0)]:
            data = dict(region=region, indicators=[])
            retain_indicators(data, self.data, ledger)
            self.assertEqual(len(data['indicators']), expected)
            if expected:
                self.assertEqual(audit(data, ledger, date(2026,12,27))[0]['archived'], 1)
                retain_indicators(data, self.data, ledger)
                self.assertEqual(len(data['indicators']), 1)

    def test_new_reading_and_retirement_override_archive(self):
        current = dict(self.row, value=4.1)
        data = dict(region='РК', indicators=[current])
        retain_indicators(data, self.data, self.proof)
        self.assertEqual(data['indicators'], [current])
        data.update(indicators=[], retired_indicators=['NPL'])
        retain_indicators(data, self.data, self.proof)
        self.assertFalse(data['indicators'])

    def test_offer_dedup_and_isolation(self):
        offer = dict(bank='A', url='https://example.org')
        data = dict(region='РК',competitors=[offer])
        extra = dict(region='РК',offers=[offer,dict(offer,bank='B')])
        self.assertEqual(len(with_offers(data,extra)['competitors']),2)
        self.assertEqual(len(data['competitors']),1)
        self.assertEqual(with_offers(data,dict(extra,region='ВКО')),data)
