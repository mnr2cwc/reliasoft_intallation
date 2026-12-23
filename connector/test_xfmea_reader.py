import sqlite3
import unittest

from xfmea_reader import SchemaError, read_effects, schema


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE fmAnalysis (AnalysisID INTEGER, ProjectID INTEGER);
            CREATE TABLE fmFailure (FailureID INTEGER, AnalysisID INTEGER);
            CREATE TABLE fmEffect (EffectID INTEGER, FailureID INTEGER, AnalysisID INTEGER,
                CauseID INTEGER, IsGrouped INTEGER, Description TEXT, LocalDsc TEXT);
            CREATE TABLE fmEffectGrouped (GroupedEffectID INTEGER, EffectID INTEGER,
                Indx INTEGER, Dsc TEXT, SevInit INTEGER);
            INSERT INTO fmAnalysis VALUES (10,1), (20,2);
            INSERT INTO fmFailure VALUES (7,10), (8,10), (9,20);
            INSERT INTO fmEffect VALUES (30,7,10,0,-1,'summary',NULL),
                (31,7,10,50,0,'single','local'), (32,9,20,0,0,'other',NULL);
            INSERT INTO fmEffectGrouped VALUES (42,30,2,'last',7), (41,30,1,'first',NULL);
            PRAGMA query_only = ON;
        """)

    def test_grouped_and_plain(self):
        for style in ("qmark", "named"):
            rows = {e["effect_id"]: e for e in read_effects(self.db, 1, 7, paramstyle=style)}
            self.assertEqual(set(rows), {30, 31})
            self.assertEqual(rows[30]["description"], "summary")
            self.assertEqual([g["description"] for g in rows[30]["entries"]], ["first", "last"])
            self.assertIsNone(rows[30]["entries"][0]["initial_severity"])
            self.assertEqual(rows[31]["entries"], [])
            self.assertEqual(rows[31]["cause_id"], 50)
            self.assertEqual(rows[31]["local_description"], "local")
            self.assertNotIn("warning", rows[30])

    def test_missing_project_or_failure_is_not_empty(self):
        self.assertEqual(read_effects(self.db, 1, 8), [])
        for ids in ((1, 9), (2, 7), (1, 555)):
            with self.assertRaises(LookupError):
                read_effects(self.db, *ids)

    def test_unknown_schema(self):
        self.db.executescript("PRAGMA query_only=OFF; ALTER TABLE fmEffect ADD COLUMN Dsc TEXT;")
        with self.assertRaisesRegex(SchemaError, "fmEffect.description"):
            schema(self.db)

    def test_missing_group_data(self):
        self.db.executescript("PRAGMA query_only=OFF; DELETE FROM fmEffectGrouped;")
        rows = read_effects(self.db, 1, 7)
        self.assertIn("warning", next(r for r in rows if r["effect_id"] == 30))

    def test_reject_invalid_ids(self):
        for value in (0, -3, "7 OR 1=1", False):
            with self.assertRaises(ValueError):
                read_effects(self.db, 1, value)
