import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from json_schema_enforcer import evaluate, stamp


def run(payload, schema):
    """Evaluate a payload against a schema through the public envelope.

        Wraps the two arguments in the payload/schema dict evaluate expects.
    """
    return evaluate({"payload": payload, "schema": schema})


def test_valid_simple_object():
    """Check that a conforming object validates with no violations.
    """
    r = run({"name": "x", "age": 3},
            {"type": "object",
             "properties": {"name": {"type": "string"},
                            "age": {"type": "integer"}},
             "required": ["name"]})
    assert r["valid"] is True
    assert r["violations"] == []


def test_type_mismatch_reported_with_path():
    """Check that a type mismatch is reported with its property path and the type rule.
    """
    r = run({"age": "three"},
            {"type": "object", "properties": {"age": {"type": "integer"}}})
    assert r["valid"] is False
    assert r["violations"][0]["path"] == "/age"
    assert r["violations"][0]["rule"] == "type"


def test_boolean_is_not_a_number():
    """Check that a boolean fails the number type but passes the boolean type.
    """
    r = run(True, {"type": "number"})
    assert r["valid"] is False
    r2 = run(True, {"type": "boolean"})
    assert r2["valid"] is True


def test_integral_float_is_integer():
    """Check that an integral float counts as integer and a fractional float does not.
    """
    assert run(2.0, {"type": "integer"})["valid"] is True
    assert run(2.5, {"type": "integer"})["valid"] is False


def test_required_missing():
    """Check that each missing required property produces its own required violation.
    """
    r = run({}, {"type": "object", "required": ["id", "name"]})
    rules = [v["rule"] for v in r["violations"]]
    assert rules == ["required", "required"]


def test_all_violations_collected():
    """Check that violations from two properties are both collected, not stopped at the first.
    """
    r = run({"a": "x", "b": "y"},
            {"type": "object",
             "properties": {"a": {"type": "integer"},
                            "b": {"type": "integer"}}})
    assert len(r["violations"]) == 2


def test_additional_properties_false():
    """Check that an undeclared property is flagged when additionalProperties is false.
    """
    r = run({"a": 1, "sneaky": 2},
            {"type": "object", "properties": {"a": {"type": "integer"}},
             "additionalProperties": False})
    assert r["valid"] is False
    assert r["violations"][0]["path"] == "/sneaky"


def test_items_and_length_bounds():
    """Check that a wrongly typed item and an over-long array are both reported.
    """
    r = run([1, "two", 3],
            {"type": "array", "items": {"type": "integer"}, "maxItems": 2})
    paths = {(v["path"], v["rule"]) for v in r["violations"]}
    assert ("/1", "type") in paths
    assert ("", "maxItems") in paths


def test_string_rules():
    """Check that minLength and pattern violations are reported and a matching string passes.
    """
    r = run("ab", {"type": "string", "minLength": 3, "pattern": "^z"})
    rules = {v["rule"] for v in r["violations"]}
    assert rules == {"minLength", "pattern"}
    assert run("zebra", {"pattern": "zeb"})["valid"] is True


def test_numeric_rules():
    """Check minimum, multipleOf, and exclusiveMaximum handling on numbers.
    """
    r = run(7, {"minimum": 10, "multipleOf": 3})
    rules = {v["rule"] for v in r["violations"]}
    assert rules == {"minimum", "multipleOf"}
    assert run(9, {"multipleOf": 3, "exclusiveMaximum": 10})["valid"] is True
    assert run(10, {"exclusiveMaximum": 10})["valid"] is False


def test_enum_and_const():
    """Check enum membership and const equality, including that the number 1 does not equal boolean true.
    """
    assert run("red", {"enum": ["red", "blue"]})["valid"] is True
    assert run("green", {"enum": ["red", "blue"]})["valid"] is False
    assert run(1, {"const": True})["valid"] is False
    assert run(True, {"const": True})["valid"] is True


def test_anyof_oneof_not():
    """Check the anyOf, oneOf, and not combinators accept and reject the documented cases.
    """
    schema = {"anyOf": [{"type": "string"}, {"type": "integer"}]}
    assert run("x", schema)["valid"] is True
    assert run(1.5, schema)["valid"] is False
    one = {"oneOf": [{"type": "number"}, {"type": "integer"}]}
    assert run(2.5, one)["valid"] is True
    assert run(2, one)["valid"] is False
    assert run("x", {"not": {"type": "string"}})["valid"] is False
    assert run(3, {"not": {"type": "string"}})["valid"] is True


def test_ref_resolution():
    """Check that a local definition reference resolves and its rules apply at the referencing path.
    """
    schema = {
        "definitions": {"pos": {"type": "integer", "minimum": 1}},
        "type": "object",
        "properties": {"count": {"$ref": "#/definitions/pos"}},
    }
    assert run({"count": 3}, schema)["valid"] is True
    r = run({"count": 0}, schema)
    assert r["valid"] is False
    assert r["violations"][0]["path"] == "/count"


def test_unresolvable_ref_is_a_violation():
    """Check that an unresolvable local reference is itself reported as a violation.
    """
    r = run(1, {"$ref": "#/definitions/missing"})
    assert r["valid"] is False
    assert r["violations"][0]["rule"] == "$ref"


def test_unsupported_keywords_named():
    """Check that schema keywords outside the supported subset are named as unsupported.
    """
    r = run({"a": 1},
            {"type": "object", "propertyNames": {"maxLength": 3},
             "contains": {"type": "integer"}})
    assert "propertyNames" in r["unsupported_keywords"]
    assert "contains" in r["unsupported_keywords"]


def test_annotations_ignored():
    """Check that annotation keywords are ignored and not reported as unsupported.
    """
    r = run("x", {"type": "string", "title": "T", "description": "D",
                  "default": "y", "examples": ["z"]})
    assert r["valid"] is True
    assert r["unsupported_keywords"] == []


def test_nested_path_reporting():
    """Check that a violation inside nested objects and arrays carries the full payload path.
    """
    schema = {"type": "object",
              "properties": {"a": {"type": "object",
                                   "properties": {
                                       "b": {"type": "array",
                                             "items": {"type": "string"}}}}}}
    r = run({"a": {"b": ["ok", 5]}}, schema)
    assert r["violations"][0]["path"] == "/a/b/1"


def test_missing_envelope_fields_raise():
    """Check that a payload missing payload or schema raises ValueError.
    """
    for bad in ({"schema": {}}, {"payload": 1}):
        try:
            evaluate(bad)
        except ValueError:
            pass
        else:
            raise AssertionError("expected ValueError")


def test_deterministic():
    """Check that evaluating the same payload twice returns identical results.
    """
    payload = {"payload": {"x": "no"},
               "schema": {"type": "object",
                          "properties": {"x": {"type": "integer"}},
                          "required": ["y"]}}
    assert evaluate(payload) == evaluate(payload)


def test_stamp_renders():
    """Check that the stamp starts with the atom header and includes the violation path.
    """
    s = stamp(run({"a": "x"}, {"properties": {"a": {"type": "integer"}}}))
    assert s.startswith("JSON SCHEMA ENFORCER")
    assert "/a" in s
