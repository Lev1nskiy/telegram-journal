import unittest

from journal_icons import heading, service_label


class UnicodeTest(unittest.TestCase):
    def test_service_headings_keep_unicode_and_escape_html(self):
        self.assertEqual(heading('search', 'Поиск <&>'), '<b>🔍 Поиск &lt;&amp;&gt;</b>')
        self.assertEqual(service_label('contacts', 'Диалоги'), '💬 Диалоги')
