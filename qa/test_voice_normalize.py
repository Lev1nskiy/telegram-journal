import unittest

from voice_normalize import normalize_transcript


class VoiceNormalizationTest(unittest.TestCase):
    def test_initial_hesitation_and_whitespace(self):
        self.assertEqual(normalize_transcript('  Эм\t эм,  позвони врачу. '), 'Эм, позвони врачу.')

    def test_keeps_semantic_repetition_corrections_and_clause_boundary(self):
        original = 'Скажи «ну ну». Не сегодня, а завтра к полтретьему.\r\nПопроси Машу купить 2 кг хлеба.'
        self.assertEqual(normalize_transcript(original), original.replace('\r\n', '\n'))
