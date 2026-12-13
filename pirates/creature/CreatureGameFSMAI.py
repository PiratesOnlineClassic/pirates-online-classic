from direct.directnotify.DirectNotifyGlobal import directNotify

from pirates.pirate.BattleNPCGameFSMAI import BattleNPCGameFSMAI
from pirates.battle import WeaponGlobals


class CreatureGameFSMAI(BattleNPCGameFSMAI):
    notify = directNotify.newCategory('CreatureGameFSMAI')

    def defaultFilter(self, request, args):
        # stationary creatures (such as the fly trap) are rooted to the ground,
        # instead of walking around they will just idle at their spawn point...
        if self.avatar.isStationary() and request in ['Patrol', 'Walk']:
            return ('Idle',) + tuple(args)

        return BattleNPCGameFSMAI.defaultFilter(self, request, args)

    def filterOff(self, request, args):
        # the creature's first state comes from the Off state, make sure that
        # request is filtered by our creature rules as well...
        return self.defaultFilter(request, args)

    def shouldFollowTarget(self, attackTarget):
        # stationary creatures never chase their attack target,
        # they will only attack the target when it is in range...
        if self.avatar.isStationary():
            return False

        return BattleNPCGameFSMAI.shouldFollowTarget(self, attackTarget)

    def _chooseNextAttack(self, task):
        if not self.avatar.isStationary():
            return BattleNPCGameFSMAI._chooseNextAttack(self, task)

        self.switchToTaunter()
        if not self.avatar.currentTarget:
            task.setDelay(WeaponGlobals.SHORT_DELAY)
            return task.again

        # since we cannot move closer to our target, only the skills that will
        # actually reach it are used; we wait for it to come back into range...
        return self._attackTarget(task, self.avatar.currentTarget)
