import json
from datetime import datetime, timedelta, timezone
from xml.etree import ElementTree as ET

import pytest

import yamcs.pymdb as Y
from yamcs.pymdb.onboard_time import CucTime, CucTimeCodec


def _config(algorithm: Y.UnnamedAlgorithm, java_class: str) -> dict:
    prefix = f"org.yamcs.algo.{java_class}("
    assert algorithm.text.startswith(prefix) and algorithm.text.endswith(")")
    return json.loads(algorithm.text[len(prefix) : -1])


def _find_type(root: ET.Element, tag: str, name: str) -> ET.Element:
    namespace = root.tag[1 : root.tag.index("}")]
    for element in root.iter(f"{{{namespace}}}{tag}"):
        if element.attrib.get("name") == name:
            return element
    raise AssertionError(f"No {tag} named {name}")


def _child_text(element: ET.Element, path: str) -> str:
    namespace = element.tag[1 : element.tag.index("}")]
    parts = []
    for part in path.split("/"):
        parts.append(f"{{{namespace}}}{part}")
    found = element.find("/".join(parts))
    assert found is not None, path
    return found.text.strip()


# Time codec: decoder and encoder configurations


def test_an_implicit_pfield_is_given_to_the_decoder_and_not_transmitted():
    codec = CucTimeCodec(CucTime(epoch=Y.Epoch.UNIX, pfield=46))
    assert codec.decoder_config() == {"type": "CUC", "epoch": "UNIX", "pField": 46}
    assert codec.pfield_bits == 0
    assert codec.bits == 48
    assert codec.decoder().text == (
        'org.yamcs.algo.TimeBinaryDecoder({"type": "CUC", "epoch": "UNIX", '
        '"pField": 46})'
    )


def test_an_explicit_pfield_is_read_from_the_packet_and_checked():
    codec = CucTimeCodec(CucTime(epoch=Y.Epoch.UNIX, pfield=46), explicit_pfield=True)
    config = codec.decoder_config()
    # Without pField the Yamcs decoder reads the P-field octet from the packet.
    # With expectedPField it rejects a packet whose P-field differs.
    assert config == {"type": "CUC", "epoch": "UNIX", "expectedPField": 46}
    assert "implicitPField" not in config
    assert codec.pfield_bits == 8
    assert codec.bits == 56
    assert codec.decoder().text == (
        'org.yamcs.algo.TimeBinaryDecoder({"type": "CUC", "epoch": "UNIX", '
        '"expectedPField": 46})'
    )


def test_an_implicit_pfield_is_not_checked():
    config = CucTimeCodec(CucTime(epoch=Y.Epoch.UNIX, pfield=46)).decoder_config()
    assert "expectedPField" not in config
    assert "expectedPFieldCont" not in config


def test_an_extended_pfield_adds_its_second_octet():
    cuc = CucTime(epoch=Y.Epoch.GPS, pfield=0xAE, pfield_contd=0x20)
    assert cuc.pfield_bits == 16
    implicit = CucTimeCodec(cuc)
    explicit = CucTimeCodec(cuc, explicit_pfield=True)
    assert implicit.decoder_config()["pFieldCont"] == 0x20
    assert "expectedPFieldCont" not in implicit.decoder_config()
    assert implicit.bits == 56
    assert explicit.decoder_config() == {
        "type": "CUC",
        "epoch": "GPS",
        "expectedPField": 0xAE,
        "expectedPFieldCont": 0x20,
    }
    assert explicit.bits == 72


def test_the_expected_pfield_is_written_with_a_tco_service():
    codec = CucTimeCodec(
        CucTime(epoch=Y.Epoch.UNIX, pfield=46),
        explicit_pfield=True,
        tco_service="tco0",
    )
    config = _config(codec.decoder(), "TimeBinaryDecoder")
    assert config["expectedPField"] == 46
    assert config["tcoService"] == "tco0"
    assert "expectedPField" not in codec.encoder_config()


def test_the_encoder_always_knows_the_layout_and_where_the_pfield_goes():
    cuc = CucTime(epoch=Y.Epoch.TAI, pfield=0xAE, pfield_contd=0x20)
    implicit = CucTimeCodec(cuc).encoder_config()
    explicit = CucTimeCodec(cuc, explicit_pfield=True).encoder_config()
    assert implicit == {
        "type": "CUC",
        "epoch": "TAI",
        "pField": 0xAE,
        "pFieldCont": 0x20,
        "implicitPField": True,
    }
    assert explicit["implicitPField"] is False
    assert explicit["pField"] == 0xAE and explicit["pFieldCont"] == 0x20


