from __future__ import annotations

import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum, auto
from typing import TYPE_CHECKING, Any, Generic, Literal, Type, TypeVar, Union

from yamcs.pymdb.encodings import Encoding, TimeEncoding

if TYPE_CHECKING:
    from yamcs.pymdb.calibrators import Calibrator
    from yamcs.pymdb.commands import Argument
    from yamcs.pymdb.expressions import ParameterMember
    from yamcs.pymdb.parameters import Parameter, AbsoluteTimeParameter


InitialValueT = TypeVar("InitialValueT")


class Epoch(Enum):
    GPS = auto()
    J2000 = auto()
    TAI = auto()
    UNIX = auto()


@dataclass(frozen=True)
class CustomEpoch:
    """
    A mission-defined epoch: the UTC instant a time count starts from, and
    whether that count includes leap seconds.
    """

    utc: datetime
    """
    The epoch, in UTC. A ``datetime`` without a time zone is read as UTC.
    Yamcs keeps milliseconds, so a finer epoch is refused.
    """

    includes_leap_seconds: bool = True
    """
    ``True`` if the count includes the leap seconds inserted since the epoch,
    as TAI and GPS time do. ``False`` if it ignores them, as UNIX time does.
    """

    def __post_init__(self) -> None:
        if not isinstance(self.utc, datetime):
            raise TypeError("CustomEpoch.utc must be a datetime")
        if not isinstance(self.includes_leap_seconds, bool):
            raise TypeError("CustomEpoch.includes_leap_seconds must be a bool")
        if self.utc.microsecond % 1000:
            raise ValueError(
                "CustomEpoch.utc must be a whole number of milliseconds: "
                "Yamcs keeps milliseconds only"
            )

    @property
    def utc_text(self) -> str:
        """
        The epoch as ``YYYY-MM-DDThh:mm:ss[.sss]Z``. This is an XTCE
        ``xs:dateTime`` and the form Yamcs parses for ``epochUTC``.
        """
        utc = self.utc
        if utc.tzinfo is not None:
            utc = utc.astimezone(timezone.utc)
        text = (
            f"{utc.year:04d}-{utc.month:02d}-{utc.day:02d}"
            f"T{utc.hour:02d}:{utc.minute:02d}:{utc.second:02d}"
        )
        if utc.microsecond:
            text += f".{utc.microsecond // 1000:03d}"
        return text + "Z"


Choices = Union[Sequence[Union[tuple[int, str], tuple[int, str, str]]], Type[Enum]]


@dataclass
class ParameterValue:
    parameter: Parameter | ParameterMember | str
    """
    Reference the value of this parameter.

    The reference may be specified as ``str``, which is intended for
    referencing a parameter that is not managed with PyMDB.
    """


@dataclass
class AggregateMemberValue:
    member: str
    """
    Reference a member of the current enclosing aggregate.

    This reference is resolved lexically by Yamcs, starting with the nearest
    aggregate being processed. It can supply an array member's element count
    or a binary member's size in bits.

    Exported as ``AncillaryData name="Yamcs:AggregateMember"`` on the array
    or binary parameter type. The older ``yamcs:aggregateMember`` XML attribute and
    Yamcs's ``XtceStaxReader.isAggregateMemberReference()`` compatibility
    reader are scheduled for deprecation soon. New XML uses ancillary data;
    this Python class remains the supported API and is not being deprecated.
    """


@dataclass
class ArgumentValue:
    argument: Argument | str
    """
    Reference the value of this argument.

    The reference may also be specified as ``str``, representing the
    argument's name.
    """


ArrayLength = int | ParameterValue | AggregateMemberValue | ArgumentValue


