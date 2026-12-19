"""
PUS telemetry and telecommand secondary headers (ECSS-E-ST-70-41C clause 7.4).
"""

from __future__ import annotations

import json
import warnings
from typing import NamedTuple

from yamcs.pymdb.commands import (
    ArgumentEntry,
    Command,
    FixedValueEntry,
    IntegerArgument,
    AggregateArgument,
)
from yamcs.pymdb.containers import Container, ParameterEntry
from yamcs.pymdb.datatypes import IntegerMember, BooleanMember
from yamcs.pymdb.encodings import (
    uint1_t,
    uint16_t,
    uint4_t,
    uint8_t,
    IntegerEncoding,
    BinaryEncoding,
)
from yamcs.pymdb.expressions import (
    AndExpression,
    ParameterMember,
    EqExpression,
    ArgumentMember,
)
from yamcs.pymdb.onboard_time import CucTime, CucTimeCodec
from yamcs.pymdb.parameters import (
    AggregateParameter,
    IntegerParameter,
    AbsoluteTimeParameter,
    BinaryParameter,
)
from yamcs.pymdb.systems import System

from .ccsds import CcsdsHeader, add_ccsds_header

__all__ = [
    "CucTime",
    "CucTimeCodec",
    "PUS_SECONDARY_HEADER_SIZE",
    "PusHeader",
    "TIME_APID",
    "add_pus_header",
]

TIME_APID = "Time"

# Octets of the TM packet secondary header before the time field: PUS version
# and time reference status, message type ID, message type counter and
# destination ID (ECSS-E-ST-70-41C clause 7.4.3.1b, Figure 7-7).
PUS_SECONDARY_HEADER_SIZE = 7


