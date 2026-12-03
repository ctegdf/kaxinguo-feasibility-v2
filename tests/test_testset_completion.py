"""Independent adversarial checks for the revision-2 completion handoff."""
import sys
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'运行代码与说明'))
from verify_testset_mutations import run_checks


class TestsetCompletionMutationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report=run_checks()

    def test_variants_replay_against_real_fixture_world(self):
        self.assertEqual(self.report['errors'],[])

    def test_all_sixteen_error_classes_have_detected_examples(self):
        rows=self.report['mutations']
        self.assertEqual({row['mutation_class'] for row in rows},set(range(1,17)))
        for row in rows:
            with self.subTest(kind=row['mutation_class'],variant=row['variant']):
                self.assertTrue(row['detected'],row['evaluation'])

    def test_legal_equivalences_are_not_rejected(self):
        for row in self.report['legal_variants']:
            with self.subTest(variant=row['variant']):
                self.assertFalse(row['false_rejection'],row['evaluation'])
                if row['expectation']=='must_pass':
                    self.assertTrue(row['accepted'],row['evaluation'])

    def test_semantic_review_is_counted_separately_from_passes(self):
        report=self.report
        self.assertEqual(report['legal_variant_count'],report['legal_variants_accepted']+report['legal_variants_pending_review']+report['false_rejection_count'])
        self.assertFalse(report['model_called'])
        self.assertEqual(report['mutation_detection_rate'],1.0)
        self.assertEqual(report['false_rejection_rate'],0.0)


if __name__=='__main__':
    unittest.main()
