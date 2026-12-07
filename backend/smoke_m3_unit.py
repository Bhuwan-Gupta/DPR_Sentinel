import unittest
from decimal import Decimal
from uuid import uuid4

from sentinel.comparison import canonical, compare, identity, labeled_fields, record, station, table_records


def row(role, raw="12 m", **overrides):
    fields = {"structure": "BR-10", "alignment": "Main", "carriageway":"LHS",
              "chainage":"3+010", "parameter":"deck width", "value":raw, **overrides}
    a = {"id":str(uuid4()), "source_sha256":role, "role":role, "raw_text":raw,
         "filename":role+".pdf", "printed_label":"D-2", "page_index":1, "region":[0.1,0.2,0.4,0.3]}
    number, unit = raw.split() if raw else (None,None)
    fact = ({"fact_id":str(uuid4()), "normalized_value":number,"unit":unit,"raw_value":raw,
             "version":1,"evidence_ids":[a["id"]],"citations":[a]} if raw else None)
    return record(fields,a,[a],fact)


class ComparisonTests(unittest.TestCase):
    def check(self, expected, *references, **schedule):
        result, = compare([row("schedule", **schedule), *references])
        self.assertEqual(result["outcome"], expected)
        self.assertEqual(len(result["evidence_ids"]),len(set(result["evidence_ids"])))
        return result

    def test_exact_units(self):
        self.check("equivalent",row("drawing","0.012 km",chainage="3010 m",alignment=" MAIN "))
        self.check("mismatch",row("report","12.000000001 m"))
        for unit,base in [("m2","m²"),("m³","m³"),("m3","m³"),("MPa","MPa"),("°","°")]:
            with self.subTest(unit=unit):
                self.assertEqual(canonical({"unit":unit,"normalized_value":"3.001"}),(Decimal("3.001"),base))
        self.assertEqual(canonical({"unit":"t","normalized_value":"0.001"}),(1,"kg"))

    def test_missing_or_incompatible_measurement(self):
        self.check("insufficient_evidence",row("report","12 m²"))
        self.check("insufficient_evidence",row("report",""))
        self.check("insufficient_evidence")

    def test_distinct_entities(self):
        for field,value in [("alignment","Service"),("carriageway","RHS"),("chainage","3+011"),
                            ("parameter","deck length"),("structure","BR-1")]:
            with self.subTest(field=field):
                self.check("insufficient_evidence",row("report",**{field:value}))

    def test_station_and_unknowns(self):
        for text in ["123", "1+1000","3+010 BK", "NaN km"]:
            self.assertIsNone(station(text))
        self.assertEqual(station("0+000"),0)
        self.assertEqual(station("1.001 km"),1001)
        self.assertIn(None, identity({"structure":"N/A"}))
        self.check("insufficient_evidence",row("drawing",chainage="equation ahead"))
        self.check("insufficient_evidence",row("drawing"),structure="?")

    def test_ambiguity_and_stability(self):
        inputs = [row("schedule"), row("drawing"),row("report",carriageway="unknown")]
        found, = compare(inputs)
        self.assertEqual(found["outcome"],"ambiguous")
        self.assertIsNone(found["comparator_value"])
        self.assertEqual(len(found["evidence_ids"]),3)
        self.assertEqual(list(compare(inputs)),[found])
        self.assertTrue(all(r["outcome"]=="ambiguous" for r in compare(inputs+[row("schedule")])))

    def test_callout_scope(self):
        self.assertEqual(labeled_fields("Parameter: width | value=12 m"),{"parameter":"width","value":"12 m"})
        for s in ["12 m wide", "Parameter: width | value: 12 m | value: 13 m","value: 9 m"]:
            self.assertEqual(labeled_fields(s),{})

    def test_table_scope(self):
        def cell(x,y,text):
            return {"rotation":0,"method":"pdf_table","region":[x,y,x+.1,y+.1],"raw_text":text}
        cells = [cell(0,0,"Parameter"),cell(.1,0,"Value"),cell(0,.1,"Width"),cell(.1,.1,"12 m"),
                 cell(0,.3,"Elsewhere"),cell(.1,.3,"123 m")]
        found, = table_records(cells)
        self.assertEqual(found[0],{"parameter":"Width","value":"12 m"})
        self.assertEqual(len(found[2]),4)
        # Drawing tables detected after baking /Rotate already use display rows.
        for rotation in (90, 180, 270):
            with self.subTest(drawing_rotation=rotation):
                displayed = [dict(a, rotation=rotation, drawing_category="schedule") for a in cells]
                self.assertEqual(list(table_records(displayed))[0][0], found[0])
        for a in cells:
            x,y,r,b = a["region"]
            a.update(rotation=90,region=[1-b,x,1-y,r])
        self.assertEqual(list(table_records(cells))[0][0],found[0])

    def test_missing_table_value(self):
        def cell(x,y,text):
            return {"rotation":0,"method":"pdf_table","region":[x,y,x+.1,y+.1],"raw_text":text}
        result, = table_records([cell(0,0,"Parameter"),cell(.1,0,"Value"),cell(0,.1,"Deck width")])
        self.assertEqual(result[0],{"parameter":"Deck width"})
        self.assertEqual(result[1]["raw_text"],"Deck width")

    def test_independent_sources_and_localization(self):
        ref = row("drawing")
        ref["anchor"]["source_sha256"] = "schedule"
        self.check("insufficient_evidence",ref)
        ref = row("drawing")
        ref["fact"]["localized_support"] = False
        self.check("insufficient_evidence",ref)

    def test_unresolved_qualifiers(self):
        self.check("insufficient_evidence", row("drawing", unmapped_column=True))
        self.check("insufficient_evidence", row("drawing", carriageway="TBD"), carriageway="TBD")


if __name__ == "__main__":
    unittest.main()
