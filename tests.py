import unittest

import bpy


class TestAddon(unittest.TestCase):
    def test_lux_probe_operators_exist(self):
        self.assertTrue(hasattr(bpy.ops.lux_sensor, 'add_lux_probe'))
        self.assertTrue(hasattr(bpy.ops.lux_sensor, 'measure_lux_selected'))
        self.assertTrue(hasattr(bpy.ops.lux_sensor, 'measure_lux_all'))

    def test_create_lux_probe(self):
        bpy.ops.lux_sensor.add_lux_probe()
        probe = bpy.context.object

        self.assertEqual(probe.type, 'EMPTY')
        self.assertIn('lux_sensor_probe', probe.keys())
        self.assertIn('lux_probe_settings', probe)

        bpy.ops.object.select_all(action='DESELECT')
        probe.select_set(True)
        bpy.ops.object.delete()


def run_tests():
    test_loader = unittest.TestLoader()
    test_loader.testMethodPrefix = "test"
    all_tests = test_loader.discover(".", pattern="test*")
    unittest.TextTestRunner(verbosity=1).run(all_tests)


if __name__ == "__main__":
    run_tests()
