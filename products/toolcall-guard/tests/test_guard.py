import os
import sys
import unittest

# Make the package root importable without installation.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from guard import MAX_INPUT_CHARS, validate, correction_hint, repair_json  # noqa: E402


PERSON_SCHEMA = {
    "type": "object",
    "required": ["name", "age"],
    "properties": {
        "name": {"type": "string"},
        "age": {"type": "integer"},
        "role": {"type": "string", "enum": ["admin", "user", "guest"]},
    },
}


class TestFiniteNumbers(unittest.TestCase):
    def test_repair_rejects_non_finite_numbers_on_both_paths(self):
        for number in ('NaN', 'Infinity', '-Infinity', '1e999', '-1e999'):
            for source in (number, '{"x": [' + number + ']}',
                           "{'x': [" + number + ',],}'):
                with self.subTest(source=source):
                    self.assertEqual(repair_json(source), (False, None))

    def test_number_schema_rejects_non_finite_floats(self):
        for value in (float('nan'), float('inf'), float('-inf')):
            for schema_type in ('number', ['number', 'null']):
                with self.subTest(value=value, schema_type=schema_type):
                    self.assertTrue(validate(value, {'type': schema_type}))

    def test_finite_numbers_large_integers_and_strings_still_work(self):
        for value in (0, -2, 1.5, 1e308, 10**400):
            with self.subTest(value=value):
                self.assertEqual(validate(value, {'type': 'number'}), [])
                self.assertEqual(repair_json(str(value)), (True, value))
        self.assertEqual(repair_json("{'x': 'Infinity',}"),
                         (True, {'x': 'Infinity'}))


class TestValidateCompliant(unittest.TestCase):
    def test_fully_compliant_args_yield_no_errors(self):
        errors = validate({"name": "Ada", "age": 36, "role": "admin"}, PERSON_SCHEMA)
        self.assertEqual(errors, [])

    def test_optional_field_absent_is_fine(self):
        errors = validate({"name": "Ada", "age": 36}, PERSON_SCHEMA)
        self.assertEqual(errors, [])


class TestValidateRequired(unittest.TestCase):
    def test_missing_required_is_flagged_with_path(self):
        errors = validate({"name": "Ada"}, PERSON_SCHEMA)
        kinds = {e["kind"] for e in errors}
        self.assertIn("required", kinds)
        paths = {e["path"] for e in errors if e["kind"] == "required"}
        self.assertIn("age", paths)

    def test_required_error_has_all_three_keys(self):
        errors = validate({"name": "Ada"}, PERSON_SCHEMA)
        self.assertTrue(errors)
        for e in errors:
            self.assertIn("path", e)
            self.assertIn("message", e)
            self.assertIn("kind", e)


class TestValidateType(unittest.TestCase):
    def test_type_mismatch_is_flagged(self):
        errors = validate({"name": "Ada", "age": "thirty"}, PERSON_SCHEMA)
        type_errors = [e for e in errors if e["kind"] == "type"]
        self.assertTrue(type_errors)
        self.assertIn("age", {e["path"] for e in type_errors})

    def test_integer_rejects_bool(self):
        # bool is a subclass of int in Python; integer type must reject True.
        errors = validate({"name": "Ada", "age": True}, PERSON_SCHEMA)
        self.assertTrue(any(e["kind"] == "type" and e["path"] == "age" for e in errors))

    def test_number_accepts_int_and_float(self):
        schema = {"type": "object", "properties": {"x": {"type": "number"}}}
        self.assertEqual(validate({"x": 3}, schema), [])
        self.assertEqual(validate({"x": 3.5}, schema), [])

    def test_nested_object_type_path_is_dotted(self):
        schema = {
            "type": "object",
            "properties": {
                "addr": {
                    "type": "object",
                    "properties": {"zip": {"type": "string"}},
                }
            },
        }
        errors = validate({"addr": {"zip": 12345}}, schema)
        self.assertTrue(any(e["path"] == "addr.zip" and e["kind"] == "type" for e in errors))


