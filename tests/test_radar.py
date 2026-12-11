import unittest

from src.radar import normalize_radar_coords, radar_coords_in_bounds, short_map_name


class RadarTests(unittest.TestCase):
    def test_short_map_name_accepts_prefix_case_and_spaces(self):
        self.assertEqual(short_map_name("de_Mirage"), "mirage")
        self.assertEqual(short_map_name("Mirage"), "mirage")

    def test_calibration_origin_maps_to_zero(self):
        self.assertEqual(normalize_radar_coords(-3230.0, 1713.0, "de_mirage"), (0.0, 0.0))
        self.assertEqual(normalize_radar_coords(-3230.0, 1713.0, "mirage"), (0.0, 0.0))

    def test_missing_values_and_unknown_map_return_none(self):
        self.assertEqual(normalize_radar_coords(0, 0, "de_unknown"), (None, None))
        self.assertEqual(normalize_radar_coords(None, 1.0, "mirage"), (None, None))
        self.assertEqual(normalize_radar_coords(float("nan"), 1.0, "mirage"), (None, None))

    def test_out_of_bounds_point_is_kept_by_default_but_dropped_by_bounded_variant(self):
        far_x = -3230.0 - 10_000.0  # left of the radar image
        self.assertEqual(normalize_radar_coords(far_x, 1713.0, "mirage")[0] < 0, True)
        self.assertEqual(radar_coords_in_bounds(far_x, 1713.0, "mirage"), (None, None))

    def test_bounded_variant_rounds_to_four_places(self):
        self.assertEqual(radar_coords_in_bounds(-3230.0 + 1000.0, 1713.0, "mirage"), (0.1953, 0.0))


if __name__ == "__main__":
    unittest.main()
