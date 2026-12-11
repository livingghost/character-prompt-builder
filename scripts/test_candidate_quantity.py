from __future__ import annotations

import unittest

import candidate_quantity as quantity
import production_authoring
from state_protocol import validate_against_schema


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

    def test_enum_is_intersected_with_schema_and_model_maximum(self):
        schema = {'type': 'integer', 'enum': [1, 2], 'maximum': 1}
        rows = quantity.partition(2, schema=schema)
        self.assertEqual([row['count'] for row in rows], [1, 1])
        self.assertTrue(all(not validate_against_schema(row['count'], schema) for row in rows))

        schema = {'type': 'integer', 'enum': [1, 2, 3], 'minimum': 2, 'maximum': 3}
        rows = quantity.partition(6, schema=schema, maximum=2)
        self.assertEqual([row['count'] for row in rows], [2, 2, 2])
        self.assertTrue(all(not validate_against_schema(row['count'], schema) for row in rows))

    def test_const_and_enum_must_both_allow_each_count(self):
        with self.assertRaisesRegex(ValueError, 'permits no positive output count'):
            quantity.partition(3, schema={'type': 'integer', 'const': 3, 'enum': [1, 2]})
        schema = {'type': 'integer', 'const': 2, 'enum': [1, 2], 'maximum': 2}
        rows = quantity.partition(4, schema=schema)
        self.assertEqual([row['count'] for row in rows], [2, 2])
        self.assertTrue(all(not validate_against_schema(row['count'], schema) for row in rows))
        with self.assertRaisesRegex(ValueError, 'permits no positive output count'):
            quantity.partition(2, schema={'type': 'integer', 'const': 2, 'maximum': 1})

    def test_finite_counts_obey_exclusive_bounds_and_multiple(self):
        schema = {'type': 'integer', 'enum': [2, 4, 6, 8], 'minimum': 3,
                  'exclusiveMinimum': 4, 'maximum': 8, 'exclusiveMaximum': 8, 'multipleOf': 2}
        rows = quantity.partition(12, schema=schema)
        self.assertEqual([row['count'] for row in rows], [6, 6])
        self.assertTrue(all(not validate_against_schema(row['count'], schema) for row in rows))
        with self.assertRaisesRegex(ValueError, 'cannot partition 8'):
            quantity.partition(8, schema=schema)
        with self.assertRaisesRegex(ValueError, 'permits no positive output count'):
            quantity.partition(3, schema={'type': 'integer', 'const': 3, 'enum': [2, 3], 'multipleOf': 2})

    def test_known_external_count_field_cannot_be_remapped(self):
        quantity.validate_count_field(['parameters', 'numberResults'], ['parameters', 'numberResults'], known=True)
        with self.assertRaisesRegex(ValueError, 'differs from the selected provider contract'):
            quantity.validate_count_field(['customCount'], ['parameters', 'numberResults'], known=True)
        quantity.validate_count_field(['customCount'], None, known=False)


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
