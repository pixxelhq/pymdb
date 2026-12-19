============================
Headers and Protocol Helpers
============================

XTCE document headers
=====================

.. index:: Header
.. index:: History
.. index:: ValidationStatus

A ``System`` may carry an XTCE ``Header`` with document-level metadata.
``validation_status`` is mandatory and accepts either a
``ValidationStatus`` enum member or its XTCE string value. Version, date,
classification, classification instructions, authors, notes and version
history are optional:

.. code-block:: python

   metadata = Y.Header(Y.ValidationStatus.WORKING)
   metadata.set_version("1.0")
   metadata.set_date("2026-10-09")
   metadata.set_classification("NotClassified")
   metadata.add_author("Flight Software Team")
   metadata.add_note("Thermal limits reviewed against ICD issue 4")
   metadata.add_history(
       Y.History("1.0", date="2026-10-09", message="Initial release")
   )

   spacecraft = Y.System("Spacecraft", header=metadata)

Authors, notes and history are exported as ``AuthorSet``, ``NoteSet`` and
``HistorySet``, in the order the XTCE schema requires. A note is free text:
XTCE gives it no structure, so any convention inside it (for example one
note per change, in a format a tool parses) is between whoever writes the
file and whoever reads it. Subsystems may carry their own header, scoped to
their own content.


Packet protocol helpers
=======================

.. index:: CCSDS
.. index:: CSP

Many missions prefix their telemetry and telecommands with a standard
header. Two common ones are CCSDS Space Packets and the CubeSat Space
Protocol (CSP); other standard and mission-specific headers exist but are
not covered here. PyMDB ships ready-made helpers for CCSDS and CSP, in the
``yamcs.pymdb.ccsds`` and ``yamcs.pymdb.csp`` modules. Each helper adds the
header parameters, an abstract telemetry container and an abstract command
to a system, and returns handles to everything it created — so your own
packets and commands can extend them.

These helpers are also worth reading as *source code*: they are compact,
idiomatic examples of container/command inheritance, and a template for
writing an equivalent helper for a mission-specific header.


CCSDS Space Packets
===================

.. index:: CcsdsHeader

``ccsds.add_ccsds_header(system)`` models the 6-byte primary header of
CCSDS 133.0-B-1. The system must provide a ``mission_apids`` item in ``extra``.
Its value is a JSON object mapping display names to numeric APID strings.
The helper uses this mapping for telemetry and command enumerations. It
returns a ``CcsdsHeader`` named tuple with:

.. list-table::
   :header-rows: 1
   :widths: 35 65

   * - Field
     - Contents
   * - ``tm_container``
     - Abstract container ``ccsds_space_packet`` with the primary header
   * - ``tm_version``, ``tm_type``, ``tm_secondary_header``, ``tm_apid``
     - ``ParameterMember`` references into the header, ready for use in
       conditions
   * - ``tc_command``
     - Abstract command ``ccsds_space_packet`` encoding the header
   * - ``tc_secondary_header``, ``tc_apid``
     - The command's free arguments

Telemetry packets extend ``tm_container`` and identify themselves by APID
(and other fields as needed):

.. code-block:: python

   import yamcs.pymdb as Y
   from yamcs.pymdb import ccsds

   spacecraft = Y.System(
       "Spacecraft",
       extra={"mission_apids": '{"EPS Housekeeping": "101"}'},
   )
   header = ccsds.add_ccsds_header(spacecraft)

   eps_hk = Y.Container(
       system=spacecraft,
       name="eps_hk",
       base=header.tm_container,
       condition=Y.eq(header.tm_apid, 101),
       entries=[
           # payload fields, positioned after the primary header
       ],
   )

Commands extend ``tc_command``, typically through an intermediate abstract
command that pins the APID once and adds a mission-specific field such as
a command ID:

.. code-block:: python

   command_id = Y.IntegerArgument(name="command_id", signed=False,
                                  encoding=Y.uint16_t)

   project_command = Y.Command(
       system=spacecraft,
       name="MyProjectPacket",
       abstract=True,
       base=header.tc_command,
       assignments={
           header.tc_secondary_header.name: "NotPresent",
           header.tc_apid.name: 101,
       },
       arguments=[command_id],
   )

   reboot = Y.Command(
       system=spacecraft,
       name="Reboot",
       base=project_command,
       assignments={command_id.name: 1},
   )

In the generated command, the sequence count and packet length fields are
zeroed fixed-value entries: Yamcs fills them in during link
post-processing.


PUS packets
===========

.. index:: PusHeader
.. index:: CucTime

``pus.add_pus_header(system, cuctime_fields, *, explicit_pfield=False,
tm_spare_bits=0, tc_spare_bits=0)`` layers the PUS
telemetry and telecommand secondary headers (ECSS-E-ST-70-41C clauses
7.4.3.1 and 7.4.4.1) on top of the CCSDS helper. It therefore uses the same
JSON ``mission_apids`` configuration. Reserve APID 0 for the spacecraft time
packets and label it ``Time`` (``pus.TIME_APID``): the time packet container
is selected by that label, whatever other names the configuration uses.
``add_pus_header`` raises ``ValueError``, before it adds anything to the
system, when ``mission_apids`` does not map ``Time`` to APID 0 or maps
another label to APID 0: Yamcs would accept the configuration, but the time
packet container would never match.