def test_without_a_tco_service_no_service_is_configured():
    codec = CucTimeCodec(CucTime(epoch=Y.Epoch.UNIX, pfield=46))
    assert codec.tco_service is None
    assert "tcoService" not in codec.decoder_config()
    assert "tcoService" not in codec.encoder_config()


def test_a_tco_service_reaches_the_decoder_and_the_encoder():
    codec = CucTimeCodec(CucTime(epoch=Y.Epoch.UNIX, pfield=46), tco_service=" tco0 ")
    assert codec.tco_service == "tco0"
    assert codec.decoder_config()["tcoService"] == "tco0"
    assert codec.encoder_config()["tcoService"] == "tco0"
    assert _config(codec.decoder(), "TimeBinaryDecoder")["tcoService"] == "tco0"
    assert _config(codec.encoder(), "TimeBinaryEncoder")["tcoService"] == "tco0"


def test_a_blank_tco_service_means_none_and_a_non_string_is_refused():
    cuc = CucTime(epoch=Y.Epoch.UNIX, pfield=46)
    assert CucTimeCodec(cuc, tco_service="   ").tco_service is None
    with pytest.raises(TypeError):
        CucTimeCodec(cuc, tco_service=0)


def test_the_codec_refuses_an_unknown_epoch_or_layout():
    with pytest.raises(TypeError):
        CucTimeCodec(CucTime(epoch="UNIX", pfield=46))
    with pytest.raises(ValueError):
        CucTimeCodec(CucTime(epoch=Y.Epoch.UNIX, pfield=0xAE))
    with pytest.raises(TypeError):
        CucTimeCodec(CucTime(epoch=Y.Epoch.UNIX, pfield=46), explicit_pfield=1)


def test_parameter_and_argument_encodings_reach_the_xtce():
    codec = CucTimeCodec(
        CucTime(epoch=Y.Epoch.UNIX, pfield=46),
        explicit_pfield=True,
        tco_service="tco0",
    )
    system = Y.System("Spacecraft")
    Y.AbsoluteTimeParameter(
        system=system, name="obt", encoding=codec.parameter_encoding()
    )
    Y.Command(
        system=system,
        name="set_time",
        arguments=[
            Y.AbsoluteTimeArgument(name="when", encoding=codec.argument_encoding())
        ],
    )
    root = ET.fromstring(system.dumps())

    parameter_type = _find_type(root, "AbsoluteTimeParameterType", "obt")
    path = "Encoding/BinaryDataEncoding/"
    assert _child_text(parameter_type, path + "SizeInBits/FixedValue") == "56"
    decoder_text = _child_text(
        parameter_type, path + "FromBinaryTransformAlgorithm/AlgorithmText"
    )
    assert decoder_text.startswith("org.yamcs.algo.TimeBinaryDecoder(")
    assert json.loads(decoder_text[len("org.yamcs.algo.TimeBinaryDecoder(") : -1]) == {
        "type": "CUC",
        "epoch": "UNIX",
        "expectedPField": 46,
        "tcoService": "tco0",
    }

    argument_type = _find_type(root, "AbsoluteTimeArgumentType", "set_time__when")
    assert _child_text(argument_type, path + "SizeInBits/FixedValue") == "56"
    encoder_text = _child_text(
        argument_type, path + "ToBinaryTransformAlgorithm/AlgorithmText"
    )
    assert encoder_text.startswith("org.yamcs.algo.TimeBinaryEncoder(")
    encoder_config = json.loads(
        encoder_text[len("org.yamcs.algo.TimeBinaryEncoder(") : -1]
    )
    assert encoder_config["implicitPField"] is False
    assert encoder_config["tcoService"] == "tco0"
    # The codec converts to and from Yamcs time: no XTCE reference time.
    namespace = root.tag[1 : root.tag.index("}")]
    assert parameter_type.find(f"{{{namespace}}}ReferenceTime") is None
    assert argument_type.find(f"{{{namespace}}}ReferenceTime") is None


# Custom epoch