class DynamicInteger(ParameterValue):
    """
    DEPRECATED. Use ParameterValue or ArgumentValue instead.
    """

    def __init__(self, *args, **kwargs):
        warnings.warn(
            "Class 'DynamicInteger' is deprecated and will be removed in a"
            "future version. Use 'ParameterValue' or 'ArgumentValue' instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        super().__init__(*args, **kwargs)


class DataType:
    def __init__(
        self,
        short_description: str | None = None,
        long_description: str | None = None,
        extra: Mapping[str, str] | None = None,
        units: str | None = None,
        encoding: Encoding | None = None,
    ) -> None:
        self.short_description: str | None = short_description
        """Oneline description"""

        self.long_description: str | None = long_description
        """Multiline description"""

        self.extra: dict[str, str] = dict(extra or {})
        """Arbitrary information, keyed by name"""

        self.units: str | None = units
        """Engineering units"""

        self.encoding: Encoding | None = encoding
        """
        How this data is sent or received from some non-native, off-platform
        device. (e.g. a spacecraft)
        """


class AbsoluteTimeDataType(DataType):
    def __init__(
        self,
        reference: Epoch
        | CustomEpoch
        | datetime
        | AbsoluteTimeParameter
        | ParameterMember
        | str
        | None = None,
        short_description: str | None = None,
        long_description: str | None = None,
        extra: Mapping[str, str] | None = None,
        units: str | None = None,
        encoding: TimeEncoding | None = None,
    ) -> None:
        DataType.__init__(
            self,
            short_description=short_description,
            long_description=long_description,
            extra=extra,
            units=units,
            encoding=encoding,
        )
        self.reference: (
            Epoch
            | CustomEpoch
            | datetime
            | AbsoluteTimeParameter
            | ParameterMember
            | str
            | None
        ) = reference


class AggregateDataType(DataType):
    def __init__(
        self,
        members: Sequence[Member],
        short_description: str | None = None,
        long_description: str | None = None,
        extra: Mapping[str, str] | None = None,
        units: str | None = None,
        encoding: Encoding | None = None,
    ) -> None:
        DataType.__init__(
            self,
            short_description=short_description,
            long_description=long_description,
            extra=extra,
            units=units,
            encoding=encoding,
        )
        self.members: list[Member] = list(members)

    def find_member(self, name: str) -> Member:
        for member in self.members:
            if member.name == name:
                return member
        raise KeyError(f"Aggregate has no member named '{name}'")


class ArrayDataType(DataType):
    def __init__(
        self,
        data_type: DataType,
        length: ArrayLength,
        short_description: str | None = None,
        long_description: str | None = None,
        extra: Mapping[str, str] | None = None,
        encoding: Encoding | None = None,
    ) -> None:
        DataType.__init__(
            self,
            short_description=short_description,
            long_description=long_description,
            extra=extra,
            encoding=encoding,
        )
        self.data_type: DataType = data_type
        self.length: ArrayLength = length


class BinaryDataType(DataType):
    def __init__(
        self,
        min_length: int | None = None,
        max_length: int | None = None,
        short_description: str | None = None,
        long_description: str | None = None,
        extra: Mapping[str, str] | None = None,
        units: str | None = None,
        encoding: Encoding | None = None,
        *,
        embedded_tc: bool = False,
    ) -> None:
        DataType.__init__(
            self,
            short_description=short_description,
            long_description=long_description,
            extra=extra,
            units=units,
            encoding=encoding,
        )

        self.min_length: int | None = min_length
        """Minimum length in bytes"""

        self.max_length: int | None = max_length
        """Maximum length in bytes"""

        self.embedded_tc: bool = embedded_tc
        """Ask Yamcs to postprocess this command argument as an embedded telecommand."""


class BooleanDataType(DataType):
    def __init__(
        self,
        zero_string_value: str = "False",
        one_string_value: str = "True",
        short_description: str | None = None,
        long_description: str | None = None,
        extra: Mapping[str, str] | None = None,
        units: str | None = None,
        encoding: Encoding | None = None,
    ) -> None:
        DataType.__init__(
            self,
            short_description=short_description,
            long_description=long_description,
            extra=extra,
            units=units,
            encoding=encoding,
        )

        self.zero_string_value: str = zero_string_value
        self.one_string_value: str = one_string_value


class EnumeratedDataType(DataType):
    def __init__(
        self,
        choices: Choices,
        short_description: str | None = None,
        long_description: str | None = None,
        extra: Mapping[str, str] | None = None,
        units: str | None = None,
        encoding: Encoding | None = None,
    ) -> None:
        DataType.__init__(
            self,
            short_description=short_description,
            long_description=long_description,
            extra=extra,
            units=units,
            encoding=encoding,
        )

        self.choices: Choices = choices

    def label_for(self, value: int):
        if isinstance(self.choices, Sequence):
            for choice in self.choices:
                if choice[0] == value:
                    return choice[1]
        else:
            for choice in self.choices:
                if choice.value == value:
                    return choice.name

        raise KeyError(f"No enumeration label for value {value}")


class FloatDataType(DataType):
    def __init__(
        self,
        bits: Literal[32, 64] = 32,
        minimum: float | None = None,
        minimum_inclusive: bool = True,
        maximum: float | None = None,
        maximum_inclusive: bool = True,
        short_description: str | None = None,
        long_description: str | None = None,
        extra: Mapping[str, str] | None = None,
        units: str | None = None,
        encoding: Encoding | None = None,
        calibrator: Calibrator | None = None,
    ) -> None:
        DataType.__init__(
            self,
            short_description=short_description,
            long_description=long_description,
            extra=extra,
            units=units,
            encoding=encoding,
        )

        self.bits: Literal[32, 64] = bits

        self.minimum: float | None = minimum
        """Minimum valid engineering value"""

        self.minimum_inclusive: bool = minimum_inclusive
        """Whether the minimum value itself is valid"""

        self.maximum: float | None = maximum
        """Maximum valid engineering value (inclusive)"""

        self.maximum_inclusive: bool = maximum_inclusive
        """Whether the maximum value itself is valid"""

        self.calibrator: Calibrator | None = calibrator
        """Describes how a raw value is transformed to an engineering value"""


class IntegerDataType(DataType):
    def __init__(
        self,
        signed: bool = True,
        bits: int = 32,
        minimum: int | None = None,
        maximum: int | None = None,
        short_description: str | None = None,
        long_description: str | None = None,
        extra: Mapping[str, str] | None = None,
        units: str | None = None,
        encoding: Encoding | None = None,
        calibrator: Calibrator | None = None,
    ) -> None:
        DataType.__init__(
            self,
            short_description=short_description,
            long_description=long_description,
            extra=extra,
            units=units,
            encoding=encoding,
        )

        self.signed: bool = signed

        self.bits: int = bits

        self.minimum: int | None = minimum
        """Minimum valid engineering value (inclusive)"""

        self.maximum: int | None = maximum
        """Maximum valid engineering value (inclusive)"""

        self.calibrator: Calibrator | None = calibrator
        """Describes how a raw value is transformed to an engineering value"""


class StringDataType(DataType):
    def __init__(
        self,
        min_length: int | None = None,
        max_length: int | None = None,
        short_description: str | None = None,
        long_description: str | None = None,
        extra: Mapping[str, str] | None = None,
        units: str | None = None,
        encoding: Encoding | None = None,
    ) -> None:
        DataType.__init__(
            self,
            short_description=short_description,
            long_description=long_description,
            extra=extra,
            units=units,
            encoding=encoding,
        )

        self.min_length: int | None = min_length
        """Minimum length in characters"""

        self.max_length: int | None = max_length
        """Maximum length in characters"""


class Member(DataType, Generic[InitialValueT]):
    """
    Base class for an aggregate member.

    Implementations are: :class:`AbsoluteTimeMember`,
    :class:`BinaryMember`, :class:`BooleanMember`,
    :class:`EnumeratedMember`, :class:`FloatMember`,
    :class:`IntegerMember` and :class:`StringMember`.

    And complex members :class:`AggregateMember` and
    :class:`ArrayMember`. These do not directly specify an
    encoding, but group together other members.
    """

    def __init__(
        self,
        name: str,
        initial_value: InitialValueT | None = None,
        short_description: str | None = None,
        long_description: str | None = None,
        extra: Mapping[str, str] | None = None,
        units: str | None = None,
        encoding: Encoding | None = None,
    ) -> None:
        DataType.__init__(
            self,
            short_description=short_description,
            long_description=long_description,
            extra=extra,
            units=units,
            encoding=encoding,
        )

        self.name: str = name
        """Member name"""

        self.initial_value: InitialValueT | None = initial_value
        """Initial value"""


class AbsoluteTimeMember(Member[datetime], AbsoluteTimeDataType):
    def __init__(
        self,
        name: str,
        reference: Epoch
        | CustomEpoch
        | datetime
        | AbsoluteTimeParameter
        | ParameterMember
        | str
        | None = None,
        initial_value: Any = None,
        short_description: str | None = None,
        long_description: str | None = None,
        extra: Mapping[str, str] | None = None,
        units: str | None = None,
        encoding: TimeEncoding | None = None,
    ) -> None:
        AbsoluteTimeDataType.__init__(
            self,
            reference=reference,
        )
        Member.__init__(
            self,
            name=name,
            initial_value=initial_value,
            short_description=short_description,
            long_description=long_description,
            extra=extra,
            units=units,
            encoding=encoding,
        )


class AggregateMember(Member[Mapping[str, Any]], AggregateDataType):
    def __init__(
        self,
        name: str,
        members: Sequence[Member],
        initial_value: Mapping[str, Any] | None = None,
        short_description: str | None = None,
        long_description: str | None = None,
        extra: Mapping[str, str] | None = None,
        encoding: Encoding | None = None,
    ) -> None:
        AggregateDataType.__init__(
            self,
            members=members,
        )
        Member.__init__(
            self,
            name=name,
            initial_value=initial_value,
            short_description=short_description,
            long_description=long_description,
            extra=extra,
            encoding=encoding,
        )


class ArrayMember(Member[Sequence[Any]], ArrayDataType):
    def __init__(
        self,
        name: str,
        data_type: DataType,
        length: ArrayLength,
        initial_value: Any = None,
        short_description: str | None = None,
        long_description: str | None = None,
        extra: Mapping[str, str] | None = None,
        encoding: Encoding | None = None,
    ) -> None:
        ArrayDataType.__init__(
            self,
            data_type=data_type,
            length=length,
        )
        Member.__init__(
            self,
            name=name,
            initial_value=initial_value,
            short_description=short_description,
            long_description=long_description,
            extra=extra,
            encoding=encoding,
        )


class BinaryMember(Member[Union[bytes, bytearray, str]], BinaryDataType):
    def __init__(
        self,
        name: str,
        min_length: int | None = None,
        max_length: int | None = None,
        initial_value: bytes | bytearray | str | None = None,
        short_description: str | None = None,
        long_description: str | None = None,
        extra: Mapping[str, str] | None = None,
        units: str | None = None,
        encoding: Encoding | None = None,
        *,
        embedded_tc: bool = False,
    ) -> None:
        BinaryDataType.__init__(
            self,
            min_length=min_length,
            max_length=max_length,
            embedded_tc=embedded_tc,
        )
        Member.__init__(
            self,
            name=name,
            initial_value=initial_value,
            short_description=short_description,
            long_description=long_description,
            extra=extra,
            units=units,
            encoding=encoding,
        )


class BooleanMember(Member[Union[bool, str]], BooleanDataType):
    def __init__(
        self,
        name: str,
        zero_string_value: str = "False",
        one_string_value: str = "True",
        initial_value: bool | str | None = None,
        short_description: str | None = None,
        long_description: str | None = None,
        extra: Mapping[str, str] | None = None,
        units: str | None = None,
        encoding: Encoding | None = None,
    ) -> None:
        BooleanDataType.__init__(
            self,
            zero_string_value=zero_string_value,
            one_string_value=one_string_value,
        )
        Member.__init__(
            self,
            name=name,
            initial_value=initial_value,
            short_description=short_description,
            long_description=long_description,
            extra=extra,
            units=units,
            encoding=encoding,
        )


class EnumeratedMember(Member[Union[str, Enum]], EnumeratedDataType):
    def __init__(
        self,
        name: str,
        choices: Choices,
        initial_value: str | Enum | None = None,
        short_description: str | None = None,
        long_description: str | None = None,
        extra: Mapping[str, str] | None = None,
        units: str | None = None,
        encoding: Encoding | None = None,
    ) -> None:
        EnumeratedDataType.__init__(
            self,
            choices=choices,
        )
        Member.__init__(
            self,
            name=name,
            initial_value=initial_value,
            short_description=short_description,
            long_description=long_description,
            extra=extra,
            units=units,
            encoding=encoding,
        )


class FloatMember(Member[float], FloatDataType):
    def __init__(
        self,
        name: str,
        bits: Literal[32, 64] = 32,
        minimum: float | None = None,
        minimum_inclusive: bool = True,
        maximum: float | None = None,
        maximum_inclusive: bool = True,
        initial_value: float | None = None,
        short_description: str | None = None,
        long_description: str | None = None,
        extra: Mapping[str, str] | None = None,
        units: str | None = None,
        encoding: Encoding | None = None,
        calibrator: Calibrator | None = None,
    ) -> None:
        FloatDataType.__init__(
            self,
            bits=bits,
            minimum=minimum,
            minimum_inclusive=minimum_inclusive,
            maximum=maximum,
            maximum_inclusive=maximum_inclusive,
            calibrator=calibrator,
        )
        Member.__init__(
            self,
            name=name,
            initial_value=initial_value,
            short_description=short_description,
            long_description=long_description,
            extra=extra,
            units=units,
            encoding=encoding,
        )


class IntegerMember(Member[int], IntegerDataType):
    def __init__(
        self,
        name: str,
        signed: bool = True,
        bits: int = 32,
        minimum: int | None = None,
        maximum: int | None = None,
        initial_value: int | None = None,
        short_description: str | None = None,
        long_description: str | None = None,
        extra: Mapping[str, str] | None = None,
        units: str | None = None,
        encoding: Encoding | None = None,
        calibrator: Calibrator | None = None,
    ) -> None:
        IntegerDataType.__init__(
            self,
            signed=signed,
            bits=bits,
            minimum=minimum,
            maximum=maximum,
            calibrator=calibrator,
        )
        Member.__init__(
            self,
            name=name,
            initial_value=initial_value,
            short_description=short_description,
            long_description=long_description,
            extra=extra,
            units=units,
            encoding=encoding,
        )


class StringMember(Member[str], StringDataType):
    def __init__(
        self,
        name: str,
        min_length: int | None = None,
        max_length: int | None = None,
        initial_value: str | None = None,
        short_description: str | None = None,
        long_description: str | None = None,
        extra: Mapping[str, str] | None = None,
        units: str | None = None,
        encoding: Encoding | None = None,
    ) -> None:
        StringDataType.__init__(
            self,
            min_length=min_length,
            max_length=max_length,
        )
        Member.__init__(
            self,
            name=name,
            initial_value=initial_value,
            short_description=short_description,
            long_description=long_description,
            extra=extra,
            units=units,
            encoding=encoding,
        )
