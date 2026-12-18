import json
import warnings

import pytest

import yamcs.pymdb as Y
from yamcs.pymdb import onboard_time, pus

CCSDS_HEADER_BITS = 48
PUS_TM_HEADER_BITS = 56  # secondary header octets before the time field


def _system() -> Y.System:
    return Y.System(
        "Spacecraft",
        extra={"mission_apids": '{"Time": "0", "PUS": "1"}'},
    )


def _header(**kwargs) -> pus.PusHeader:
    cuc = kwargs.pop("cuc", pus.CucTime(epoch=Y.Epoch.UNIX, pfield=46))
    return pus.add_pus_header(_system(), cuc, **kwargs)


def _decoder_config(header: pus.PusHeader) -> dict:
    text = header.onboard_cuctime.encoding.decoder.text
    prefix = "org.yamcs.algo.TimeBinaryDecoder("
    assert text.startswith(prefix)
    return json.loads(text[len(prefix) : -1])


def _member_names(header: pus.PusHeader) -> list[str]:
    absolute_time = header.pus_tm_nontime_container.system.find_parameter(
        "absolute_time"
    )
    names = []
    for member in absolute_time.members:
        names.append(member.name)
    return names


def _time_packet(header: pus.PusHeader) -> Y.Container:
    return header.pus_tm_nontime_container.system.find_container("pus_time_packet")


# Time packet APID


def test_the_time_packet_is_selected_by_the_time_label():
    # APID 0 must be labelled TIME_APID; no other label is looked up.
    system = Y.System(
        "Spacecraft",
        extra={"mission_apids": '{"Time": "0", "PUS": "1"}'},
    )
    pus.add_pus_header(system, pus.CucTime(epoch=Y.Epoch.UNIX, pfield=46))
    assert system.find_container("pus_time_packet").condition.value == pus.TIME_APID
    assert system.find_container("pus_space_packet").condition.value == pus.TIME_APID


@pytest.mark.parametrize(
    "apids",
    [
        # APID 0 under another label: a "Time" condition would never match.
        '{"Clock": "0", "PUS": "1"}',
        # "Time" on another APID: the time packets are on APID 0.
        '{"Time": "5", "PUS": "1"}',
        # No APID 0 at all.
        '{"PUS": "1"}',
        # A second label on APID 0 makes the decoded label ambiguous.
        '{"Time": "0", "Clock": "0", "PUS": "1"}',
    ],
)
def test_apid_0_must_be_labelled_time_and_nothing_else(apids):
    system = Y.System("Spacecraft", extra={"mission_apids": apids})
    with pytest.raises(ValueError, match="APID 0"):
        pus.add_pus_header(system, pus.CucTime(epoch=Y.Epoch.UNIX, pfield=46))
    # The check runs before anything is added to the system.
    with pytest.raises(KeyError):
        system.find_container("ccsds_space_packet")


# Time correlation


def test_cuctime_is_still_importable_from_pus():
    assert pus.CucTime is onboard_time.CucTime
    assert pus.CucTimeCodec is onboard_time.CucTimeCodec


def test_the_header_time_is_decoded_without_a_tco_service():
    header = _header()
    assert _decoder_config(header) == {"type": "CUC", "epoch": "UNIX", "pField": 46}
    assert header.time_codec.tco_service is None
    assert "tcoService" not in header.pus_tm_nontime_container.system.dumps()


def test_the_header_no_longer_takes_a_tco_service():
    with pytest.raises(TypeError):
        _header(tco_service="tco0")


def test_the_header_codec_can_be_reused_with_a_tco_service_for_other_fields():
    header = _header()
    codec = onboard_time.CucTimeCodec(header.cuctime_fields, tco_service="tco0")
    assert codec.decoder_config()["tcoService"] == "tco0"
    assert codec.bits == header.time_codec.bits


def test_a_custom_epoch_reaches_the_header_decoder():
    from datetime import datetime, timezone

    epoch = Y.CustomEpoch(
        datetime(2018, 1, 1, tzinfo=timezone.utc), includes_leap_seconds=False
    )
    header = _header(cuc=pus.CucTime(epoch=epoch, pfield=46))
    config = _decoder_config(header)
    assert config["epoch"] == "CUSTOM"
    assert config["epochUTC"] == "2018-01-01T00:00:00Z"
    assert config["timeIncludesLeapSeconds"] is False
    # The header time carries no XTCE reference, so the export succeeds.
    header.pus_tm_nontime_container.system.dumps()


# P-field placement


def test_an_implicit_pfield_is_not_in_the_packet():
    header = _header()
    assert header.time_codec.explicit_pfield is False
    assert _member_names(header) == ["basic_time", "fractional_time"]
    assert header.onboard_cuctime.encoding.bits == 48
    container = header.pus_tm_nontime_container
    assert container.bits == CCSDS_HEADER_BITS + PUS_TM_HEADER_BITS + 48
    assert container.entries[-1].offset == -48
    assert _time_packet(header).bits == CCSDS_HEADER_BITS + 8 + 48


