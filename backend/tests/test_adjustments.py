"""Strict adjustment contracts shared by preview, export and enhancement."""

import json
import unittest

from pydantic import ValidationError

from app.schemas.images import Adjustments

BOUNDS = {
    "brightness": (0, 200), "contrast": (0, 200), "saturation": (0, 200),
    "warmth": (-50, 50), "sharpness": (0, 100), "vignette": (0, 100),
    "tint": (-50, 50), "highlights": (-100, 100), "shadows": (-100, 100),
    "ambience": (-100, 100), "structure": (0, 100),
}
FLOAT_BOUNDS = {"exposure": (-3, 3), "straighten": (-30, 30)}
LEGACY = dict(brightness=100, contrast=100, saturation=100, warmth=0, sharpness=0, vignette=0)
NEUTRAL = {**LEGACY, "tint": 0, "exposure": 0, "highlights": 0, "shadows": 0,
           "ambience": 0, "structure": 0, "rotation": 0, "straighten": 0,
           "flip_horizontal": False, "flip_vertical": False}


class AdjustmentTests(unittest.TestCase):
    def assert_valid(self, data):
        self.assertEqual(Adjustments.model_validate(data).model_dump(), data)
        self.assertEqual(Adjustments.model_validate_json(json.dumps(data)).model_dump(), data)

    def assert_invalid(self, data):
        with self.assertRaises(ValidationError):
            Adjustments.model_validate(data)
        with self.assertRaises(ValidationError):
            Adjustments.model_validate_json(json.dumps(data))

    def test_inclusive_boundaries_are_preserved_and_documented(self):
        schema = Adjustments.model_json_schema()
        self.assertEqual(set(schema["required"]), set(LEGACY))
        self.assertEqual(set(schema["properties"]), set(NEUTRAL))
        self.assertFalse(schema["additionalProperties"])
        for bounds, kind in ((BOUNDS, "integer"), (FLOAT_BOUNDS, "number")):
            for field, (minimum, maximum) in bounds.items():
                documented = schema["properties"][field]
                self.assertEqual((documented["type"], documented["minimum"], documented["maximum"]),
                                 (kind, minimum, maximum))
                for value in (minimum, maximum):
                    with self.subTest(field=field, value=value):
                        self.assert_valid({**NEUTRAL, field: value})

    def test_no_coercion_clamping_missing_fields_or_extras(self):
        for field, (minimum, maximum) in BOUNDS.items():
            for value in (minimum - 1, maximum + 1, 1.5, 1.0, "1", True, False, None):
                with self.subTest(field=field, value=value):
                    self.assert_invalid({**NEUTRAL, field: value})
        for field in LEGACY:
            incomplete = NEUTRAL.copy()
            del incomplete[field]
            with self.subTest(missing=field):
                self.assert_invalid(incomplete)
        self.assert_invalid({**NEUTRAL, "unexpected": 1})

    def test_new_controls_default_to_neutral_for_legacy_clients(self):
        self.assertEqual(Adjustments.model_validate(LEGACY).model_dump(), NEUTRAL)
        for field in NEUTRAL.keys() - LEGACY.keys():
            data = NEUTRAL.copy()
            del data[field]
            self.assertEqual(Adjustments.model_validate(data).model_dump(), NEUTRAL)

    def test_float_controls_are_finite_bounded_numbers(self):
        for field, (minimum, maximum) in FLOAT_BOUNDS.items():
            for value in (minimum, maximum, 0, 0.5, -0.5):
                self.assert_valid({**NEUTRAL, field: value})
            for value in (minimum - .01, maximum + .01, "1", True, False, None,
                          float("nan"), float("inf"), -float("inf")):
                with self.subTest(field=field, value=value):
                    self.assert_invalid({**NEUTRAL, field: value})

    def test_rotation_only_accepts_integer_quarter_turns(self):
        for value in (0, 90, 180, 270):
            self.assert_valid({**NEUTRAL, "rotation": value})
        for value in (-90, 360, 45, "90", 90.0, True, False, None):
            with self.subTest(value=value):
                self.assert_invalid({**NEUTRAL, "rotation": value})

    def test_flips_only_accept_booleans(self):
        for field in ("flip_horizontal", "flip_vertical"):
            for value in (True, False):
                self.assert_valid({**NEUTRAL, field: value})
            for value in (0, 1, "true", "false", None):
                with self.subTest(field=field, value=value):
                    self.assert_invalid({**NEUTRAL, field: value})


if __name__ == "__main__":
    unittest.main()
