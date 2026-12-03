"""Смена формата не даёт модели полномочий, новых ссылок или точной даты."""
import unittest
from intelligence_compact import proposal
from qa.test_intelligence_251 import context
class CompactTest(unittest.TestCase):
    def test_concrete_task_keeps_verbatim_extraction_in_application(self):
        value=proposal(dict(i=2,r=1,e=['m1'],k=None),context())
        self.assertEqual(value['decision'],'SUGGEST');self.assertIsNone(value['action']);self.assertIsNone(value['temporal_expression']);self.assertTrue(value['requires_confirmation'])
    def test_care_and_wish_are_not_proposals(self):
        for i in (7,8,9,10,11,12,13,14,15):self.assertEqual(proposal(dict(i=i,r=0,e=['m1'],k=None),context())['decision'],'NO_ACTION')
    def test_delegation_is_not_account_owner_task(self):self.assertEqual(proposal(dict(i=2,r=2,e=['m1'],k=None),context())['decision'],'ABSTAIN')
    def test_unknown_role_abstains(self):self.assertEqual(proposal(dict(i=2,r=0,e=['m1'],k=None),context())['decision'],'ABSTAIN')
    def test_refinement_without_task_link_abstains(self):self.assertEqual(proposal(dict(i=17,r=1,e=['m1'],k=None),context())['decision'],'ABSTAIN')
    def test_forged_reference_fails(self):
        with self.assertRaises(ValueError):proposal(dict(i=2,r=1,e=['other'],k=None),context())
    def test_forged_task_and_boolean_enum_fail(self):
        for change in ({'k':'other'},{'i':True},{'r':True},{'i':999},{'sql':'DROP TABLE'}):
            with self.assertRaises(ValueError):proposal({**dict(i=2,r=1,e=['m1'],k=None),**change},context())
