import unittest
from types import SimpleNamespace as Record
from unittest.mock import Mock

from xfmea_effects import compare_effects


class TestEffects(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.api.GetXfmeaFailure.return_value = Record(FailureID=10)
        self.api.GetAllXfmeaEffects.return_value = []
        self.api.GetAllXfmeaCauses.return_value = []
        self.effect = Record(FailureID=10, EffectID=22, AnalysisID=1, CauseID=0, IsGrouped=False, Nm="", Dsc="", LocalDsc="local",
                             NextDsc="", EffectsOfFailure="")
        self.api.GetXfmeaEffect.return_value = self.effect

    def test_cause_recovers_missing_id_once(self):
        self.api.GetAllXfmeaCauses.return_value = [Record(FailureID=10, EffectID=22, CauseID=8)] * 2
        result = compare_effects(self.api, 10)
        self.api.GetXfmeaEffect.assert_called_once_with(22)
        self.assertEqual(result["verified_by_id_but_not_listed"], [22])
        self.assertEqual(result["listed_effects"], [])
        self.assertNotIn("text", result["effect_by_id_22"])

    def test_listed_effect_and_local_text(self):
        self.api.GetAllXfmeaEffects.return_value = [self.effect]
        result = compare_effects(self.api, 10, show_text=True)
        self.assertEqual(result["listed_effects"][0]["text"]["LocalDsc"], "local")
        self.assertEqual(result["verified_by_id_but_not_listed"], [])

    def test_causes_before_effects(self):
        self.api.GetAllXfmeaCauses.return_value = [Record(FailureID=10, EffectID=0, CauseID=8)]
        self.effect.CauseID = 8
        result = compare_effects(self.api, 10, [22])
        self.api.GetXfmeaEffect.assert_called_once_with(22)
        self.assertEqual(result["cause_links"][0]["effect_id"], 0)
        self.assertEqual(result["effect_by_id_22"]["cause_id"], 8)

    def test_other_failure_not_counted(self):
        self.effect.FailureID = 7
        self.api.GetAllXfmeaEffects.return_value = None
        result = compare_effects(self.api, 10, [22])
        self.assertIsNone(result["listed_effects"])
        self.assertEqual(result["verified_by_id_but_not_listed"], [])

    def test_bulk_error_still_checks_known_id(self):
        self.api.GetAllXfmeaEffects.side_effect = ValueError("bulk")
        result = compare_effects(self.api, 10, [22])
        self.assertIn("error", result["listed_effects"])
        self.assertEqual(result["verified_by_id_but_not_listed"], [22])
