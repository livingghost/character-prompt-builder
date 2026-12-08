from __future__ import annotations

import unittest

import candidate_quantity as quantity
import production_authoring


class CandidateQuantityTests(unittest.TestCase):
    def test_default_only_applies_to_new_unspecified_generation(self):
        self.assertEqual(quantity.default_count(requested=None, is_new_generation=True), 3)
        self.assertEqual(quantity.default_count(requested=7, is_new_generation=True), 7)
        self.assertIsNone(quantity.default_count(requested=None, is_new_generation=False))
        self.assertIsNone(quantity.default_count(requested=None, is_new_generation=True, retained=True))

    def test_authoring_blank_uses_three_for_new_generation_and_keeps_explicit_count(self):
        new_task = {'execution': 'dispatcher', 'route': 'generation'}
        self.assertEqual(production_authoring.blank(new_task)['generation']['count'], 3)
        existing_task = {'execution': 'dispatcher', 'route': 'generation',
                         'generation': {'count': 6}}
        self.assertEqual(production_authoring.blank(existing_task)['generation']['count'], 6)

    def test_partitions_model_maximum_into_exact_outputs(self):
        plan = quantity.partition(25, maximum=20)
        self.assertEqual([row['count'] for row in plan], [20, 5])
        self.assertEqual([(row['first_output'], row['last_output']) for row in plan], [(1, 20), (21, 25)])

    def test_fixed_single_output_contract_creates_one_child_per_output(self):
        self.assertEqual([row['count'] for row in quantity.partition(3, fixed_count=1)], [1, 1, 1])

    def test_finite_provider_counts_use_exact_minimum_partition(self):
        self.assertEqual([row['count'] for row in quantity.partition(6, allowed_counts=[3, 4])], [3, 3])
        self.assertEqual([row['count'] for row in quantity.partition(3, schema={'enum': [1, 2]})], [2, 1])
        with self.assertRaisesRegex(ValueError, 'cannot partition 3'):
            quantity.partition(3, allowed_counts=[2])

    def test_interval_schema_finds_a_valid_remainder_partition(self):
        rows = quantity.partition(5, schema={'type': 'integer', 'minimum': 2, 'maximum': 4})
        self.assertEqual([row['count'] for row in rows], [3, 2])
        with self.assertRaisesRegex(ValueError, 'cannot partition 3'):
            quantity.partition(3, schema={'type': 'integer', 'minimum': 2, 'maximum': 2})

    def test_multiple_of_is_enforced_as_a_stride(self):
        rows = quantity.partition(12, schema={'type': 'integer', 'minimum': 2,
                                             'maximum': 10, 'multipleOf': 3})
        self.assertEqual([row['count'] for row in rows], [9, 3])
        with self.assertRaisesRegex(ValueError, 'cannot partition 8'):
            quantity.partition(8, schema={'type': 'integer', 'minimum': 3,
                                         'maximum': 6, 'multipleOf': 3})

    def test_known_external_count_field_cannot_be_remapped(self):
        quantity.validate_count_field(['parameters', 'numberResults'], ['parameters', 'numberResults'], known=True)
        with self.assertRaisesRegex(ValueError, 'differs from the selected provider contract'):
            quantity.validate_count_field(['customCount'], ['parameters', 'numberResults'], known=True)
        quantity.validate_count_field(['customCount'], None, known=False)


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
