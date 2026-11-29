"""Exercise client quest callbacks without loading game assets or libotp."""
import ast
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from direct.fsm import FSM
from direct.showbase.MessengerGlobal import messenger
from direct.task.Task import TaskManager
from panda3d.core import AsyncTaskManager, ClockObject, NodePath

from tests import REPO_ROOT


def methods(path, class_name, names, namespace):
    tree = ast.parse((REPO_ROOT / path).read_text())
    cls = next(node for node in tree.body
               if isinstance(node, ast.ClassDef) and node.name == class_name)
    selected = [node for node in cls.body
                if isinstance(node, ast.FunctionDef) and node.name in names]
    exec(compile(ast.Module(body=selected, type_ignores=[]), path, 'exec'), namespace)
    return {node.name: namespace[node.name] for node in selected}


class Tasks:
    def __init__(self):
        self.pending = {}

    def remove(self, name):
        self.pending.pop(name, None)

    def hasTaskNamed(self, name):
        return name in self.pending

    def doMethodLater(self, delay, callback, name, extraArgs=None):
        self.pending[name] = callback

    def tick(self):
        task = SimpleNamespace(done='done', again='again')
        for name, callback in list(self.pending.items()):
            if callback(task) != task.again:
                self.pending.pop(name, None)


class QuestAutoTriggerTests(unittest.TestCase):
    def setUp(self):
        self.tasks = Tasks()
        self.inventory = SimpleNamespace(getQuestList=lambda: self.quests)
        self.quests = [self.quest('tia', ['tia', 'companion'])]
        self.cr = SimpleNamespace(
            doId2do={},
            uidMgr=SimpleNamespace(uid2doId={'tia': 10, 'companion': 11}))
        namespace = {'taskMgr': self.tasks,
                     'QuestDB': SimpleNamespace(AUTO_TRIGGER_OBJ_EXISTS=0)}
        avatar_methods = methods('pirates/pirate/LocalPirate.py', 'LocalPirate',
                                 {'checkForAutoTrigger'}, namespace)
        Avatar = type('Avatar', (), avatar_methods)
        self.avatar = Avatar()
        self.avatar.getInventory = lambda: self.inventory
        self.avatar.getInventoryId = lambda: 50
        self.avatar.cr = self.cr
        self.avatar.doId = 100
        self.avatar.zombie = False
        self.avatar.notify = Mock()
        namespace['localAvatar'] = self.avatar
        namespace['base'] = SimpleNamespace(
            cr=SimpleNamespace(activeWorld=object()), localAvatar=self.avatar)
        interactive_tree = ast.parse(
            (REPO_ROOT / 'pirates/interact/InteractiveBase.py').read_text())
        interactive_cls = next(node for node in interactive_tree.body
                               if isinstance(node, ast.ClassDef))
        self.messenger = messenger
        namespace.update(FSM=FSM, messenger=self.messenger, PROXIMITY=0)
        namespace['base'].cr.interactionMgr = Mock()
        exec(compile(ast.Module(body=[interactive_cls], type_ignores=[]),
                     'InteractiveBase.py', 'exec'), namespace)
        Interactive = namespace['InteractiveBase']
        namespace['InteractiveBase'] = SimpleNamespace(InteractiveBase=Interactive)
        namespace['DistributedBattleNPC'] = SimpleNamespace(
            DistributedBattleNPC=SimpleNamespace(
                disable=Mock(), delete=Mock(), announceGenerate=Mock(),
                requestInteraction=Mock(), acceptInteraction=Mock(),
                rejectInteraction=Mock()))
        namespace['DistributedShopKeeper'] = SimpleNamespace(
            DistributedShopKeeper=SimpleNamespace(
                disable=Mock(), delete=Mock(), announceGenerate=Mock()))
        namespace['Townfolk'] = SimpleNamespace(Townfolk=SimpleNamespace(delete=Mock()))
        namespace['InventoryCategory'] = SimpleNamespace(QUESTS=1)
        namespace['PLocalizer'] = SimpleNamespace(InteractNamedTownfolk='%s')
        namespace['yieldThread'] = Mock()
        npc_methods = methods(
            'pirates/npc/DistributedNPCTownfolk.py', 'DistributedNPCTownfolk',
            {'autoTriggerCheck', 'handleQuestAutoTrigger', 'enterProximity',
             'exitProximity', 'questStateChanged', 'clearQuestAutoTrigger',
             'disable', 'delete', 'acceptInteraction', 'rejectInteraction',
             'requestInteraction', 'scheduleQuestAutoTriggerCheck',
             'retryQuestAutoTrigger', 'announceGenerate'}, namespace)
        self.npc = type('NPC', (Interactive,), npc_methods)()
        self.npc.doId = 10
        self.npc.uniqueName = lambda name: '%s-10' % name
        self.npc.getUniqueId = lambda: 'tia'
        self.npc.handleUseKey = Mock(side_effect=self.accept_request)
        self.npc.updateNametagQuestIcon = Mock()
        self.npc._autoTriggerEnabled = True
        self.npc._autoTriggerInProximity = False
        self.npc._autoTriggeredTasks = set()
        self.npc._autoTriggerPendingTask = None
        self.npc._autoTriggerRequestSent = False
        self.npc._autoTriggerRetryBlocked = False
        self.npc.allowInteract = True
        self.npc.hideProximityInfo = Mock()
        self.npc.proximityCollisionEnterEvent = 'enter-tia'
        self.npc.proximityCollisionExitEvent = 'exit-tia'
        self.npc.stopInteract = Mock()
        self.npc.stopBlink = Mock()
        self.npc.pendingDoMovie = None
        self.npc.confirmDialog = None
        self.npc.animIval = None
        self.npc.interactMode = 0
        self.npc.cancelInteraction = Mock()
        self.cr.doId2do[10] = self.npc
        self.namespace = namespace

    def accept_request(self):
        self.npc.requestInteraction(self.avatar.doId)
        self.npc.acceptInteraction()

    def enter_proximity(self):
        self.npc.enterProximity()
        self.tasks.tick()

    def use_real_lifecycle(self):
        namespace = self.namespace
        namespace.update(
            report=lambda *args, **kwargs: lambda method: method,
            END_INTERACT_EVENT='escape', USE_KEY_EVENT='shift',
            CFSpeech=1, CFTimeout=2,
            AvatarTypes=SimpleNamespace(Tailor=1, Tattoo=2, Jeweler=3, Barber=4))
        Interactive = namespace['InteractiveBase'].InteractiveBase
        distributed_methods = methods(
            'pirates/distributed/DistributedInteractive.py', 'DistributedInteractive',
            {'requestInteraction', 'acceptInteraction', 'rejectInteraction',
             'requestExit', 'refreshState'}, namespace)
        Distributed = type('DistributedInteractive', (Interactive,), distributed_methods)
        Reputation = type('DistributedReputationAvatar', (Distributed,), {})
        namespace['DistributedReputationAvatar'] = Reputation
        battle_methods = methods(
            'pirates/battle/DistributedBattleAvatar.py', 'DistributedBattleAvatar',
            {'requestInteraction'}, namespace)
        Battle = type('DistributedBattleAvatar', (Reputation,), battle_methods)
        BattleNPC = type('DistributedBattleNPC', (Battle,), {})
        namespace['DistributedBattleNPC'] = SimpleNamespace(DistributedBattleNPC=BattleNPC)
        npc_methods = methods(
            'pirates/npc/DistributedNPCTownfolk.py', 'DistributedNPCTownfolk',
            {'autoTriggerCheck', 'handleQuestAutoTrigger', 'enterProximity',
             'exitProximity', 'questStateChanged', 'clearQuestAutoTrigger',
             'acceptInteraction', 'rejectInteraction', 'requestInteraction',
             'scheduleQuestAutoTriggerCheck', 'retryQuestAutoTrigger',
             'triggerInteractShow', 'startInteract', 'stopInteract',
             'cancelInteraction', 'requestStopInteract', 'handleEndInteractKey',
             'endInteractMovie'}, namespace)
        NPC = type('DistributedNPCTownfolk', (BattleNPC,), npc_methods)
        attributes = self.npc.__dict__.copy()
        for name in ('handleUseKey', 'stopInteract', 'cancelInteraction'):
            attributes.pop(name, None)
        self.npc.ignoreAll()
        self.npc = NPC()
        self.npc.__dict__.update(attributes)
        self.npc.useKeyHandler = self.npc.handleUseKey
        avatar_methods = {'checkForAutoTrigger': self.avatar.checkForAutoTrigger.__func__}
        Avatar = type('LifecycleAvatar', (NodePath,), avatar_methods)
        avatar = Avatar('avatar')
        avatar.__dict__.update(self.avatar.__dict__)
        self.avatar = avatar
        namespace['localAvatar'] = avatar
        namespace['base'].localAvatar = avatar
        self.npc.cr = self.cr
        self.cr.doId2do[10] = self.npc
        namespace['base'].cr = self.cr
        self.cr.activeWorld = SimpleNamespace(handleUseKey=Mock(return_value=False))
        self.cr.currentCutscene = None
        self.cr.interactionMgr = Mock()
        self.cr.interactionMgr.getCurrentInteractive.return_value = None
        self.npc.sendUpdate = Mock()
        self.npc.notify = Mock()
        self.npc.isLocal = lambda: False
        self.npc.isBattleable = lambda: False
        self.npc.isDeleted = lambda: False
        self.npc.getHelpId = lambda: 0
        self.npc.showWaitingInfo = Mock()
        self.npc.hideWaitingInfo = Mock()
        self.npc.showUseInfo = Mock()
        self.npc.hideUseInfo = Mock()
        self.npc.setNameVisible = Mock()
        self.npc.setChatAbsolute = Mock()
        self.npc.avatarType = SimpleNamespace(isA=lambda kind: False)
        self.npc.cleanUpQuestDetails = Mock()
        self.npc.cleanUpQuestMenu = Mock()
        self.npc.interactGUI = None
        self.npc.respecMenuGUI = None
        self.npc.finishShopping = Mock()
        self.npc.playDialog = Mock()
        self.npc.interactAnim = None
        self.npc.animSet = 'default'
        self.npc.amUsingObj = None
        self.avatar.setSoloInteraction = Mock()
        self.avatar.b_setGameState = Mock()
        self.avatar.gameFSM = SimpleNamespace(defaultState='LandRoam')
        self.avatar.playRewardAnimation = False
        self.npc.hasProximityCollision = True
        self.scene = NodePath('scene')
        self.avatar.reparentTo(self.scene)
        self.npc.proximityCollisionNodePath = self.scene.attachNewNode('npc-proximity')
        self.npc.proximityCollisionNodePath.setScale(12)
        self.npc.accept('server-show', self.npc.triggerInteractShow)
        self.npc.accept('server-accept', self.npc.acceptInteraction)
        self.npc.accept('server-reject', self.npc.rejectInteraction)
        self.npc.accept('localAvatarQuestUpdate', self.npc.questStateChanged)
        self.npc.request('Idle')
        self.assertIs(BattleNPC.acceptInteraction, Distributed.acceptInteraction)
        self.assertIs(BattleNPC.requestInteraction, Battle.requestInteraction)
        self.assertIs(Reputation.requestInteraction, Distributed.requestInteraction)

    def request_count(self):
        return sum(call.args[0] == 'requestInteraction'
                   for call in self.npc.sendUpdate.call_args_list)

    def tearDown(self):
        self.npc.ignoreAll()

    def quest(self, quest_id, targets, trigger_type=0):
        task = SimpleNamespace(getAutoTriggerInfo=lambda: (trigger_type, targets))
        dna = SimpleNamespace(getTasks=lambda: [task])
        return SimpleNamespace(getQuestId=lambda: quest_id, getQuestDNA=lambda: dna)

    def ready(self):
        self.cr.doId2do[11] = object()

    def test_generation_ready_does_not_trigger_until_target_proximity(self):
        self.ready()
        self.npc.request('Idle')
        self.avatar.checkForAutoTrigger(10)
        self.npc.handleUseKey.assert_not_called()
        self.messenger.send('enter-another-npc', [object()])
        self.npc.handleUseKey.assert_not_called()
        self.messenger.send('enter-tia', [object()])
        self.tasks.tick()
        self.npc.handleUseKey.assert_called_once_with()
        self.assertEqual(self.npc.state, 'Proximity')
        self.messenger.send('exit-tia', [object()])
        self.assertFalse(self.npc._autoTriggerInProximity)
        self.assertEqual(self.npc.state, 'Idle')

    def test_near_avatar_waits_for_prerequisite_and_deduplicates(self):
        self.enter_proximity()
        self.npc.autoTriggerCheck()
        self.assertEqual(len(self.tasks.pending), 1)
        self.npc.handleUseKey.assert_not_called()
        self.ready()
        self.tasks.tick()
        self.npc.autoTriggerCheck()
        self.npc.questStateChanged('updated-quest')
        self.npc.exitProximity()
        self.enter_proximity()
        self.npc.handleUseKey.assert_called_once_with()
        self.assertEqual(self.tasks.pending, {})

    def test_prerequisite_arriving_after_exit_waits_for_reentry(self):
        self.enter_proximity()
        self.npc.exitProximity()
        self.ready()
        self.tasks.tick()
        self.npc.handleUseKey.assert_not_called()
        self.enter_proximity()
        self.npc.handleUseKey.assert_called_once_with()

    def test_quest_change_while_already_near_triggers_and_removal_cancels_retry(self):
        self.quests = []
        self.enter_proximity()
        self.quests = [self.quest('new', ['tia', 'companion'])]
        self.npc.questStateChanged()
        self.assertEqual(len(self.tasks.pending), 1)
        self.quests = []
        self.npc.questStateChanged()
        self.assertEqual(self.tasks.pending, {})
        self.ready()
        self.quests = [self.quest('new', ['tia'])]
        self.npc.questStateChanged()
        self.npc.questStateChanged()
        self.npc.handleUseKey.assert_called_once_with()
        self.quests = []
        self.npc.questStateChanged()
        self.quests = [self.quest('new', ['tia'])]
        self.npc.questStateChanged()
        self.assertEqual(self.npc.handleUseKey.call_count, 2)

    def test_unload_cancels_retry_and_stale_callback_is_harmless(self):
        self.enter_proximity()
        callback = next(iter(self.tasks.pending.values()))
        self.npc.disable()
        self.assertEqual(self.tasks.pending, {})
        self.ready()
        callback(SimpleNamespace(done='done'))
        self.npc.handleUseKey.assert_not_called()
        self.assertEqual(self.npc._autoTriggeredTasks, set())

    def test_delete_also_cancels_pending_retry(self):
        self.enter_proximity()
        self.npc.delete()
        self.assertEqual(self.tasks.pending, {})
        self.assertFalse(self.npc._autoTriggerEnabled)

    def test_unrelated_target_and_unknown_type_do_not_trigger(self):
        self.ready()
        self.quests = [self.quest('other', ['companion']),
                       self.quest('unknown', ['tia'], 999)]
        self.enter_proximity()
        self.npc.handleUseKey.assert_not_called()
        self.assertEqual(self.tasks.pending, {})

    def test_non_npc_retains_object_exists_behavior(self):
        obj = SimpleNamespace(getUniqueId=lambda: 'tia', handleUseKey=Mock())
        self.cr.doId2do[10] = obj
        self.ready()
        self.avatar.checkForAutoTrigger(10)
        obj.handleUseKey.assert_called_once_with()

    def test_multiple_ready_tasks_only_request_one_interaction(self):
        self.ready()
        first_task = SimpleNamespace(getAutoTriggerInfo=lambda: (0, ['tia']))
        next_task = SimpleNamespace(getAutoTriggerInfo=lambda: (0, ['tia']))
        self.quests[0].getQuestDNA().getTasks = lambda: [first_task, next_task]
        def request():
            self.npc.questStateChanged()
            self.npc.requestInteraction(self.avatar.doId)
        self.npc.handleUseKey.side_effect = request
        self.enter_proximity()
        self.npc.autoTriggerCheck()
        self.npc.handleUseKey.assert_called_once_with()
        self.assertEqual(self.npc._autoTriggeredTasks, set())
        self.npc.acceptInteraction()
        self.assertEqual(self.npc._autoTriggeredTasks, {('tia', 0)})
        self.npc.autoTriggerCheck()
        self.assertEqual(self.npc.handleUseKey.call_count, 2)
        self.npc.acceptInteraction()
        self.assertEqual(self.npc._autoTriggeredTasks, {('tia', 0), ('tia', 1)})

    def test_replaced_npc_does_not_retry_for_new_object(self):
        self.enter_proximity()
        self.cr.doId2do[10] = SimpleNamespace(handleUseKey=Mock())
        self.ready()
        self.tasks.tick()
        self.npc.handleUseKey.assert_not_called()
        self.assertEqual(self.tasks.pending, {})

    def test_disabled_interaction_does_not_consume_ready_quest(self):
        self.ready()
        self.npc.allowInteract = False
        self.enter_proximity()
        self.npc.handleUseKey.assert_not_called()
        self.npc.allowInteract = True
        self.npc.autoTriggerCheck()
        self.npc.handleUseKey.assert_called_once_with()

    def test_proximity_during_setup_is_remembered_until_announce_enables_trigger(self):
        self.ready()
        self.npc._autoTriggerEnabled = False
        self.npc.name = 'Tia'
        self.npc.canMove = True
        self.npc.getHelpId = lambda: 0
        self.npc.setName = Mock()

        def setup(**options):
            self.npc.request('Idle')
            self.messenger.send('enter-tia', [object()])
            self.assertTrue(self.npc._autoTriggerInProximity)
            self.npc.handleUseKey.assert_not_called()

        self.npc.setInteractOptions = setup
        self.npc.announceGenerate()
        self.npc.handleUseKey.assert_called_once_with()
        self.assertEqual(self.npc._autoTriggeredTasks, {('tia', 0)})

    def test_ineffective_use_key_does_not_consume_task_and_retries_when_ready(self):
        self.ready()
        self.npc.handleUseKey.side_effect = None
        self.enter_proximity()
        self.assertIsNone(self.npc._autoTriggerPendingTask)
        self.assertEqual(self.npc._autoTriggeredTasks, set())
        self.npc.autoTriggerCheck()
        self.npc.handleUseKey.assert_called_once_with()
        self.tasks.tick()
        self.assertEqual(self.npc.handleUseKey.call_count, 2)
        self.assertEqual(len(self.tasks.pending), 1)
        self.npc.handleUseKey.side_effect = self.accept_request
        self.tasks.tick()
        self.assertEqual(self.npc._autoTriggeredTasks, {('tia', 0)})
        self.assertEqual(self.tasks.pending, {})

    def test_server_rejection_retries_without_consuming_or_duplicate_requests(self):
        self.ready()
        self.npc.handleUseKey.side_effect = lambda: self.npc.requestInteraction(100)
        self.enter_proximity()
        self.npc.autoTriggerCheck()
        self.npc.handleUseKey.assert_called_once_with()
        self.assertEqual(self.npc._autoTriggeredTasks, set())
        base_npc = self.namespace['DistributedBattleNPC'].DistributedBattleNPC
        base_npc.rejectInteraction.side_effect = lambda npc: npc.enterProximity()
        self.npc.rejectInteraction()
        self.npc.handleUseKey.assert_called_once_with()
        self.assertEqual(len(self.tasks.pending), 1)
        self.tasks.tick()
        self.assertEqual(self.npc.handleUseKey.call_count, 2)
        self.npc.acceptInteraction()
        self.assertEqual(self.npc._autoTriggeredTasks, {('tia', 0)})

    def test_real_task_manager_keeps_retry_alive_across_multiple_missing_checks(self):
        self.use_real_lifecycle()
        manager = TaskManager()
        manager.mgr = AsyncTaskManager('quest-auto-trigger-test')
        clock = ClockObject()
        clock.setMode(ClockObject.MNonRealTime)
        clock.setDt(3.1)
        manager.setClock(clock)
        self.namespace['taskMgr'] = manager
        name = self.npc.uniqueName('autoTriggerCheck')
        try:
            self.messenger.send('enter-tia', [object()])
            self.assertEqual(self.npc.state, 'Proximity')
            for _ in range(3):
                clock.tick()
                manager.mgr.poll()
                self.assertTrue(manager.hasTaskNamed(name))
                self.assertEqual(self.request_count(), 0)
            self.ready()
            clock.tick()
            manager.mgr.poll()
            self.assertEqual(self.request_count(), 1)
            self.assertEqual(self.npc.state, 'Waiting')
            self.assertFalse(manager.hasTaskNamed(name))
        finally:
            manager.remove(name)

    def test_real_lifecycle_finishes_old_interaction_before_next_ready_task(self):
        self.ready()
        task = SimpleNamespace(getAutoTriggerInfo=lambda: (0, ['tia']))
        self.quests[0].getQuestDNA().getTasks = lambda: [task, task]
        self.use_real_lifecycle()
        self.messenger.send('enter-tia', [object()])
        self.assertEqual(self.npc.state, 'Proximity')
        self.assertEqual(self.request_count(), 0)
        self.tasks.tick()
        self.assertEqual(self.npc.state, 'Waiting')
        self.assertEqual(self.request_count(), 1)
        self.assertEqual(self.npc._autoTriggeredTasks, set())
        self.messenger.send('localAvatarQuestUpdate', [self.quests[0]])
        self.assertEqual(self.request_count(), 1)
        self.messenger.send('server-show', [0])
        self.messenger.send('server-accept')
        self.assertEqual(self.npc.state, 'Use')
        self.assertEqual(self.npc.interactMode, 1)
        self.assertEqual(self.npc._autoTriggeredTasks, {('tia', 0)})
        self.messenger.send('localAvatarQuestUpdate', [self.quests[0]])
        self.assertEqual(self.request_count(), 1)
        self.npc.finishShopping.side_effect = lambda: self.assertEqual(self.request_count(), 1)
        self.messenger.send('escape')
        self.assertEqual(self.npc.interactMode, 0)
        self.assertEqual(self.npc.state, 'Waiting')
        self.assertEqual(self.request_count(), 2)
        self.assertEqual(self.npc._autoTriggerPendingTask, ('tia', 1))
        self.messenger.send('server-show', [0])
        self.messenger.send('server-accept')
        self.assertEqual(self.npc._autoTriggeredTasks, {('tia', 0), ('tia', 1)})

    def test_real_lifecycle_rejection_then_acceptance(self):
        self.ready()
        self.use_real_lifecycle()
        self.messenger.send('enter-tia', [object()])
        self.tasks.tick()
        self.assertEqual(self.npc.state, 'Waiting')
        self.messenger.send('server-reject')
        self.assertEqual(self.npc.state, 'Proximity')
        self.assertEqual(self.request_count(), 1)
        self.assertEqual(self.npc._autoTriggeredTasks, set())
        self.assertEqual(len(self.tasks.pending), 1)
        self.messenger.send('localAvatarQuestUpdate', [self.quests[0]])
        self.assertEqual(self.request_count(), 1)
        self.tasks.tick()
        self.assertEqual(self.npc.state, 'Waiting')
        self.assertEqual(self.request_count(), 2)
        self.messenger.send('server-show', [0])
        self.messenger.send('server-accept')
        self.assertEqual(self.npc.state, 'Use')
        self.assertEqual(self.npc._autoTriggeredTasks, {('tia', 0)})

    def test_real_lifecycle_quest_update_after_finish_needs_no_collision_reentry(self):
        self.ready()
        self.use_real_lifecycle()
        self.messenger.send('enter-tia', [object()])
        self.tasks.tick()
        self.messenger.send('server-show', [0])
        self.messenger.send('server-accept')
        self.messenger.send('escape')
        self.assertEqual(self.npc.state, 'Proximity')
        self.assertEqual(self.npc.interactMode, 0)
        self.assertEqual(self.request_count(), 1)
        self.quests.append(self.quest('next', ['tia']))
        self.messenger.send('localAvatarQuestUpdate', [self.quests[1]])
        self.assertEqual(self.npc.state, 'Waiting')
        self.assertEqual(self.request_count(), 2)
        self.messenger.send('server-accept')
        self.messenger.send('server-show', [0])
        self.assertEqual(self.npc.state, 'Use')
        self.assertEqual(self.npc.interactMode, 1)
        self.assertEqual(self.npc._autoTriggeredTasks, {('tia', 0), ('next', 0)})


if __name__ == '__main__':
    unittest.main()
