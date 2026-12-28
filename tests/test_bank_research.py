import unittest
from datetime import date
from analytics.bank_research import attach


class BankResearch(unittest.TestCase):
    def setUp(self):
        self.bank = dict(name='Example', legal='Example Ltd', url='https://example.org',credit=dict(status='403'))
        self.row = dict(bank='Example', product='SME', source='https://example.org/product',
                        checked='2026-12-29',condition='ГЭСВ 22%', evidence='ГЭСВ 22%', kind='gesv',verified=True)

    def check(self,*rows):
        q=attach(dict(banks=[self.bank]),{'Example Ltd':rows and list(rows) or []},date(2026,12,29))
        self.assertEqual(q['total'],1)
        return self.bank['research']

    def test_recheck_and_revoke(self):
        self.assertEqual(len(self.check(self.row)),1)
        self.assertFalse(self.check(self.row,dict(self.row,verified=False)))
        self.assertEqual(self.bank['credit']['status'],'403')

    def test_invalid(self):
        for change in [dict(source='https://example.org.fake.kz/x'),dict(bank='Other'),
                       dict(checked='2026-12-22'),dict(checked='2026-12-30'),
                       dict(condition='ГЭСВ 33%'),dict(valid_until='2026-12-28')]:
            self.assertFalse(self.check(dict(self.row,**change)))