def test_a_custom_epoch_reaches_the_decoder_and_encoder_configuration():
    epoch = Y.CustomEpoch(
        datetime(2020, 1, 1, tzinfo=timezone.utc), includes_leap_seconds=False
    )
    codec = CucTimeCodec(CucTime(epoch=epoch, pfield=46))
    expected = {
        "epoch": "CUSTOM",
        "epochUTC": "2020-01-01T00:00:00Z",
        "timeIncludesLeapSeconds": False,
    }
    for config in (codec.decoder_config(), codec.encoder_config()):
        for key, value in expected.items():
            assert config[key] == value
    assert _config(codec.decoder(), "TimeBinaryDecoder")["epoch"] == "CUSTOM"


def test_a_custom_epoch_includes_leap_seconds_by_default():
    epoch = Y.CustomEpoch(datetime(2000, 1, 1, 12))
    assert epoch.includes_leap_seconds is True
    config = CucTimeCodec(CucTime(epoch=epoch, pfield=46)).decoder_config()
    assert config["timeIncludesLeapSeconds"] is True
    assert config["epochUTC"] == "2000-01-01T12:00:00Z"


def test_a_custom_epoch_is_written_in_utc_to_the_millisecond():
    naive = Y.CustomEpoch(datetime(2010, 1, 1, 12, 0, 0, 250000))
    assert naive.utc_text == "2010-01-01T12:00:00.250Z"
    plus_two = timezone(timedelta(hours=2))
    aware = Y.CustomEpoch(datetime(2010, 1, 1, 2, 0, tzinfo=plus_two))
    assert aware.utc_text == "2010-01-01T00:00:00Z"


def test_a_custom_epoch_refuses_what_yamcs_cannot_read():
    with pytest.raises(ValueError):
        Y.CustomEpoch(datetime(2010, 1, 1, 0, 0, 0, 1500))
    with pytest.raises(TypeError):
        Y.CustomEpoch("2010-01-01T00:00:00Z")
    with pytest.raises(TypeError):
        Y.CustomEpoch(datetime(2010, 1, 1), includes_leap_seconds="no")


@pytest.mark.parametrize("xtce_format", ["xtce-1.2", "xtce-1.3"])
def test_a_custom_epoch_is_an_xtce_reference_time(xtce_format):
    epoch = Y.CustomEpoch(datetime(2010, 1, 1, 12, 0, 0, 250000, tzinfo=timezone.utc))
    system = Y.System("Spacecraft")
    Y.AbsoluteTimeParameter(
        system=system,
        name="obt",
        reference=epoch,
        encoding=Y.IntegerTimeEncoding(bits=32, scale=0.001),
    )
    Y.Command(
        system=system,
        name="set_time",
        arguments=[
            Y.AbsoluteTimeArgument(
                name="when",
                reference=epoch,
                encoding=Y.IntegerTimeEncoding(bits=32),
            )
        ],
    )
    root = ET.fromstring(system.dumps(format=xtce_format))
    for tag, name in (
        ("AbsoluteTimeParameterType", "obt"),
        ("AbsoluteTimeArgumentType", "set_time__when"),
    ):
        element = _find_type(root, tag, name)
        assert _child_text(element, "ReferenceTime/Epoch") == "2010-01-01T12:00:00.250Z"


def test_a_custom_epoch_without_leap_seconds_cannot_be_an_xtce_reference_time():
    system = Y.System("Spacecraft")
    Y.AbsoluteTimeParameter(
        system=system,
        name="obt",
        reference=Y.CustomEpoch(datetime(2010, 1, 1), includes_leap_seconds=False),
        encoding=Y.IntegerTimeEncoding(bits=32),
    )
    with pytest.raises(Y.ExportError):
        system.dumps()


def test_standard_epochs_are_unchanged():
    system = Y.System("Spacecraft")
    Y.AbsoluteTimeParameter(
        system=system,
        name="obt",
        reference=Y.Epoch.GPS,
        encoding=Y.IntegerTimeEncoding(bits=32),
    )
    root = ET.fromstring(system.dumps())
    element = _find_type(root, "AbsoluteTimeParameterType", "obt")
    assert _child_text(element, "ReferenceTime/Epoch") == "GPS"
    config = CucTimeCodec(CucTime(epoch=Y.Epoch.J2000, pfield=46)).decoder_config()
    assert config["epoch"] == "J2000"
    assert "epochUTC" not in config and "timeIncludesLeapSeconds" not in config
