import pytest

from toolcase_codescope_adapter import errors
from toolcase_codescope_adapter.operations import (
    OPERATIONS,
    OPERATIONS_BY_NAME,
    TOOL_NAMES,
    get_operation,
    operation_for_tool_name,
    validate_params,
)


def test_catalog_has_unique_operations_and_tool_names():
    names = [op.name for op in OPERATIONS]
    assert len(names) == len(set(names)) == 15
    assert TOOL_NAMES == tuple(f"codescope_{name}" for name in names)
    assert len(set(TOOL_NAMES)) == 15
    for name in names:
        assert get_operation(name) is OPERATIONS_BY_NAME[name]
        assert operation_for_tool_name(f"codescope_{name}") is OPERATIONS_BY_NAME[name]


def test_write_operations_are_exactly_the_three_mutators():
    writes = {op.name for op in OPERATIONS if not op.read_only}
    assert writes == {"baseline_save", "suppress_add", "suppress_remove"}
    for op in OPERATIONS:
        if op.name in writes:
            assert op.needs_approval is True
            assert "Needs Approval" in op.tags
            assert op.risk == "Medium"
        else:
            assert op.read_only is True
            assert op.needs_approval is False
            assert op.risk == "Low"


def test_unknown_operation_and_tool_name_raise_invalid_argument():
    with pytest.raises(errors.InvalidArgument):
        get_operation("nope")
    with pytest.raises(errors.InvalidArgument):
        operation_for_tool_name("codescope_nope")
    with pytest.raises(errors.InvalidArgument):
        operation_for_tool_name("nope")


def test_param_schemas_are_well_formed():
    allowed_types = {"string", "integer", "boolean", "array"}
    for op in OPERATIONS:
        seen = set()
        for param in op.params:
            assert param["name"] not in seen
            seen.add(param["name"])
            assert param["type"] in allowed_types
            assert isinstance(param["description"], str) and param["description"]
            if param["type"] == "array":
                assert param.get("item_type") == "string"
            if "minimum" in param or "maximum" in param:
                assert param["type"] == "integer"


def test_validate_params_applies_defaults_and_rejects_unknown_or_missing():
    analyze = get_operation("analyze")
    params = validate_params(analyze, {"target": "D:/demo"})
    assert params["target"] == "D:/demo"
    assert params["detail"] == "summary"
    assert params["limit"] == 20
    assert params["cache"] is False
    assert params["skip_git"] is False
    assert params["skip_security"] is False
    assert "timeout" not in params

    with pytest.raises(errors.InvalidArgument, match="unknown parameter"):
        validate_params(analyze, {"target": "x", "guess": 1})
    with pytest.raises(errors.InvalidArgument, match="missing required parameter 'target'"):
        validate_params(analyze, {})
    assert validate_params(get_operation("status"), {}) == {}


@pytest.mark.parametrize(
    "params,match",
    [
        ({"target": 5}, "must be a string"),
        ({"target": "x", "detail": "verbose"}, "must be one of"),
        ({"target": "x", "limit": "5"}, "must be an integer"),
        ({"target": "x", "limit": True}, "must be an integer"),
        ({"target": "x", "limit": 0}, "must be >= 1"),
        ({"target": "x", "limit": 201}, "must be <= 200"),
        ({"target": "x", "cache": "yes"}, "must be a boolean"),
        ({"target": "x", "category": "security"}, "must be an array"),
        ({"target": "x", "category": [1]}, "only strings"),
        ({"target": "x", "category": ["bogus"]}, "items must be one of"),
        ({"target": "x", "timeout": 4}, "must be >= 5"),
    ],
)
def test_validate_params_rejects_bad_values(params, match):
    with pytest.raises(errors.InvalidArgument, match=match):
        validate_params(get_operation("analyze"), params)


def test_validate_params_accepts_tuple_categories_and_defaults():
    params = validate_params(get_operation("analyze"), {"target": "x", "category": ("security", "complexity")})
    assert params["category"] == ["security", "complexity"]
