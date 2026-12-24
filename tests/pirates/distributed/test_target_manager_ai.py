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
        self.assertEqual(set(manager.activeTargets), set())

    def test_missing_attacker_cleanup(self):
        for method in ('removeTarget', 'clearTarget'):
            target = SimpleNamespace(doId=1)
            manager = self.make_manager({1: [2]})
            getattr(manager, method)(target)
            self.assertEqual(manager.attackerTargets, {})
            self.assertEqual(set(manager.activeTargets), set())

    def test_new_object_lazily_builds_indexes(self):
        manager = TargetManagerAI.__new__(TargetManagerAI)
        manager.objectDict = {1: [2], 3: []}
        manager._ensureIndexes()
        self.assertEqual(set(manager.activeTargets), {1})
        self.assertEqual({k: set(v) for k, v in manager.attackerTargets.items()}, {2: {1}})


if __name__ == '__main__':
    unittest.main()


def test_clear_target_preserves_reentrant_attacker_and_deterministic_order():
    from types import SimpleNamespace
    from pirates.distributed.TargetManagerAI import TargetManagerAI

    class _Obj:
        def __init__(self, doId, isNpc=True):
            self.doId = doId
            self.isNpc = isNpc
            self.currentTarget = 0
            self.gameFSM = SimpleNamespace(state='Idle')
        def b_setGameState(self, s):
            self.gameFSM.state = s
        def b_setCurrentTarget(self, tid):
            self.currentTarget = tid

    updated = []
    cleared = []
    air = SimpleNamespace(doId2do={}, dclassesByName={'TargetManagerAI': None})
    tm = TargetManagerAI(air)
    t1, t2, t3 = _Obj(10), _Obj(20), _Obj(30)
    a1, a2 = _Obj(1, isNpc=False), _Obj(2, isNpc=False)
    for o in (t1, t2, t3, a1, a2):
        air.doId2do[o.doId] = o

    def on_clear(target, attacker):
        cleared.append((target.doId, attacker.doId))
        if target.doId == 10 and attacker.doId == 1 and not tm.hasAttacker(2, 10):
            tm.addAttacker(a2, t1)

    air.battleMgr = SimpleNamespace(
        updateTarget=lambda tid, attackers: updated.append(tid),
        clearAttacker=on_clear,
    )
    for t in (t1, t2, t3):
        tm.addTarget(t)
    tm.addAttacker(a1, t1)
    tm.addAttacker(a1, t2)
    tm.addAttacker(a1, t3)

    # Deterministic update order matches activation order.
    tm._TargetManagerAI__updateTargets(SimpleNamespace(cont=1))
    assert updated == [10, 20, 30]

    # Reentrant addAttacker during clearTarget must keep t1 active.
    tm.clearTarget(t1)
    assert tm.hasAttacker(2, 10)
    assert 10 in tm.activeTargets

    # clearAttacker preserves deterministic target order.
    cleared.clear()
    tm.clearAttacker(a1)
    assert [tid for tid, _ in cleared] == [20, 30]


def test_preserves_target_registration_order_not_activation_order():
    from pirates.distributed.TargetManagerAI import TargetManagerAI
    from types import SimpleNamespace

    class _Obj:
        def __init__(self, doId, isNpc=True):
            self.doId = doId
            self.isNpc = isNpc
            self.currentTarget = 0
            self.gameFSM = SimpleNamespace(state='Idle')
        def b_setGameState(self, s):
            self.gameFSM.state = s
        def b_setCurrentTarget(self, tid):
            self.currentTarget = tid

    updated = []
    cleared = []
    air = SimpleNamespace(doId2do={}, dclassesByName={'TargetManagerAI': None})
    tm = TargetManagerAI(air)
    # Register in order 10 -> 20 -> 30.
    t1, t2, t3 = _Obj(10), _Obj(20), _Obj(30)
    a1 = _Obj(1, isNpc=False)
    for o in (t1, t2, t3, a1):
        air.doId2do[o.doId] = o
    air.battleMgr = SimpleNamespace(
        updateTarget=lambda tid, attackers: updated.append(tid),
        clearAttacker=lambda target, attacker: cleared.append((target.doId, attacker.doId)),
    )
    for t in (t1, t2, t3):
        tm.addTarget(t)

    # Activate out of registration order: 30, then 10, then 20.
    tm.addAttacker(a1, t3)
    tm.addAttacker(a1, t1)
    tm.addAttacker(a1, t2)

    tm._TargetManagerAI__updateTargets(SimpleNamespace(cont=1))
    assert updated == [10, 20, 30]

    # Deactivate 10 and reactivate it last: registration order [10, 20, 30] still holds.
    tm.removeAttacker(a1, t1)
    tm.addAttacker(a1, t1)
    updated.clear()
    tm._TargetManagerAI__updateTargets(SimpleNamespace(cont=1))
    assert updated == [10, 20, 30]

    # clearAttacker also processes targets in registration order [10, 20, 30].
    cleared.clear()
    tm.clearAttacker(a1)
    assert [tid for tid, _ in cleared] == [10, 20, 30]
    assert not tm.activeTargets
