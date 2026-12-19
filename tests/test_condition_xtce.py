"""
Comparison values written for enumerated references.

Yamcs reads the ``Value`` of a comparison as a label when
``useCalibratedValue`` is true, and as a raw integer when it is false.
"""

from enum import IntEnum
from xml.etree import ElementTree as ET

import pytest

import yamcs.pymdb as Y

CHOICES = [(0, "IDLE"), (1, "BUSY"), (4, "FAULT")]


def _exported_condition(build_condition) -> tuple[str, str, str]:
    # Builds a packet whose restriction is build_condition(...), exports the
    # system and returns (useCalibratedValue, operator, value).
    system = Y.System("Spacecraft")
    mode = Y.EnumeratedParameter(
        system=system, name="mode", choices=CHOICES, encoding=Y.uint8_t
    )
    mode_member = Y.EnumeratedMember(name="mode", choices=CHOICES, encoding=Y.uint8_t)
    status = Y.AggregateParameter(system=system, name="status", members=[mode_member])
    header = Y.Container(
        system=system,
        name="header",
        abstract=True,
        entries=[Y.ParameterEntry(mode), Y.ParameterEntry(status)],
    )
    Y.Container(
        system=system,
        name="packet",
        base=header,
        condition=build_condition(mode, Y.ParameterMember(status, mode_member)),
    )

    document = ET.fromstring(system.dumps())
    namespace = document.tag[1 : document.tag.index("}")]
    ns = {"x": namespace}
    conditions = list(document.iter(f"{{{namespace}}}Condition"))
    assert len(conditions) == 1
    condition = conditions[0]
    return (
        condition.find("x:ParameterInstanceRef", ns).attrib["useCalibratedValue"],
        condition.find("x:ComparisonOperator", ns).text,
        condition.find("x:Value", ns).text,
    )


@pytest.mark.parametrize("on_member", [False, True])
@pytest.mark.parametrize(
    "value, calibrated, expected",
    [
        # A calibrated comparison takes the label, also for value 0.
        (0, True, ("true", "IDLE")),
        (4, True, ("true", "FAULT")),
        # A label is written as given.
        ("FAULT", True, ("true", "FAULT")),
        # A raw comparison takes the integer, never the label.
        (0, False, ("false", "0")),
        (4, False, ("false", "4")),
    ],
)
def test_enumerated_comparison_values(value, calibrated, expected, on_member):
    def build(parameter, member):
        ref = member if on_member else parameter
        return Y.EqExpression(ref=ref, value=value, calibrated=calibrated)

    use_calibrated, operator, text = _exported_condition(build)
    assert operator == "=="
    assert (use_calibrated, text) == expected


class Mode(IntEnum):
    IDLE = 0
    BUSY = 1
    FAULT = 4


@pytest.mark.parametrize(
    "value, calibrated, expected",
    [
        # An IntEnum is an integer: its label when calibrated, its number
        # when raw, never its Python name.
        (Mode.IDLE, True, ("true", "IDLE")),
        (Mode.BUSY, False, ("false", "1")),
        (Mode.FAULT, False, ("false", "4")),
        # A bool is an integer too: a raw comparison gets 1 or 0, not "true".
        (True, False, ("false", "1")),
        (False, False, ("false", "0")),
    ],
)
def test_integer_subclasses_follow_the_same_rule(value, calibrated, expected):
    def build(parameter, member):
        return Y.EqExpression(ref=parameter, value=value, calibrated=calibrated)

    use_calibrated, operator, text = _exported_condition(build)
    assert operator == "=="
    assert (use_calibrated, text) == expected


@pytest.mark.parametrize(
    "helper, operator",
    [
        (Y.eq, "=="),
        (Y.ne, "!="),
        (Y.lt, "<"),
        (Y.lte, "<="),
        (Y.gt, ">"),
        (Y.gte, ">="),
    ],
)
def test_the_rule_holds_for_every_operator(helper, operator):
    def build(parameter, member):
        return helper(parameter, 0)

    assert _exported_condition(build) == ("true", operator, "IDLE")

    def build_raw(parameter, member):
        return helper(parameter, 1, calibrated=False)

    assert _exported_condition(build_raw) == ("false", operator, "1")


def test_an_integer_without_a_label_is_refused_only_when_calibrated():
    def build(parameter, member):
        return Y.EqExpression(ref=parameter, value=7)

    with pytest.raises(KeyError):
        _exported_condition(build)

    def build_raw(parameter, member):
        return Y.EqExpression(ref=parameter, value=7, calibrated=False)

    assert _exported_condition(build_raw) == ("false", "==", "7")