class TestValidateEnum(unittest.TestCase):
    def test_nested_enum_values_distinguish_booleans_from_numbers(self):
        for value, candidate in (([True], [1]), ([False], [0]),
                                 ({"x": True}, {"x": 1}),
                                 ({"x": [False]}, {"x": [0]})):
            with self.subTest(value=value, candidate=candidate):
                self.assertEqual(validate(value, {"enum": [candidate]})[0]["kind"], "enum")

    def test_nested_enum_numbers_and_object_key_order_still_match(self):
        self.assertEqual(validate({"a": [1], "b": True},
                                  {"enum": [{"b": True, "a": [1.0]}]}), [])

    def test_value_not_in_enum_is_flagged(self):
        errors = validate({"name": "Ada", "age": 36, "role": "superuser"}, PERSON_SCHEMA)
        enum_errors = [e for e in errors if e["kind"] == "enum"]
        self.assertTrue(enum_errors)
        self.assertIn("role", {e["path"] for e in enum_errors})


class TestRepairJson(unittest.TestCase):
    def test_single_quote_escape_is_preserved_as_apostrophe(self):
        self.assertEqual(repair_json(r"{'text': 'don\'t'}"), (True, {"text": "don't"}))

    def test_unterminated_single_quoted_values_are_not_invented(self):
        for raw in ("'partial", "{'x': 'partial", "{'x': 'partial\\", "{'x': 'partial\\'"):
            with self.subTest(raw=raw):
                self.assertEqual(repair_json(raw), (False, None))

    def test_repaired_quotes_preserve_json_escapes_and_double_quotes(self):
        self.assertEqual(repair_json(r'''{'text': 'a "quote"\nnext\\end'}'''),
                         (True, {"text": 'a "quote"\nnext\\end'}))

    def test_trailing_comma_in_object(self):
        ok, obj = repair_json('{"a": 1, "b": 2,}')
        self.assertTrue(ok)
        self.assertEqual(obj, {"a": 1, "b": 2})

    def test_trailing_comma_in_array(self):
        ok, obj = repair_json('[1, 2, 3,]')
        self.assertTrue(ok)
        self.assertEqual(obj, [1, 2, 3])

    def test_single_quotes_converted(self):
        ok, obj = repair_json("{'name': 'Ada', 'age': 36}")
        self.assertTrue(ok)
        self.assertEqual(obj, {"name": "Ada", "age": 36})

    def test_missing_closing_brace_appended(self):
        ok, obj = repair_json('{"a": 1, "b": 2')
        self.assertTrue(ok)
        self.assertEqual(obj, {"a": 1, "b": 2})

    def test_missing_closing_bracket_appended(self):
        ok, obj = repair_json('[1, 2, 3')
        self.assertTrue(ok)
        self.assertEqual(obj, [1, 2, 3])

    def test_combined_breakage(self):
        ok, obj = repair_json("{'a': [1, 2,], 'b': 'x'")
        self.assertTrue(ok)
        self.assertEqual(obj, {"a": [1, 2], "b": "x"})

    def test_already_valid_passes_through(self):
        ok, obj = repair_json('{"a": 1}')
        self.assertTrue(ok)
        self.assertEqual(obj, {"a": 1})

    def test_irreparable_garbage_returns_false_none(self):
        ok, obj = repair_json("this is not json at all <<>>")
        self.assertFalse(ok)
        self.assertIsNone(obj)

    def test_empty_string_returns_false_none(self):
        ok, obj = repair_json("")
        self.assertFalse(ok)
        self.assertIsNone(obj)


class TestCorrectionHint(unittest.TestCase):
    def test_hint_contains_each_field_path(self):
        errors = validate({"name": "Ada", "role": "superuser"}, PERSON_SCHEMA)
        hint = correction_hint(errors)
        self.assertIsInstance(hint, str)
        for e in errors:
            self.assertIn(e["path"], hint)

    def test_hint_mentions_kinds(self):
        errors = validate({"name": 1, "age": "x"}, PERSON_SCHEMA)
        hint = correction_hint(errors)
        self.assertIn("type", hint)

    def test_empty_errors_hint_is_nonempty(self):
        hint = correction_hint([])
        self.assertIsInstance(hint, str)
        self.assertTrue(hint.strip())


