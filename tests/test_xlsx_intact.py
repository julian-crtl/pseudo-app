"""Excel muss jede Kopie öffnen können. Jeder Fall hier ergab früher eine Datei, die Excel als beschädigt ablehnte."""
import io
import re
import zipfile
from datetime import datetime

import openpyxl
import pytest
from lxml import etree
from openpyxl.chart import BarChart, Reference
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import Table

from pseudo_app import engine, xlsx_rewrite
from pseudo_app.ooxml import technical
from pseudo_app.project import Project
from pseudo_app.xlsx_names import Formulas, rename_columns, rename_plain, rename_sheets

from test_files import run, undo

NAMES = ["Max Müller", "Anna Schmidt", "Paul Weber"]
CODES = {"Max Müller": "Person_001", "Müller Max": "Person_001", "Müller, Max": "Person_001", "Max_Müller": "Person_001", "Anna Schmidt": "Person_002"}


def text_fn(text):
    for old, new in CODES.items():
        text = text.replace(old, new)
    return text


def part(path, name):
    with zipfile.ZipFile(path) as z:
        return z.read(name).decode("utf-8")


def book():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Liste"
    ws.append(["Name", "Bemerkung", "Anzahl"])
    for i in range(9):
        ws.append([NAMES[i % 3], ["Hinweis", 1, 0][i % 3], i])
    return wb, ws


def save(tmp_path, wb):
    wb.save(tmp_path / "x.xlsx")
    return tmp_path / "x.xlsx"


def test_sheets_keep_different_names(tmp_path):
    wb, ws = book()
    for title in ("Max Müller", "Müller, Max"):
        wb.create_sheet(title)["A1"] = title
    ws["F1"], ws["F2"] = "='Müller, Max'!A1", "='Max Müller'!A1"
    project, res = run([save(tmp_path, wb)], Project("p"), tmp_path / "aus")
    new = openpyxl.load_workbook(res[0].target)
    assert part(res[0].target, "xl/workbook.xml").count('name="Person_001"') == 1
    assert new.sheetnames == ["Liste", "Person_001", "Person_001 (2)"]
    assert new["Liste"]["F1"].value == "='Person_001 (2)'!A1" and new["Liste"]["F2"].value == "='Person_001'!A1"
    back = openpyxl.load_workbook(undo(res, project, tmp_path / "zurueck")[0].target)
    assert back.sheetnames == ["Liste", "Max Müller", "Max Müller (2)"] and back["Liste"]["F1"].value == "='Max Müller (2)'!A1"


def test_sheet_names_are_valid():
    long = rename_sheets(["Max Müller, Anna Schmidt, Max M"], lambda t: "Person_001, Person_002, Person_003")
    assert list(long.values()) == ["Person_001, Person_002"]                    # kein halbes Pseudonym
    assert list(rename_sheets(["a"], lambda t: "A/B: [x]*?").values()) == ["A B   x"]
    assert list(rename_sheets(["Person_001", "b"], lambda t: "person_001").values()) != ["person_001"] * 2
    assert rename_sheets(["Max"], lambda t: t) == {"Max": "Max"}


def test_removed_numbers_do_not_touch_the_structure(tmp_path):
    """Aus der Tabelle mit id="1" wurde id="█████", weil in der geleerten Spalte eine 1 stand."""
    wb, ws = book()
    ws.add_table(Table(displayName="Tabelle1", ref="A1:C10"))
    chart = BarChart()
    chart.add_data(Reference(ws, min_col=3, min_row=1, max_row=10), titles_from_data=True)
    ws.add_chart(chart, "H2")
    src = save(tmp_path, wb)
    project = Project("p")
    file = engine.load(src, src.relative_to(tmp_path), project)
    col = next(c for c in file.tables[0].columns if c.header == "Bemerkung")
    file.tables[0].set_kind(col, "remove")
    scan = engine.Scan([file], project)
    res = engine.pseudonymize(scan, scan.resolver().prepare().project, tmp_path / "aus")[0]
    assert not res.error
    for name in ("xl/tables/table1.xml", "xl/charts/chart1.xml"):
        assert "█" not in part(res.target, name)
    with zipfile.ZipFile(src) as a, zipfile.ZipFile(res.target) as b:           # alles Technische ist unverändert
        for name in a.namelist():
            if name.endswith((".xml", ".rels")) and "sheets/sheet" not in name and name != "xl/sharedStrings.xml":
                old, new = (list(etree.fromstring(z.read(name)).iter()) for z in (a, b))
                assert len(old) == len(new)
                for x, y in zip(old, new):
                    assert {k: v for k, v in x.attrib.items() if technical(x, k, v)}.items() <= dict(y.attrib).items(), name


def test_table_titles_match_their_cells(tmp_path):
    wb, ws = book()
    for c, title in enumerate(["Max Müller", "Müller Max", "Ort"], 8):
        ws.cell(1, c, title)
        for r in range(2, 5):
            ws.cell(r, c, r)
    ws.add_table(Table(displayName="Max_Müller", ref="H1:J4"))
    ws["M1"] = "=SUM(Max_Müller[Müller Max])"
    ws["M2"] = "=SUM(Max_Müller[[Max Müller]:[Ort]])"
    _, res = run([save(tmp_path, wb)], Project("p"), tmp_path / "aus")
    new = openpyxl.load_workbook(res[0].target).active
    table = new.tables["Person_001"]
    titles = [c.name for c in table.tableColumns]
    assert titles == ["Person_001", "Person_001 (2)", "Ort"] == [new.cell(1, c).value for c in (8, 9, 10)]
    assert new["M1"].value == "=SUM(Person_001[Person_001 (2)])" and new["M2"].value == "=SUM(Person_001[[Person_001]:[Ort]])"