.. note::

   Earlier versions selected the time packet by whatever label APID 0 had,
   and fell back to ``Time`` when there was none. A configuration that labels
   APID 0 otherwise, for example ``{"Clock": "0"}``, must rename it to
   ``Time``.

``cuctime_fields`` is a ``CucTime`` with the epoch and CUC P-field of the
packet time. ``CucTime`` lives in :ref:`yamcs.pymdb.onboard_time
<onboard-time>` and is also importable from ``yamcs.pymdb.pus``:

.. code-block:: python

   from yamcs.pymdb import pus

   spacecraft = Y.System(
       "Spacecraft",
       extra={"mission_apids": '{"Time": "0", "PUS": "1"}'},
   )
   pus_header = pus.add_pus_header(
       spacecraft,
       cuctime_fields=pus.CucTime(epoch=Y.Epoch.UNIX, pfield=46),
   )

The returned ``PusHeader`` exposes the underlying CCSDS header, decoded
onboard CUC time, telemetry service fields and container, command
acknowledgement-flag members, command service arguments and the abstract
PUS command. It also keeps:

.. list-table::
   :header-rows: 1
   :widths: 35 65

   * - Field
     - Contents
   * - ``cuctime_fields``
     - The ``CucTime`` passed in
   * - ``time_codec``
     - The ``CucTimeCodec`` of the packet time, without a time correlation
       service
   * - ``tm_spare_bits``, ``tc_spare_bits``
     - Widths of the TM and TC spare fields

For an extended CUC format, set the first octet's extension bit and supply the
extension octet through ``CucTime.pfield_contd``:

.. code-block:: python

   cuctime_fields = pus.CucTime(
       epoch=Y.Epoch.UNIX,
       pfield=0xAE,
       pfield_contd=0x20,
   )
   assert cuctime_fields.byte_sizes == (5, 2)
   assert cuctime_fields.bits == 56

The extension adds basic bytes from bits 6–5 and fractional bytes from bits
4–2. The generated Yamcs configuration gives the second octet as
``pFieldCont`` to the encoder and, for an implicit P-field, to the decoder.
For an explicit P-field the decoder gets ``expectedPFieldCont`` instead.
Header members, decoder width, container sizes, and overlay offsets all follow
the derived layout. A zero-fraction layout omits the raw ``fractional_time``
member.

An extended first octet requires an extension; an extension without that bit is
rejected. Only one extension octet is supported, with its reserved low bits zero.
The current Yamcs-compatible profile supports up to six basic bytes, three
fractional bytes, and eight total time-value bytes. Layouts beyond those limits
raise ``ValueError`` instead of generating unsupported encodings.

Packet conditions
-----------------

Every telemetry packet has a secondary header, except the spacecraft time
packets (ECSS-E-ST-70-41C clause 7.4.3.1a). The two telemetry containers
follow the secondary header flag of the CCSDS primary header:

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Container
     - Condition
   * - ``pus_time_packet``
     - ``apid == Time`` and ``secondary_header == NotPresent``
   * - ``pus_space_packet``
     - ``secondary_header == Present``, on any APID

A packet without a secondary header on an APID other than 0 matches neither
container. Such a packet is not a PUS packet: for example a CFDP PDU sent in
a space packet without a secondary header, or an idle packet. Its first
octets are not decoded as a PUS secondary header.

This is the rule of the Yamcs ``PusPacketPreprocessor``: a packet without a
secondary header is a time packet on APID 0 and is dropped on any other
APID. Because the containers carry the rule themselves, a link with another
preprocessor, such as ``GenericPacketPreprocessor`` on a CFDP virtual
channel, decodes packets in the same way. A PUS packet sent from APID 0 with
a secondary header is a PUS packet, not a time packet.

To identify your own packets, derive from ``pus_space_packet`` and add the
APID and message type:

.. code-block:: python

   Y.Container(
       system=spacecraft,
       name="are_you_alive_report",
       base=pus_header.pus_tm_nontime_container,
       condition=Y.all_of(
           Y.eq(pus_header.ccsds_header.tm_apid, "PUS"),
           Y.eq(pus_header.pus_tm_service_type, 17),
           Y.eq(pus_header.pus_tm_subservice_type, 2),
       ),
   )

.. note::

   Earlier versions selected ``pus_space_packet`` by ``apid != Time`` and
   ``pus_time_packet`` by ``apid == Time`` alone. A non-PUS packet on another
   APID, such as a CFDP packet, was then decoded as PUS telemetry, and a PUS
   packet on APID 0 was decoded as a time packet. A simulator or test tool
   that sends PUS telemetry must now set the secondary header flag.

Implicit or explicit P-field
----------------------------