def test_an_explicit_pfield_precedes_the_time_in_the_packet():
    header = _header(explicit_pfield=True)
    assert header.time_codec.explicit_pfield is True
    assert _member_names(header) == ["pfield", "basic_time", "fractional_time"]
    assert header.onboard_cuctime.encoding.bits == 56
    # The decoder reads the P-field from each packet and checks it.
    assert _decoder_config(header) == {
        "type": "CUC",
        "epoch": "UNIX",
        "expectedPField": 46,
    }
    container = header.pus_tm_nontime_container
    assert container.bits == CCSDS_HEADER_BITS + PUS_TM_HEADER_BITS + 56
    assert container.entries[-1].offset == -56
    time_packet = _time_packet(header)
    assert time_packet.bits == CCSDS_HEADER_BITS + 8 + 56
    assert time_packet.entries[-1].offset == -56


def test_an_explicit_extended_pfield_takes_two_octets():
    cuc = pus.CucTime(epoch=Y.Epoch.GPS, pfield=0xAE, pfield_contd=0x20)
    header = _header(cuc=cuc, explicit_pfield=True)
    assert _member_names(header) == [
        "pfield",
        "pfield_contd",
        "basic_time",
        "fractional_time",
    ]
    assert header.onboard_cuctime.encoding.bits == 16 + 56
    assert _decoder_config(header) == {
        "type": "CUC",
        "epoch": "GPS",
        "expectedPField": 0xAE,
        "expectedPFieldCont": 0x20,
    }


# Spare fields


def _tm_spare_entries(header: pus.PusHeader) -> list:
    spares = []
    for entry in header.pus_tm_nontime_container.entries:
        if entry.parameter.name == "spare_field":
            spares.append(entry)
    return spares


def test_there_is_no_spare_by_default():
    header = _header()
    assert header.tm_spare_bits == 0 and header.tc_spare_bits == 0
    assert _tm_spare_entries(header) == []
    last = header.pus_tc_command.entries[-1]
    assert isinstance(last, Y.ArgumentEntry)
    assert last.argument is header.pus_tc_source_id


def test_tm_and_tc_spares_have_their_own_widths():
    header = _header(tm_spare_bits=16, tc_spare_bits=32)
    assert header.tm_spare_bits == 16 and header.tc_spare_bits == 32

    spares = _tm_spare_entries(header)
    assert len(spares) == 1
    assert spares[0].parameter.encoding.bits == 16
    container = header.pus_tm_nontime_container
    assert container.bits == CCSDS_HEADER_BITS + PUS_TM_HEADER_BITS + 48 + 16

    last = header.pus_tc_command.entries[-1]
    assert isinstance(last, Y.FixedValueEntry)
    assert last.name == "spare_field"
    assert last.bits == 32 and last.binary == bytes(4)


def test_a_tm_spare_without_a_tc_spare():
    header = _header(tm_spare_bits=32)
    assert len(_tm_spare_entries(header)) == 1
    last = header.pus_tc_command.entries[-1]
    assert isinstance(last, Y.ArgumentEntry)


def test_without_a_tc_spare_the_base_command_ends_at_the_source_id():
    header = _header(tm_spare_bits=32, tc_spare_bits=0)
    assert header.tc_spare_bits == 0
    entries = header.pus_tc_command.entries
    last = entries[-1]
    assert isinstance(last, Y.ArgumentEntry)
    assert last.argument is header.pus_tc_source_id
    for entry in entries:
        assert getattr(entry, "name", None) != "spare_field"
    # The TM spare is unaffected.
    assert len(_tm_spare_entries(header)) == 1


def test_a_command_can_place_the_tc_spare_itself():
    # A generator that tailors the spare per command passes tc_spare_bits=0
    # and writes the spare as each command's first entries.
    spare_bits = 32
    header = _header(tc_spare_bits=0)
    system = header.pus_tm_nontime_container.system
    command = Y.Command(
        system=system,
        name="ping",
        base=header.pus_tc_command,
        assignments={
            header.pus_tc_service_type.name: 17,
            header.pus_tc_subservice_type.name: 1,
        },
        entries=[
            Y.FixedValueEntry(
                name="spare",
                binary=bytes(spare_bits // 8),
                bits=spare_bits,
            )
        ],
    )
    assert command.entries[0].bits == 32
    system.dumps()


def test_spare_field_size_still_sets_both_spares():
    with pytest.warns(DeprecationWarning):
        header = _header(spare_field_size=32)
    assert header.tm_spare_bits == 32 and header.tc_spare_bits == 32
    with pytest.warns(DeprecationWarning):
        assert header.spare_field_size == 32


def test_spare_field_size_cannot_be_combined_with_the_new_widths():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        with pytest.raises(ValueError):
            _header(spare_field_size=32, tc_spare_bits=16)


def test_spare_field_size_is_ambiguous_when_the_widths_differ():
    header = _header(tm_spare_bits=16, tc_spare_bits=32)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        with pytest.raises(AttributeError):
            header.spare_field_size


@pytest.mark.parametrize("bits", [-8, 12])
def test_spare_widths_must_be_whole_octets(bits):
    with pytest.raises(ValueError):
        _header(tm_spare_bits=bits)
    with pytest.raises(ValueError):
        _header(tc_spare_bits=bits)


def test_spare_widths_must_be_integers():
    with pytest.raises(TypeError):
        _header(tm_spare_bits=True)
    with pytest.raises(TypeError):
        _header(tc_spare_bits="8")
