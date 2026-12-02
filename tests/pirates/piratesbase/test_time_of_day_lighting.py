import builtins
import unittest
from unittest.mock import Mock, patch

from direct.directnotify.DirectNotifyGlobal import directNotify

with patch.object(builtins, 'directNotify', directNotify, create=True):
    from pirates.piratesbase import TimeOfDayManager as todModule

from pirates.piratesbase import PiratesGlobals, TODGlobals


class TimeOfDayLightingTests(unittest.TestCase):
    def makeManager(self, enhanced):
        manager = todModule.TimeOfDayManager.__new__(todModule.TimeOfDayManager)
        manager.enhancedLighting = enhanced
        manager.environment = TODGlobals.ENV_DEFAULT
        manager.fixedSky = True
        manager.skyGroup = Mock()
        manager.alight = Mock()
        manager.grassLight = Mock()
        manager.sunLight = Mock()
        manager.moonLight = Mock()
        manager.dlight = manager.sunLight
        manager.fog = Mock()
        manager.avatarShadowCaster = None
        return manager

    def assertColorScale(self, actual, original, scale):
        for index in range(3):
            self.assertAlmostEqual(actual[index], original[index] * scale, places=5)
        self.assertAlmostEqual(actual[3], original[3], places=5)

    def test_prepared_state_uses_directional_lighting_without_mutating_palette(self):
        state = PiratesGlobals.TOD_DAY
        ambient = TODGlobals.AmbientLightColors[TODGlobals.ENV_DEFAULT][state]
        directional = TODGlobals.DirectionalLightColors[TODGlobals.ENV_DEFAULT][state]
        originalAmbient = tuple(ambient)
        originalDirectional = tuple(directional)
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                manager = self.makeManager(enabled)
                manager.skyGroup.getLight.return_value = manager.sunLight
                with patch.object(todModule, 'render', Mock(), create=True):
                    manager._prepareState(state)
                self.assertColorScale(manager.alight.node().setColor.call_args.args[0],
                                      ambient, 0.85 if enabled else 1.0)
                self.assertColorScale(manager.sunLight.node().setColor.call_args.args[0],
                                      directional, 1.2 if enabled else 1.0)
        self.assertEqual(tuple(ambient), originalAmbient)
        self.assertEqual(tuple(directional), originalDirectional)

    def test_sun_moon_transition_uses_same_scaled_endpoints(self):
        manager = self.makeManager(True)
        manager.skyGroup.getLight.side_effect = [manager.sunLight, manager.moonLight]
        day = PiratesGlobals.TOD_DAY
        night = PiratesGlobals.TOD_NIGHT
        with patch.object(todModule, 'LerpFunctionInterval') as lerp, \
                patch.object(todModule, 'Parallel'):
            manager._transitionTimeOfDay(day, night, 10)

        calls = {call.kwargs['name']: call.kwargs for call in lerp.call_args_list}
        ambient = calls['TOD_aLightColor-%d']
        self.assertColorScale(ambient['fromData'],
                              TODGlobals.AmbientLightColors[TODGlobals.ENV_DEFAULT][day], 0.85)
        self.assertColorScale(ambient['toData'],
                              TODGlobals.AmbientLightColors[TODGlobals.ENV_DEFAULT][night], 0.85)
        sun = calls['TOD_dLightColorA-%d']
        moon = calls['TOD_dLightColorB-%d']
        self.assertColorScale(sun['fromData'],
                              TODGlobals.DirectionalLightColors[TODGlobals.ENV_DEFAULT][day], 1.2)
        self.assertColorScale(moon['toData'],
                              TODGlobals.DirectionalLightColors[TODGlobals.ENV_DEFAULT][night], 1.2)
        self.assertEqual(tuple(sun['toData']), (0, 0, 0, 0))
        self.assertEqual(tuple(moon['fromData']), (0, 0, 0, 0))


if __name__ == '__main__':
    unittest.main()
