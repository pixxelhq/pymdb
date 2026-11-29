from xml.etree import ElementTree as ET

import pytest

import yamcs.pymdb as Y


NAMESPACES = {"xtce-1.2": "http://www.omg.org/spec/XTCE/20180204", "xtce-1.3": "http://www.omg.org/spec/XTCE/20250901"}


def _header(system: Y.System, xtce_format: str) -> tuple[ET.Element, str]:
    root = ET.fromstring(system.dumps(format=xtce_format))
    namespace = root.tag[1 : root.tag.index("}")]
    header = root.find(f"{{{namespace}}}Header")
    assert header is not None
    return header, namespace


def _full_header() -> Y.Header:
    header = Y.Header(Y.ValidationStatus.RELEASED)
    header.set_version("1.1")
    header.set_date("2026-11-28")
    header.add_author("asha")
    header.add_author("ravi")
    header.add_note("Thermal limits reviewed against ICD issue 4")
    header.add_note('{"change": "modified", "name": "BUS_V", "text": "a <b> & c; d"}')
    header.add_history(Y.History("1.0", date="2026-10-09", message="Initial release", author="asha"))
    header.add_history(Y.History("1.1", date="2026-11-28", message="Two parameters added", author="asha, ravi"))
    return header


@pytest.mark.parametrize("xtce_format", ["xtce-1.2", "xtce-1.3"])
def test_header_children_follow_the_schema_order(xtce_format):
    header, namespace = _header(Y.System("Spacecraft", header=_full_header()), xtce_format)
    assert [child.tag.replace(f"{{{namespace}}}", "") for child in header] == ["AuthorSet", "NoteSet", "HistorySet"]
    assert header.attrib["validationStatus"] == "Released"
    assert header.attrib["version"] == "1.1" and header.attrib["date"] == "2026-11-28"


def test_notes_are_exported_verbatim_one_per_note():
    header, namespace = _header(Y.System("Spacecraft", header=_full_header()), "xtce-1.3")
    notes = [note.text.strip() for note in header.findall(f"{{{namespace}}}NoteSet/{{{namespace}}}Note")]
    assert notes == [
        "Thermal limits reviewed against ICD issue 4",
        '{"change": "modified", "name": "BUS_V", "text": "a <b> & c; d"}',
    ]
    authors = [author.text for author in header.findall(f"{{{namespace}}}AuthorSet/{{{namespace}}}Author")]
    assert authors == ["asha", "ravi"]
    history = [entry.text for entry in header.findall(f"{{{namespace}}}HistorySet/{{{namespace}}}History")]
    assert history == ["1.0; 2026-10-09; Initial release; asha", "1.1; 2026-11-28; Two parameters added; asha, ravi"]


def test_a_header_without_notes_has_no_note_set():
    header = Y.Header(Y.ValidationStatus.WORKING)
    header.add_author("asha")
    element, namespace = _header(Y.System("Spacecraft", header=header), "xtce-1.3")
    assert element.find(f"{{{namespace}}}NoteSet") is None
    assert element.find(f"{{{namespace}}}HistorySet") is None


def test_an_empty_note_is_refused():
    header = Y.Header(Y.ValidationStatus.WORKING)
    for empty in ("", "   ", None):
        with pytest.raises(ValueError):
            header.add_note(empty)
    assert header.get_note_list() == []


def test_a_subsystem_carries_its_own_header():
    root = Y.System("Spacecraft", header=_full_header())
    scoped = Y.Header(Y.ValidationStatus.WORKING)
    scoped.add_note("Only about EPS")
    Y.Subsystem(root, "EPS", header=scoped)
    document = ET.fromstring(root.dumps(format="xtce-1.3"))
    namespace = document.tag[1 : document.tag.index("}")]
    child = document.find(f"{{{namespace}}}SpaceSystem")
    notes = [note.text.strip() for note in child.findall(f"{{{namespace}}}Header/{{{namespace}}}NoteSet/{{{namespace}}}Note")]
    assert notes == ["Only about EPS"]


def test_a_header_can_be_attached_after_the_system_is_built():
    system = Y.System("Spacecraft")
    assert system.header is None
    system.header = _full_header()
    element, _namespace = _header(system, "xtce-1.3")
    assert element.attrib["version"] == "1.1"


def test_the_header_follows_aliases_and_ancillary_data():
    system = Y.System("Spacecraft", aliases={"apid": "16"}, extra={"owner": "ground"}, long_description="A spacecraft", header=_full_header())
    document = ET.fromstring(system.dumps(format="xtce-1.3"))
    namespace = document.tag[1 : document.tag.index("}")]
    order = [child.tag.replace(f"{{{namespace}}}", "") for child in document]
    assert order[:4] == ["LongDescription", "AliasSet", "AncillaryDataSet", "Header"]


def test_notes_are_written_without_entity_references():
    # Parsers cap entity references per document; a note full of quotes must not spend any.
    header = Y.Header(Y.ValidationStatus.WORKING)
    tricky = '{"a": "x <y> & z", "end": "]]>", "q": "\'"}'
    header.add_note(tricky)
    xml = Y.System("Spacecraft", header=header).dumps(format="xtce-1.3")
    start, end = xml.index("<Note>"), xml.index("</Note>")
    assert "&" not in xml[start:end].replace("& z", "")
    assert "<![CDATA[" in xml[start:end]
    element, namespace = _header(Y.System("Spacecraft", header=header), "xtce-1.3")
    assert element.find(f"{{{namespace}}}NoteSet/{{{namespace}}}Note").text.strip() == tricky