By default the P-field is implicit: it is agreed in advance and not
transmitted (ECSS-E-ST-70-41C Table 7-10, PFC 3 to 46). With
``explicit_pfield=True`` the P-field octet, or both octets of an extended
P-field, precede the time value (PFC 0). This applies to the time in the TM
secondary header and in the spacecraft time packets, which share the raw
``absolute_time`` aggregate: it then starts with a ``pfield`` member (and
``pfield_contd`` for an extended P-field). The decoder reads the P-field from
each packet; container sizes and the ``onboard_cuctime`` overlay count the
P-field octets.

The decoder checks the P-field of each packet against the declared one
(``expectedPField`` and ``expectedPFieldCont`` in its configuration). Yamcs
rejects a packet whose P-field differs: it sends a warning event and stops
decoding that packet, instead of reading the time, and every field after it,
with another layout. An older Yamcs ignores the check keys and follows the
P-field of each packet.

Time correlation
----------------

The header decodes ``onboard_cuctime`` with the epoch only, never with a time
correlation service: the header is shared by every node of a mission, while
each onboard clock has its own correlation. Yamcs gives each link's packets
their generation time through the packet preprocessor, which names its own
time correlation service. For other time fields that need correlation, build
a codec from the header's layout:

.. code-block:: python

   from yamcs.pymdb import onboard_time

   codec = onboard_time.CucTimeCodec(
       pus_header.cuctime_fields,
       explicit_pfield=pus_header.time_codec.explicit_pfield,
       tco_service="tco0",
   )
   Y.AbsoluteTimeParameter(
       system=spacecraft,
       name="release_time",
       encoding=codec.parameter_encoding(),
   )

.. note::

   ``add_pus_header`` no longer accepts ``tco_service`` and ``PusHeader`` no
   longer has a ``tco_service`` field. Pass the service to a
   ``CucTimeCodec`` instead, as above.

Spare fields
------------

The presence and width of the spare field are declared per application
process, separately for telemetry and telecommands (ECSS-E-ST-70-41C clauses
7.4.3.1l and 7.4.4.1g). ``tm_spare_bits`` adds a ``spare_field`` binary
parameter after the time in the TM secondary header. ``tc_spare_bits`` adds
zero bits after the source ID in the abstract command. Both are whole octets
and default to 0.

To tailor the TC spare per command instead, for example as arguments in some
subservices and zero bits in the others, pass ``tc_spare_bits=0`` so the
abstract command ends after the source ID, and add the spare, at the width
the mission declares, as the first entries of every command.
``pus_header.tc_spare_bits`` is then 0, so keep that width yourself:

.. code-block:: python

   spare_bits = 32
   pus_header = pus.add_pus_header(
       spacecraft,
       pus.CucTime(epoch=Y.Epoch.UNIX, pfield=46),
       tm_spare_bits=32,
   )
   Y.Command(
       system=spacecraft,
       name="ping",
       base=pus_header.pus_tc_command,
       assignments={
           pus_header.pus_tc_service_type.name: 17,
           pus_header.pus_tc_subservice_type.name: 1,
       },
       entries=[
           Y.FixedValueEntry(
               name="spare",
               binary=bytes(spare_bits // 8),
               bits=spare_bits,
           ),
       ],
   )

The earlier ``spare_field_size`` parameter still works and sets both widths,
but is deprecated, as is ``PusHeader.spare_field_size``.


CubeSat Space Protocol
======================

.. index:: CspHeader

``csp.add_csp_header(system, ids=None, prefix="csp_")`` models the 32-bit
CSP 1.x header, with its priority, source/destination addresses and ports,
and the HMAC/XTEA/RDP/CRC flags.

``ids``
    Optional list of ``(address, name)`` pairs, in the same format as
    enumeration choices (see :doc:`../parameters`). When given, the source
    and destination fields become enumerations instead of plain integers,
    so Yamcs displays node names.

``prefix``
    Prefix for all generated names (default ``csp_``), allowing several
    header sets in one system.

The returned ``CspHeader`` named tuple exposes the telemetry container
(``tm_container``), the abstract command (``tc_container``), and each
individual parameter and argument (``tm_pri``, ``tm_src``, ``tm_dst``,
``tm_dport``, ``tm_sport``, flag parameters, and the ``tc_*``
equivalents).

.. code-block:: python

   import yamcs.pymdb as Y

   satellite = Y.System("MySat")
   csp = Y.csp.add_csp_header(satellite, ids=[
       (1, "UHF Radio"),
       (3, "FC"),
       (4, "EPS"),
   ])

   eps_telemetry = Y.Container(
       system=satellite,
       name="eps_telemetry",
       base=csp.tm_container,
       condition=Y.all_of(
           Y.eq(csp.tm_src, "EPS"),
           Y.eq(csp.tm_dport, 7),
       ),
   )

As with CCSDS, commands derive from ``csp.tc_container``, assigning the
destination address and port per subsystem or service.

The returned handles are ordinary PyMDB objects and can be adjusted after
the call — for example setting ``csp.tc_src.default`` to the ground
station's own address, or filling in ``choices`` on the address fields
later, once the node list is assembled.
