"""
On-board time codecs.

Builds the binary encodings Yamcs uses for on-board times in the CCSDS
Unsegmented time Code (CUC, CCSDS 301.0-B-4 section 3.2). A codec combines:

* the CUC layout and epoch (:class:`CucTime`);
* whether the P-field is carried in the packet (explicit) or only agreed
  in advance (implicit), as ECSS-E-ST-70-41C clause 7.3.10 Table 7-10 allows
  (PFC 0: explicit; PFC 3 to 46: implicit);
* optionally, the name of a Yamcs time correlation service that converts the
  on-board count instead of the epoch.

Telemetry fields decode with ``org.yamcs.algo.TimeBinaryDecoder`` and
telecommand arguments encode with ``org.yamcs.algo.TimeBinaryEncoder``. The
configuration keys written here are the ones those classes read. With an
explicit P-field, the decoder checks the P-field of each packet against the
declared one (``expectedPField``, ``expectedPFieldCont``).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, NamedTuple

from yamcs.pymdb.algorithms import UnnamedJavaAlgorithm
from yamcs.pymdb.datatypes import CustomEpoch, Epoch
from yamcs.pymdb.encodings import BinaryTimeEncoding

TIME_DECODER_CLASS = "org.yamcs.algo.TimeBinaryDecoder"
TIME_ENCODER_CLASS = "org.yamcs.algo.TimeBinaryEncoder"


class CucTime(NamedTuple):
    """
    Layout and epoch of a CUC time value (CCSDS 301.0-B-4 section 3.2).

    ``pfield`` is the first P-field octet. When its extension bit (bit 7) is
    set, ``pfield_contd`` is the second octet. The P-field gives the number
    of basic (coarse) and fractional (fine) time octets.
    """

    epoch: Epoch | CustomEpoch
    pfield: int
    pfield_contd: int | None = None

    @property
    def byte_sizes(self) -> tuple[int, int]:
        """Basic and fractional octet counts given by the P-field."""
        if (
            isinstance(self.pfield, bool)
            or not isinstance(self.pfield, int)
            or not 0 <= self.pfield <= 0xFF
        ):
            raise ValueError("pfield must be an integer between 0 and 255")

        basic_bytes = 1 + ((self.pfield >> 2) & 0x03)
        fractional_bytes = self.pfield & 0x03
        if self.pfield & 0x80:
            if (
                isinstance(self.pfield_contd, bool)
                or not isinstance(self.pfield_contd, int)
                or not 0 <= self.pfield_contd <= 0x7F
            ):
                raise ValueError(
                    "An extended pfield requires pfield_contd between 0 and 127"
                )
            if self.pfield_contd & 0x03:
                raise ValueError(
                    "The reserved low two bits of pfield_contd must be zero"
                )
            basic_bytes += (self.pfield_contd >> 5) & 0x03
            fractional_bytes += (self.pfield_contd >> 2) & 0x07
        elif self.pfield_contd is not None:
            raise ValueError("pfield_contd requires the pfield extension bit")

        if (
            basic_bytes > 6
            or fractional_bytes > 3
            or basic_bytes + fractional_bytes > 8
        ):
            raise ValueError(
                "CUC layout exceeds current Yamcs codec support: maximum 6 basic "
                "bytes, 3 fractional bytes and 8 total bytes"
            )
        return basic_bytes, fractional_bytes

    @property
    def bits(self) -> int:
        """Bits of the time value (T-field), without the P-field."""
        basic_bytes, fractional_bytes = self.byte_sizes
        return 8 * (basic_bytes + fractional_bytes)

    @property
    def pfield_bits(self) -> int:
        """Bits of the P-field: 8, or 16 with the extension octet."""
        self.byte_sizes  # validates the P-field
        if self.pfield & 0x80:
            return 16
        return 8


def _check_epoch(epoch: Any) -> None:
    if not isinstance(epoch, (Epoch, CustomEpoch)):
        raise TypeError("CucTime.epoch must be an Epoch or a CustomEpoch")


def _epoch_config(epoch: Epoch | CustomEpoch) -> dict[str, Any]:
    if isinstance(epoch, CustomEpoch):
        return {
            "epoch": "CUSTOM",
            "epochUTC": epoch.utc_text,
            "timeIncludesLeapSeconds": epoch.includes_leap_seconds,
        }
    return {"epoch": epoch.name}


@dataclass(frozen=True)
class CucTimeCodec:
    """
    How one CUC time field is carried in packets and converted by Yamcs.

    Build one per kind of time field, then ask it for the encoding of a
    telemetry parameter (:meth:`parameter_encoding`) or a telecommand
    argument (:meth:`argument_encoding`). Leave the field without a
    ``reference``: the codec converts to and from Yamcs time itself.
    """

    cuc: CucTime
    """Layout and epoch of the time value."""

    explicit_pfield: bool = False
    """
    ``True`` if the P-field octet(s) precede the time value in the packet.
    ``False`` (the default) if the P-field is implicit and not transmitted.
    """

    tco_service: str | None = None
    """
    Name of a Yamcs time correlation service. When set, Yamcs converts the
    raw on-board count with that service instead of the epoch. A blank name
    means no service.
    """

    def __post_init__(self) -> None:
        if not isinstance(self.cuc, CucTime):
            raise TypeError("CucTimeCodec.cuc must be a CucTime")
        _check_epoch(self.cuc.epoch)
        self.cuc.byte_sizes  # validates the P-field
        if not isinstance(self.explicit_pfield, bool):
            raise TypeError("CucTimeCodec.explicit_pfield must be a bool")

        tco_service = self.tco_service
        if tco_service is not None:
            if not isinstance(tco_service, str):
                raise TypeError("CucTimeCodec.tco_service must be a string or None")
            tco_service = tco_service.strip() or None
        object.__setattr__(self, "tco_service", tco_service)

    @property
    def pfield_bits(self) -> int:
        """Bits of P-field in the packet: 0 when the P-field is implicit."""
        if self.explicit_pfield:
            return self.cuc.pfield_bits
        return 0

    @property
    def bits(self) -> int:
        """Bits of the whole field in the packet, P-field included if explicit."""
        return self.pfield_bits + self.cuc.bits

    def decoder_config(self) -> dict[str, Any]:
        """
        Configuration of ``org.yamcs.algo.TimeBinaryDecoder``.

        With an implicit P-field the decoder is given ``pField`` (and
        ``pFieldCont``). With an explicit P-field these keys are left out,
        so the decoder reads the P-field from each packet. It is given
        ``expectedPField`` (and ``expectedPFieldCont``) instead: it compares
        the P-field of each packet with the declared one and rejects a
        packet whose P-field differs. An older Yamcs ignores these two keys
        and follows the P-field of the packet, without the check.
        """
        config: dict[str, Any] = {"type": "CUC"}
        config.update(_epoch_config(self.cuc.epoch))
        if self.explicit_pfield:
            config["expectedPField"] = self.cuc.pfield
            if self.cuc.pfield_contd is not None:
                config["expectedPFieldCont"] = self.cuc.pfield_contd
        else:
            config["pField"] = self.cuc.pfield
            if self.cuc.pfield_contd is not None:
                config["pFieldCont"] = self.cuc.pfield_contd
        if self.tco_service:
            config["tcoService"] = self.tco_service
        return config

    def encoder_config(self) -> dict[str, Any]:
        """
        Configuration of ``org.yamcs.algo.TimeBinaryEncoder``.

        The encoder always needs the P-field to know the layout.
        ``implicitPField`` tells it whether to write the P-field before the
        time value.
        """
        config: dict[str, Any] = {"type": "CUC"}
        config.update(_epoch_config(self.cuc.epoch))
        config["pField"] = self.cuc.pfield
        if self.cuc.pfield_contd is not None:
            config["pFieldCont"] = self.cuc.pfield_contd
        config["implicitPField"] = not self.explicit_pfield
        if self.tco_service:
            config["tcoService"] = self.tco_service
        return config

    def decoder(self) -> UnnamedJavaAlgorithm:
        """Telemetry decoder, for ``BinaryTimeEncoding(decoder=...)``."""
        return UnnamedJavaAlgorithm(
            f"{TIME_DECODER_CLASS}({json.dumps(self.decoder_config())})"
        )

    def encoder(self) -> UnnamedJavaAlgorithm:
        """Telecommand encoder, for ``BinaryTimeEncoding(encoder=...)``."""
        return UnnamedJavaAlgorithm(
            f"{TIME_ENCODER_CLASS}({json.dumps(self.encoder_config())})"
        )

    def parameter_encoding(self) -> BinaryTimeEncoding:
        """Encoding of an ``AbsoluteTimeParameter`` or member in telemetry."""
        return BinaryTimeEncoding(bits=self.bits, decoder=self.decoder())

    def argument_encoding(self) -> BinaryTimeEncoding:
        """Encoding of an ``AbsoluteTimeArgument`` or member in a telecommand."""
        return BinaryTimeEncoding(bits=self.bits, encoder=self.encoder())