class PusHeader(NamedTuple):
    ccsds_header: CcsdsHeader
    onboard_cuctime: AbsoluteTimeParameter

    pus_tm_service_type: ParameterMember
    pus_tm_subservice_type: ParameterMember
    pus_tm_destination_id: IntegerParameter
    pus_tm_nontime_container: Container

    pus_tc_acceptance_flag: ArgumentMember
    pus_tc_start_exec_flag: ArgumentMember
    pus_tc_progress_exec_flag: ArgumentMember
    pus_tc_completion_flag: ArgumentMember
    pus_tc_service_type: IntegerArgument
    pus_tc_subservice_type: IntegerArgument
    pus_tc_source_id: IntegerArgument
    pus_tc_command: Command

    cuctime_fields: CucTime
    """CUC layout and epoch of the packet time."""

    time_codec: CucTimeCodec
    """Codec of the packet time field. It has no time correlation service."""

    tm_spare_bits: int = 0
    """Width of the TM secondary header spare field."""

    tc_spare_bits: int = 0
    """Width of the TC secondary header spare field."""

    @property
    def spare_field_size(self) -> int:
        """
        Deprecated: use ``tm_spare_bits`` and ``tc_spare_bits``. Available only
        while both have the same width.
        """
        warnings.warn(
            "PusHeader.spare_field_size is deprecated. Use tm_spare_bits and "
            "tc_spare_bits instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        if self.tm_spare_bits != self.tc_spare_bits:
            raise AttributeError(
                "The TM and TC spare fields differ in width: use tm_spare_bits "
                "and tc_spare_bits"
            )
        return self.tm_spare_bits


def _check_spare_bits(name: str, value: int) -> None:
    # The spare field is a fixed-size bit-string whose presence and size are
    # declared per application process (ECSS-E-ST-70-41C clauses 7.4.3.1l
    # and 7.4.4.1g). Here it is restricted to whole octets.
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer number of bits")
    if value < 0 or value % 8:
        raise ValueError(f"{name} must be a non-negative multiple of 8 bits")


def _check_time_apid(system: System) -> None:
    # The time packet container is selected by the APID label TIME_APID,
    # which must name APID 0. Yamcs does not check a comparison value against
    # the APID enumeration, so any other mapping would give a time packet
    # container that never matches, and time packets would not be decoded.
    apids = json.loads(system.extra.get("mission_apids"))
    labels_on_apid_0 = []
    for label, apid in apids.items():
        if int(apid) == 0:
            labels_on_apid_0.append(label)
    if labels_on_apid_0 != [TIME_APID]:
        raise ValueError(
            f'mission_apids must map the label "{TIME_APID}" (pus.TIME_APID) to '
            f"APID 0, and no other label; APID 0 has the labels {labels_on_apid_0}"
        )


def add_pus_header(
    system: System,
    cuctime_fields: CucTime,
    *,
    explicit_pfield: bool = False,
    tm_spare_bits: int = 0,
    tc_spare_bits: int = 0,
    spare_field_size: int | None = None,
) -> PusHeader:
    """
    Add the PUS telemetry and telecommand secondary headers to a system.

    The system's ``mission_apids`` must map the label ``TIME_APID`` to APID
    0, the APID of the spacecraft time packets, and no other label to APID
    0. Otherwise ``ValueError`` is raised.

    The containers follow the secondary header flag of the CCSDS primary
    header (ECSS-E-ST-70-41C clause 7.4.3.1a). ``pus_time_packet`` matches a
    packet on APID 0 without a secondary header. ``pus_space_packet`` matches
    a packet with a secondary header, on any APID. A packet without a
    secondary header on another APID matches neither.

    :param cuctime_fields:
        CUC layout and epoch of the packet time. The header decodes it
        without a time correlation service.
    :param explicit_pfield:
        ``True`` if the P-field precedes the packet time in the packet, both
        in the TM secondary header and in the spacecraft time packets.
    :param tm_spare_bits:
        Width of the spare field after the time in the TM secondary header.
    :param tc_spare_bits:
        Width of the spare field after the source ID in the TC secondary
        header. The base command fills it with zero bits. A generator that
        places the spare itself, for example as arguments in some commands
        and zero bits in the others, passes ``0`` and adds the spare as the
        first entries of each command. ``PusHeader.tc_spare_bits`` is then
        ``0``: the generator keeps the mission's TC spare width itself.
    :param spare_field_size:
        Deprecated. Sets both ``tm_spare_bits`` and ``tc_spare_bits``.
    """
    if spare_field_size is not None:
        warnings.warn(
            "spare_field_size is deprecated. Use tm_spare_bits and "
            "tc_spare_bits instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        if tm_spare_bits or tc_spare_bits:
            raise ValueError(
                "spare_field_size cannot be combined with tm_spare_bits or "
                "tc_spare_bits"
            )
        tm_spare_bits = spare_field_size
        tc_spare_bits = spare_field_size

    _check_spare_bits("tm_spare_bits", tm_spare_bits)
    _check_spare_bits("tc_spare_bits", tc_spare_bits)
    _check_time_apid(system)

    # The packet time is an absolute time (ECSS-E-ST-70-41C clause 7.3.10).
    # Its P-field is implicit or explicit (Table 7-10, PFC 0 or 3 to 46), as
    # declared for the mission (clauses 7.4.3.1j and 6.9.4.2b).
    time_codec = CucTimeCodec(cuctime_fields, explicit_pfield=explicit_pfield)
    basic_bytes, fractional_bytes = cuctime_fields.byte_sizes
    time_bits = time_codec.bits

    ccsds_header: CcsdsHeader = add_ccsds_header(system)
    ccsds_header_bits = ccsds_header.tm_container.bits
    assert ccsds_header_bits is not None

    pus_tm_version = IntegerParameter(
        system=system,
        name="pus_version",
        signed=False,
        encoding=uint4_t,
    )
    pus_spacecraft_time_reference_status_member = IntegerParameter(
        system=system,
        name="pus_spacecraft_time_reference_status",
        signed=False,
        encoding=uint4_t,
    )

    pus_service_type_member = IntegerMember(
        name="pus_service_type", signed=False, encoding=uint8_t
    )
    pus_subservice_type_member = IntegerMember(
        name="pus_subservice_type", signed=False, encoding=uint8_t
    )
    pus_tm_message_type = AggregateParameter(
        system=system,
        name="pus_message_type",
        members=[pus_service_type_member, pus_subservice_type_member],
    )

    pus_message_type_counter = IntegerParameter(
        system=system, name="pus_message_type_counter", signed=False, encoding=uint16_t
    )
    pus_tm_destination_id = IntegerParameter(
        system=system, name="pus_destination_id", signed=False, encoding=uint16_t
    )

    rate_exponent = IntegerParameter(
        system=system,
        name="rate_exponent",
        signed=False,
        encoding=IntegerEncoding(bits=8),
    )

    # Raw view of the time field, overlaid by the decoded onboard_cuctime.
    time_members = []
    if explicit_pfield:
        time_members.append(
            IntegerMember(name="pfield", signed=False, encoding=uint8_t)
        )
        if cuctime_fields.pfield_contd is not None:
            time_members.append(
                IntegerMember(name="pfield_contd", signed=False, encoding=uint8_t)
            )
    time_members.append(
        IntegerMember(
            name="basic_time",
            signed=False,
            encoding=IntegerEncoding(bits=8 * basic_bytes),
        )
    )
    if fractional_bytes:
        time_members.append(
            IntegerMember(
                name="fractional_time",
                signed=False,
                encoding=IntegerEncoding(bits=8 * fractional_bytes),
            )
        )
    absolute_time = AggregateParameter(
        system=system,
        name="absolute_time",
        members=time_members,
    )
    onboard_cuctime = AbsoluteTimeParameter(
        system=system,
        name="onboard_cuctime",
        encoding=time_codec.parameter_encoding(),
    )

    # Spacecraft time packets have no secondary header (clause 7.4.3.1a). They
    # carry the rate exponential value and the spacecraft time (clause
    # 8.9.2.2, Figure 8-89).
    #
    # A packet is a time packet when it is on APID 0 and its secondary header
    # flag is clear. Every other TM packet has a secondary header (clause
    # 7.4.3.1a). The Yamcs PusPacketPreprocessor applies the same rule: a
    # packet without a secondary header is a time packet on APID 0 and is
    # dropped on any other APID. The conditions below apply the rule in the
    # MDB too, so links with another preprocessor decode the same way.
    secondary_header = ccsds_header.tm_secondary_header
    Container(
        system=system,
        name="pus_time_packet",
        abstract=False,
        base=ccsds_header.tm_container,
        bits=ccsds_header_bits + rate_exponent.encoding.bits + time_bits,
        entries=[
            ParameterEntry(rate_exponent),
            ParameterEntry(absolute_time),
            ParameterEntry(onboard_cuctime, offset=-time_bits),
        ],
        condition=AndExpression(
            EqExpression(ref=ccsds_header.tm_apid, value=TIME_APID),
            EqExpression(ref=secondary_header, value="NotPresent"),
        ),
    )

    tm_spare_entries = []
    if tm_spare_bits:
        spare_field = BinaryParameter(
            system=system,
            name="spare_field",
            encoding=BinaryEncoding(bits=tm_spare_bits),
        )
        tm_spare_entries.append(ParameterEntry(spare_field))

    # TM packet secondary header (clause 7.4.3.1b, Figure 7-7). The container
    # admits only packets with the secondary header flag set, on any APID.
    # Packets without a secondary header stay out of the PUS tree: time
    # packets, idle packets, and other non-PUS packets such as CFDP PDUs sent
    # in space packets without a secondary header.
    pus_tm_nontime_container = Container(
        system=system,
        name="pus_space_packet",
        abstract=True,
        base=ccsds_header.tm_container,
        bits=(
            ccsds_header_bits
            + PUS_SECONDARY_HEADER_SIZE * 8
            + time_bits
            + tm_spare_bits
        ),
        entries=[
            ParameterEntry(pus_tm_version),
            ParameterEntry(pus_spacecraft_time_reference_status_member),
            ParameterEntry(pus_tm_message_type),
            ParameterEntry(pus_message_type_counter),
            ParameterEntry(pus_tm_destination_id),
            ParameterEntry(absolute_time),
            ParameterEntry(onboard_cuctime, offset=-time_bits),
            *tm_spare_entries,
        ],
        condition=EqExpression(ref=secondary_header, value="Present"),
    )

    pus_tm_service_type = ParameterMember(
        pus_tm_message_type,
        path=pus_service_type_member,
    )
    pus_tm_subservice_type = ParameterMember(
        pus_tm_message_type,
        path=pus_subservice_type_member,
    )

    acceptance_flag = BooleanMember(
        name="pus_acceptance_flag",
        encoding=uint1_t,
        zero_string_value="NotPresent",
        one_string_value="Present",
        initial_value="Present",
    )
    start_exec_flag = BooleanMember(
        name="pus_start_exec_flag",
        encoding=uint1_t,
        zero_string_value="NotPresent",
        one_string_value="Present",
        initial_value="NotPresent",
    )
    progress_exec_flag = BooleanMember(
        name="pus_progress_exec_flag",
        encoding=uint1_t,
        zero_string_value="NotPresent",
        one_string_value="Present",
        initial_value="NotPresent",
    )
    completion_flag = BooleanMember(
        name="pus_completion_flag",
        encoding=uint1_t,
        zero_string_value="NotPresent",
        one_string_value="Present",
        initial_value="Present",
    )
    pus_tc_acknowlegement_flags = AggregateArgument(
        name="pus_tc_acknowledgement_flags",
        members=[completion_flag, progress_exec_flag, start_exec_flag, acceptance_flag],
    )
    pus_tc_service_type = IntegerArgument(
        name="pus_service_type", signed=False, encoding=uint8_t
    )
    pus_tc_subservice_type = IntegerArgument(
        name="pus_subservice_type", signed=False, encoding=uint8_t
    )
    pus_tc_source_id = IntegerArgument(
        name="pus_source_id", signed=False, encoding=uint16_t, default=0
    )

    tc_spare_entries = []
    if tc_spare_bits:
        tc_spare_entries.append(
            FixedValueEntry(
                name="spare_field",
                binary=bytes(tc_spare_bits // 8),
                bits=tc_spare_bits,
            )
        )

    # TC packet secondary header (clause 7.4.4.1b, Figure 7-9).
    pus_tc_command = Command(
        system=system,
        name="pus_space_packet",
        abstract=True,
        base=ccsds_header.tc_command,
        assignments={ccsds_header.tc_secondary_header.name: "Present"},
        arguments=[
            pus_tc_acknowlegement_flags,
            pus_tc_service_type,
            pus_tc_subservice_type,
            pus_tc_source_id,
        ],
        entries=[
            FixedValueEntry(name="pus_tc_version", binary="02", bits=4),
            ArgumentEntry(pus_tc_acknowlegement_flags),
            ArgumentEntry(pus_tc_service_type),
            ArgumentEntry(pus_tc_subservice_type),
            ArgumentEntry(pus_tc_source_id),
            *tc_spare_entries,
        ],
    )

    pus_tc_acceptance_flag = ArgumentMember(
        pus_tc_acknowlegement_flags, acceptance_flag
    )
    pus_tc_start_exec_flag = ArgumentMember(
        pus_tc_acknowlegement_flags, start_exec_flag
    )
    pus_tc_progress_exec_flag = ArgumentMember(
        pus_tc_acknowlegement_flags, progress_exec_flag
    )
    pus_tc_completion_flag = ArgumentMember(
        pus_tc_acknowlegement_flags, completion_flag
    )

    return PusHeader(
        ccsds_header,
        onboard_cuctime,
        pus_tm_service_type,
        pus_tm_subservice_type,
        pus_tm_destination_id,
        pus_tm_nontime_container,
        pus_tc_acceptance_flag,
        pus_tc_start_exec_flag,
        pus_tc_progress_exec_flag,
        pus_tc_completion_flag,
        pus_tc_service_type,
        pus_tc_subservice_type,
        pus_tc_source_id,
        pus_tc_command,
        cuctime_fields=cuctime_fields,
        time_codec=time_codec,
        tm_spare_bits=tm_spare_bits,
        tc_spare_bits=tc_spare_bits,
    )
