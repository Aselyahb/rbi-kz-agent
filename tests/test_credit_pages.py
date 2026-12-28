import unittest
from collectors.market import terms, failure
from urllib.error import HTTPError


class CreditPages(unittest.TestCase):
    def test_variants(self):
        for text, expected in [
            ('(ГЭСВ) по Бизнес Кредиту от Kaspi Pay — 46%.', 'ГЭСВ 46%'),
            ('ГЭСВ 21–35%', 'ГЭСВ 21–35%'),
            ('ГЭСВ от 44,08 до 46,00%', 'ГЭСВ от 44,08 до 46,00%'),
            ('ГЭСВ: (25,28% -35,48)', 'ГЭСВ 25,28% – 35,48%'),
            ('ЖТСМ 28,02%-дан 46%', 'ЖТСМ 28,02%-дан 46%')]:
            self.assertEqual(terms(text, 'Кредиты МСБ'), [expected])

    def test_failures(self):
        for code in [403,404,429,503]:
            self.assertIn(str(code),failure(HTTPError('https://example.org',code,'',{},None)))