class TestB11Regressions(unittest.TestCase):
    def test_union_type_is_enforced(self):
        schema = {"type": "object",
                  "properties": {"a": {"type": ["string", "null"]}}}
        self.assertEqual(validate({"a": "x"}, schema), [])
        self.assertEqual(validate({"a": None}, schema), [])
        errors = validate({"a": 5}, schema)
        self.assertEqual([e["kind"] for e in errors], ["type"])
        self.assertEqual(errors[0]["path"], "a")

    def test_unknown_type_and_union_unknown_member_are_rejected(self):
        for bad_schema in (
            {"type": "int"},
            {"type": ["string", "future-type"]},
            {"type": []},
            {"type": 123},
        ):
            with self.subTest(bad_schema=bad_schema):
                errors = validate(5, bad_schema)
                self.assertEqual(len(errors), 1)
                self.assertEqual(errors[0]["kind"], "schema")

    def test_items_validation_for_arrays_and_tuples(self):
        schema = {
            "type": "object",
            "properties": {
                "tags": {"type": "array", "items": {"type": "string", "minLength": 2}},
                "pair": {"type": "array", "items": [{"type": "string"}, {"type": "integer"}]},
            },
        }
        self.assertEqual(validate({"tags": ["ok", "go"], "pair": ["x", 1]}, schema), [])
        errors = validate({"tags": ["ok", "a", 99], "pair": ["x", "bad"]}, schema)
        by_path = {e["path"]: e["kind"] for e in errors}
        self.assertEqual(by_path["tags[1]"], "minLength")
        self.assertEqual(by_path["tags[2]"], "type")
        self.assertEqual(by_path["pair[1]"], "type")

    def test_additional_properties_false_and_subschema(self):
        strict = {
            "type": "object",
            "properties": {"id": {"type": "integer"}},
            "additionalProperties": False,
        }
        self.assertEqual(validate({"id": 1}, strict), [])
        errors = validate({"id": 1, "extra": "nope"}, strict)
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]["path"], "extra")
        self.assertEqual(errors[0]["kind"], "additionalProperties")

        typed_extra = {
            "type": "object",
            "properties": {"id": {"type": "integer"}},
            "additionalProperties": {"type": "string"},
        }
        self.assertEqual(validate({"id": 1, "label": "ok"}, typed_extra), [])
        errs = validate({"id": 1, "bad": 42}, typed_extra)
        self.assertEqual([(e["path"], e["kind"]) for e in errs], [("bad", "type")])

    def test_minimum_maximum_and_min_max_length(self):
        schema = {
            "type": "object",
            "properties": {
                "score": {"type": "number", "minimum": 0, "maximum": 100},
                "name": {"type": "string", "minLength": 2, "maxLength": 5},
            },
        }
        self.assertEqual(validate({"score": 0, "name": "Ab"}, schema), [])
        self.assertEqual(validate({"score": 100, "name": "Abcde"}, schema), [])
        low_errs = validate({"score": -1, "name": "A"}, schema)
        self.assertEqual({(e["path"], e["kind"]) for e in low_errs}, {("score", "minimum"), ("name", "minLength")})
        high_errs = validate({"score": 101, "name": "Abcdef"}, schema)
        self.assertEqual({(e["path"], e["kind"]) for e in high_errs}, {("score", "maximum"), ("name", "maxLength")})

    def test_repair_json_fences_python_literals_comments_and_max_input_chars(self):
        fenced = '```json\n{"ok": True, "err": False, "val": None,}\n```'
        self.assertEqual(repair_json(fenced), (True, {"ok": True, "err": False, "val": None}))

        commented = (
            "{\n"
            '  "url": "https://example.com/a//b", // keep URL inside string\n'
            "  'enabled': True, // Python bool\n"
            "  'label': 'None', // string stays string\n"
            "  'nothing': None,\n"
            "}\n"
        )
        self.assertEqual(
            repair_json(commented),
            (True, {"url": "https://example.com/a//b", "enabled": True, "label": "None", "nothing": None}),
        )

        # Input exceeding MAX_INPUT_CHARS fails closed immediately.
        oversized = '{"a": "' + ("x" * MAX_INPUT_CHARS) + '"}'
        self.assertEqual(repair_json(oversized), (False, None))

    def test_enum_does_not_confuse_bool_and_int(self):
        schema = {"type": "object", "properties": {"a": {"enum": [1, 2]}}}
        self.assertEqual(validate({"a": 1}, schema), [])
        self.assertEqual([e["kind"] for e in validate({"a": True}, schema)],
                         ["enum"])
        schema = {"type": "object", "properties": {"a": {"enum": [True]}}}
        self.assertEqual(validate({"a": True}, schema), [])
        self.assertTrue(validate({"a": 1}, schema))

    def test_pathologically_deep_json_fails_closed(self):
        self.assertEqual(repair_json("[" * 200000), (False, None))
        self.assertEqual(repair_json("{'a':" * 50000), (False, None))


if __name__ == "__main__":
    unittest.main()