def test_names_links_and_lists(tmp_path):
    wb, ws = book()
    wb.create_sheet("Max Müller")["A1"] = 1
    for i, name in enumerate(("Max_Müller", "Müller_Max"), 2):
        wb.defined_names[name] = DefinedName(name, attr_text=f"Liste!$C${i}")
    ws["F1"] = "=Max_Müller+Müller_Max"
    ws["F2"].hyperlink = "https://example.com/Max Müller/akte"
    ws["F3"] = '=HYPERLINK("#\'Max Müller\'!A1","Max Müller")'
    check = DataValidation(type="list", formula1='"' + ",".join(NAMES * 7)[:250] + '"')
    ws.add_data_validation(check)
    check.add("G1")
    _, res = run([save(tmp_path, wb)], Project("p"), tmp_path / "aus")
    new = openpyxl.load_workbook(res[0].target)
    assert list(new.defined_names) == ["Person_001", "Person_001_2"]
    assert new["Liste"]["F1"].value == "=Person_001+Person_001_2"
    assert new["Liste"]["F3"].value == '=HYPERLINK("#\'Person_001\'!A1","Person_001")'
    assert new["Liste"]["F2"].hyperlink.target == "https://example.com/Person_001/akte"
    entries = new["Liste"].data_validations.dataValidation[0].formula1
    assert len(entries) <= 257 and set(entries[1:-1].split(",")) == {"Person_001", "Person_002", "Person_003"}


@pytest.mark.parametrize("old,new", [
    ("SUM(A1:B2)*1.5", "SUM(A1:B2)*1.5"),
    ("'Max Müller'!A1+'It''s'!B2", "'P 1'!A1+'It''s'!B2"),
    ("'Liste:Max Müller'!A1", "'Liste:P 1'!A1"),
    ("Kraus!A1", "'P 2'!A1"),
    ('"Max Müller"&A1', '"Person_001"&A1'),
    ('INDIRECT("\'Max Müller\'!A1")', 'INDIRECT("\'P 1\'!A1")'),
    ('"Hallo Max Müller!"', '"Hallo Person_001!"'),
    ("T1[[#This Row],[Max Müller]]", "T1[[#This Row],[Person_001 (2)]]"),
    ("T1[@Ort]+T2[Max Müller]", "T1[@Ort]+T2[Person_001]"),
    ("[1]Max_Müller!$A$1", "'[1]Person_001'!$A$1"),
    ("'[1]Max Müller'!$A$1", "'[1]Person_001'!$A$1"),
    ("_xlfn.XLOOKUP(Umsatz,A:A,B:B)", "_xlfn.XLOOKUP(Umsatz_neu,A:A,B:B)"),
])
def test_formulas(old, new):
    f = Formulas(text_fn, {"Max Müller": "P 1", "Kraus": "P 2", "Liste": "Liste", "It's": "It's"}, {"Umsatz": "Umsatz_neu", "T1": "T1"}, {"T1": {"Max Müller": "Person_001 (2)"}})
    assert f(old) == new


def test_plain_names_are_valid():
    assert list(rename_plain(["a", "b", "c"], {"a": "Max Müller", "b": "A1", "c": "max müller"}.get).values()) == ["Max_Müller", "_A1", "max_müller_2"]
    assert rename_columns(["a", "b", "c"], ["", "c", "c"]) == ["Spalte1", "c (2)", "c"]


def test_pivot_cache_keeps_its_types():
    """Ersetzte Zahlen und Geburtsdaten bleiben Zahl und Datum, gleich gewordene Texte bekommen eine Nummer."""
    root = etree.fromstring('<pivotCacheDefinition xmlns="x"><cacheFields><cacheField name="A"><sharedItems minValue="7" maxValue="4711"><s v="Müller"/><s v="Schmidt"/>'
                            '<n v="4711"/><n v="7"/><d v="1980-05-12T00:00:00"/></sharedItems></cacheField></cacheFields></pivotCacheDefinition>')
    exact = {"Müller": "Person", "Schmidt": "Person", "4711": "Nummer_001", "1980-05-12": "Geburtsdatum_001"}
    names = xlsx_rewrite._Names({}, {}, {}, Formulas(text_fn, {}, {}, {}))
    xlsx_rewrite._generic(root, "xl/pivotCache/pivotCacheDefinition1.xml", text_fn, exact, names)
    items = root.find(".//{x}sharedItems")
    assert [(etree.QName(e).localname, e.get("v")) for e in items] == [("s", "Person"), ("s", "Person (2)"), ("n", "2"), ("n", "7"), ("d", "1900-01-05T00:00:00")]
    assert "4711" not in etree.tostring(root).decode() and root.get("refreshOnLoad") == "1"


def test_cells_without_address_and_control_characters(tmp_path):
    wb, ws = book()
    ws["A2"] = "Max Müller"
    path = save(tmp_path, wb)
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    parts["xl/worksheets/sheet1.xml"] = re.sub(rb'(<(?:c|row)) r="[^"]*"', rb"\1", parts["xl/worksheets/sheet1.xml"])
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n, data in parts.items():
            z.writestr(n, data)
    data, _ = xlsx_rewrite.rewrite(out.getvalue(), {"Liste": {"A2": "Person_001", "B3": "x\x07y"}}, lambda t: t)
    new = openpyxl.load_workbook(io.BytesIO(data)).active
    assert new["A2"].value == "Person_001" and new["A3"].value == "Anna Schmidt" and "_x0007_" in part(io.BytesIO(data), "xl/worksheets/sheet1.xml")


def test_birth_dates_leave_the_pivot_cache_too():
    assert engine._stored(datetime(1980, 5, 12)) == "1980-05-12" and engine._stored(4711.0) == "4711" and engine._stored("a") == "a"
