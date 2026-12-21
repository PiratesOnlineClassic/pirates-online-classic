import unittest
from types import SimpleNamespace

from pirates.distributed.TargetManagerAI import TargetManagerAI


class TargetManagerAITests(unittest.TestCase):
    def make_manager(self, mapping=None, present=()):
        manager = TargetManagerAI.__new__(TargetManagerAI)
        manager.objectDict = dict(mapping or {})
        manager.air = SimpleNamespace(doId2do={obj.doId: obj for obj in present})
        manager.air.battleMgr = SimpleNamespace(calls=[], cleared=[])
        manager.air.battleMgr.updateTarget = lambda target_id, attackers: manager.air.battleMgr.calls.append(target_id)
        manager.air.battleMgr.clearAttacker = lambda target, attacker: manager.air.battleMgr.cleared.append((target.doId, attacker.doId))
        return manager

    def test_active_targets_skip_idle(self):
        target, attacker = SimpleNamespace(doId=1), SimpleNamespace(doId=2)
        manager = self.make_manager({1: [2], 3: []})
        manager.air = SimpleNamespace(battleMgr=manager.air.battleMgr, doId2do={})
        manager._ensureIndexes()
        manager._TargetManagerAI__updateTargets(SimpleNamespace(cont='cont'))
        self.assertEqual(manager.air.battleMgr.calls, [1])

    def test_reentrant_removal_is_safe(self):
        for remove_target in (False, True):
            target = SimpleNamespace(doId=1)
            attacker = SimpleNamespace(doId=2, b_setCurrentTarget=lambda _: None)
            manager = self.make_manager({1: [2]}, [target, attacker])
            manager._ensureIndexes()
            def update(target_id, attackers):
                if remove_target:
                    manager.removeTarget(target)
                else:
                    manager.removeAttacker(attacker, target)
            manager.air.battleMgr.updateTarget = update
            manager._TargetManagerAI__updateTargets(SimpleNamespace(cont='cont'))
            self.assertNotIn(1, manager.activeTargets)

    def test_reverse_clear_attacker(self):
        attacker = SimpleNamespace(doId=2, b_setCurrentTarget=lambda _: None)
        one, two = SimpleNamespace(doId=1), SimpleNamespace(doId=3)
        manager = self.make_manager({1: [2], 3: [2]}, [one, two])
        manager.clearAttacker(attacker)
        self.assertEqual(manager.objectDict, {1: [], 3: []})
        self.assertEqual(manager.attackerTargets, {})
        self.assertEqual(manager.activeTargets, set())

    def test_missing_attacker_cleanup(self):
        for method in ('removeTarget', 'clearTarget'):
            target = SimpleNamespace(doId=1)
            manager = self.make_manager({1: [2]})
            getattr(manager, method)(target)
            self.assertEqual(manager.attackerTargets, {})
            self.assertEqual(manager.activeTargets, set())

    def test_new_object_lazily_builds_indexes(self):
        manager = TargetManagerAI.__new__(TargetManagerAI)
        manager.objectDict = {1: [2], 3: []}
        manager._ensureIndexes()
        self.assertEqual(manager.activeTargets, {1})
        self.assertEqual(manager.attackerTargets, {2: {1}})


if __name__ == '__main__':
    unittest.main()
