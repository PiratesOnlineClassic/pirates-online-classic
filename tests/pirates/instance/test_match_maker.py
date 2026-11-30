import builtins
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from panda3d.core import loadPrcFile, loadPrcFileData

loadPrcFile('config/dev.prc')
loadPrcFileData('', 'audio-library-name null')
if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

# WeaponGlobals needs game resources which are not available to the tests...
sys.modules.setdefault('pirates.battle.WeaponGlobals', MagicMock())

from pirates.piratesbase import PLocalizer, PiratesGlobals
from pirates.world import GameTypeGlobals
from pirates.instance import DistributedMatchMakerUD as udModule
from pirates.instance.DistributedMatchMakerUD import DistributedMatchMakerUD
from pirates.instance.DistributedMatchMakerAI import DistributedMatchMakerAI
from pirates.distributed.PiratesInternalRepository import PiratesInternalRepository
from otp.distributed.NetMessenger import NetMessenger
from otp.distributed.OTPInternalRepository import OTPInternalRepository
from pirates.piratesgui.LookoutRequestLVL1 import LookoutRequestLVL1
from pirates.piratesgui import PiratesGuiGlobals

PVP = PiratesGlobals.GAME_TYPE_PVP
PG = PiratesGlobals.GAME_TYPE_PG
TM = PiratesGlobals.GAME_TYPE_TM
BATTLE = PiratesGlobals.GAME_STYLE_BATTLE
TEAM_BATTLE = PiratesGlobals.GAME_STYLE_TEAM_BATTLE
BLACKJACK = PiratesGlobals.GAME_STYLE_BLACKJACK

SHARD_A = 1000
SHARD_B = 2000


def option(optionId, value):
    return [str(optionId), str(value)]


class MatchMakerUDTests(unittest.TestCase):

    def setUp(self):
        self.air = SimpleNamespace(netMessenger=Mock(), getAvatarIdFromSender=Mock(return_value=0),
            dclassesByName=MagicMock(), systemMessage=Mock())
        self.mm = DistributedMatchMakerUD(self.air)
        self.mm.MinPlayersOverride = 0
        self.mm.WantCrossDistrict = True
        self.sent = []
        self.mm.sendUpdateToAvatar = lambda avatarId, fieldName, args: self.sent.append(
            (avatarId, fieldName, args))

    def tearDown(self):
        for match in list(self.mm.matches.values()):
            match.cleanup()

    def sentTo(self, avatarId, fieldName):
        return [args for (doId, name, args) in self.sent if doId == avatarId and name == fieldName]

    def request(self, avatarId, gameType=BATTLE, gameCategory=PVP, options=[], shardId=SHARD_A):
        self.mm.requestActivity(avatarId, gameType, gameCategory, options, [], shardId, 2)

    def fromAvatar(self, avatarId):
        self.air.getAvatarIdFromSender.return_value = avatarId

    def getOnlyMatch(self):
        self.assertEqual(len(self.mm.matches), 1)
        return list(self.mm.matches.values())[0]

    def test_request_is_queued_and_accepted(self):
        self.request(1)
        self.assertIn(1, self.mm.requests)
        self.assertEqual(self.sentTo(1, 'requestActivityAccepted'), [[]])
        self.assertEqual(self.mm.matches, {})
        self.air.systemMessage.assert_not_called()

    def test_unsupported_activity_fails(self):
        self.request(1, gameCategory=PiratesGlobals.GAME_TYPE_HSA)
        self.assertNotIn(1, self.mm.requests)
        self.assertEqual(self.sentTo(1, 'lookoutMatchFailed'), [[False]])
        self.assertEqual(self.air.systemMessage.call_count, 1)
        self.air.systemMessage.assert_called_with(
            PLocalizer.LookoutUnsupportedActivity, self.mm.GetPuppetConnectionChannel(1))

    def test_unsupported_mode_fails_with_reason(self):
        self.request(1, gameType=999)
        self.assertNotIn(1, self.mm.requests)
        self.assertEqual(self.sentTo(1, 'lookoutMatchFailed'), [[False]])
        self.assertEqual(self.air.systemMessage.call_count, 1)
        self.air.systemMessage.assert_called_with(
            PLocalizer.LookoutUnsupportedMode, self.mm.GetPuppetConnectionChannel(1))

    def test_free_player_cannot_request_paid_game(self):
        self.mm.requestActivity(1, TEAM_BATTLE, PVP, [], [], SHARD_A, 1)
        self.assertNotIn(1, self.mm.requests)
        self.assertEqual(self.sentTo(1, 'lookoutMatchFailed'), [[False]])
        self.assertEqual(self.air.systemMessage.call_count, 1)
        self.air.systemMessage.assert_called_with(
            PLocalizer.LookoutAccessDenied, self.mm.GetPuppetConnectionChannel(1))

    def test_battle_match_found_joined_and_created(self):
        self.request(1)
        self.request(2, shardId=SHARD_B)
        match = self.getOnlyMatch()
        self.assertEqual(match.state, 'Joining')
        self.assertEqual(self.sentTo(1, 'lookoutMatchFound'), [[PiratesGlobals.LOOKOUT_JOIN_TIMEOUT, match.matchId]])
        self.assertEqual(self.sentTo(2, 'lookoutMatchFound'), [[PiratesGlobals.LOOKOUT_JOIN_TIMEOUT, match.matchId]])

        self.fromAvatar(1)
        self.mm.requestJoin(match.matchId)
        self.air.netMessenger.send.assert_not_called()
        self.fromAvatar(2)
        self.mm.requestJoin(match.matchId)
        self.assertEqual(match.state, 'Creating')
        self.air.netMessenger.send.assert_called_once_with('matchMakerCreateMatch',
            [SHARD_A, match.matchId, PVP, BATTLE, [], [[1], [2]]])

        self.mm.instanceCreated(match.matchId, SHARD_A, 5000)
        self.assertEqual(match.state, 'Playing')
        self.assertEqual(self.mm.requests, {})

        self.mm.instanceRemoved(match.matchId, SHARD_A, 5000)
        self.assertEqual(self.mm.matches, {})
        self.air.systemMessage.assert_not_called()

    def test_stale_match_id_is_ignored(self):
        self.request(1)
        self.request(2)
        match = self.getOnlyMatch()
        self.fromAvatar(1)
        self.mm.requestJoin(match.matchId + 100)
        self.assertEqual(match.joined, [])

    def test_min_players_option_is_respected(self):
        self.request(1, options=[option(GameTypeGlobals.GAME_OPTION_MIN_PLAYERS, 3)])
        self.request(2)
        self.assertEqual(self.mm.matches, {})
        self.request(3)
        self.assertEqual(sorted(self.getOnlyMatch().getAvatarIds()), [1, 2, 3])

    def test_skip_with_restart_requeues_everyone(self):
        self.request(1)
        self.request(2)
        match = self.getOnlyMatch()
        self.fromAvatar(1)
        self.mm.skipJoin(match.matchId, False)

        # the match is no longer viable, the other avatar is sent back to searching
        self.assertEqual(self.sentTo(2, 'lookoutMatchFailed'), [[True]])
        self.assertEqual(self.mm.matches, {})
        self.assertIn(1, self.mm.requests)
        self.assertIn(2, self.mm.requests)
        self.assertEqual(self.mm.requests[1].matchId, 0)
        self.assertGreater(self.mm.requests[1].skipUntil, 0)
        self.air.systemMessage.assert_called_once_with(
            PLocalizer.LookoutTooFewPlayers, self.mm.GetPuppetConnectionChannel(2))

    def test_skip_with_clear_removes_request(self):
        self.request(1)
        self.request(2)
        match = self.getOnlyMatch()
        self.fromAvatar(2)
        self.mm.skipJoin(match.matchId, True)
        self.assertNotIn(2, self.mm.requests)
        self.assertEqual(self.sentTo(1, 'lookoutMatchFailed'), [[True]])

    def test_join_timeout_drops_idle_avatars(self):
        self.request(1)
        self.request(2, options=[option(GameTypeGlobals.GAME_OPTION_MIN_PLAYERS, 3)])
        self.assertEqual(self.mm.matches, {})
        self.request(3)
        match = self.getOnlyMatch()
        self.fromAvatar(1)
        self.mm.requestJoin(match.matchId)
        self.fromAvatar(2)
        self.mm.requestJoin(match.matchId)

        match._LookoutMatch__joinTimedOut(None)
        self.assertEqual(self.sentTo(3, 'lookoutMatchFailed'), [[False]])
        self.air.systemMessage.assert_any_call(
            PLocalizer.LookoutJoinTimeout, self.mm.GetPuppetConnectionChannel(3))
        self.assertNotIn(3, self.mm.requests)

        # avatar 2 wanted at least 3 players, the others go back to searching...
        self.assertEqual(match.state, 'Off')
        self.assertEqual(self.sentTo(1, 'lookoutMatchFailed'), [[True]])
        self.assertEqual(self.mm.requests[1].matchId, 0)

    def test_join_timeout_continues_viable_match(self):
        self.request(1)
        self.request(2, options=[option(GameTypeGlobals.GAME_OPTION_MIN_PLAYERS, 3)])
        self.request(3)
        match = self.getOnlyMatch()
        match.requests[1].options = []
        for avatarId in (1, 2):
            self.fromAvatar(avatarId)
            self.mm.requestJoin(match.matchId)

        match._LookoutMatch__joinTimedOut(None)
        self.assertEqual(match.state, 'Creating')
        self.assertEqual(self.sentTo(3, 'lookoutMatchFailed'), [[False]])

    def test_failed_creation_requeues(self):
        self.request(1)
        self.request(2)
        match = self.getOnlyMatch()
        for avatarId in (1, 2):
            self.fromAvatar(avatarId)
            self.mm.requestJoin(match.matchId)

        self.mm.instanceCreated(match.matchId, SHARD_A, 0)
        self.assertEqual(self.sentTo(1, 'lookoutMatchFailed'), [[True]])
        self.assertEqual(self.mm.requests[1].matchId, 0)
        self.assertEqual(self.air.systemMessage.call_count, 2)
        self.air.systemMessage.assert_any_call(
            PLocalizer.LookoutCreateFailed, self.mm.GetPuppetConnectionChannel(1))

    def test_creation_timeout_reports_reason_and_requeues(self):
        self.request(1)
        self.request(2)
        match = self.getOnlyMatch()
        for avatarId in (1, 2):
            self.fromAvatar(avatarId)
            self.mm.requestJoin(match.matchId)

        match._LookoutMatch__createTimedOut(None)
        self.assertEqual(self.sentTo(1, 'lookoutMatchFailed'), [[True]])
        self.assertEqual(self.mm.requests[1].matchId, 0)
        self.assertEqual(self.air.systemMessage.call_count, 2)
        self.air.systemMessage.assert_any_call(
            PLocalizer.LookoutCreateTimeout, self.mm.GetPuppetConnectionChannel(1))

    def test_cancel_request(self):
        self.request(1)
        self.fromAvatar(1)
        self.mm.cancelRequest(0)
        self.assertNotIn(1, self.mm.requests)
        self.air.systemMessage.assert_not_called()
        self.assertEqual(self.sentTo(1, 'lookoutMatchFailed'), [])

    def test_avatar_left_district(self):
        self.request(1)
        self.mm.handleAvatarLeft(1, SHARD_B)
        self.assertIn(1, self.mm.requests)
        self.mm.handleAvatarLeft(1, SHARD_A)
        self.assertNotIn(1, self.mm.requests)

    def test_parlor_game_matches_immediately(self):
        self.request(1, gameType=BLACKJACK, gameCategory=PG)
        match = self.getOnlyMatch()
        self.fromAvatar(1)
        self.mm.requestJoin(match.matchId)
        self.mm.instanceCreated(match.matchId, SHARD_A, 7000)
        self.assertEqual(self.mm.matches, {})
        self.assertEqual(self.mm.requests, {})

    def test_party_waits_for_invitees_and_stays_together(self):
        vip = option(GameTypeGlobals.GAME_OPTION_VIP_PASS, 1)
        desired = option(GameTypeGlobals.GAME_OPTION_DESIRED_PLAYERS, '1,2')
        self.request(1, gameType=TEAM_BATTLE, options=[vip, desired])
        self.request(3, gameType=TEAM_BATTLE)
        self.request(4, gameType=TEAM_BATTLE)
        self.assertEqual(self.mm.matches, {})

        self.request(2, gameType=TEAM_BATTLE, options=[vip, desired])
        match = self.getOnlyMatch()
        teams = match.getTeams()
        self.assertEqual(len(teams), 2)
        self.assertIn(sorted([1, 2]), [sorted(team) for team in teams])

    def test_pvp_challenge_places_invited_opponent_on_other_team(self):
        vip = option(GameTypeGlobals.GAME_OPTION_VIP_PASS, 1)
        desired = option(GameTypeGlobals.GAME_OPTION_DESIRED_PLAYERS, '1,2,3')
        opponents = option(GameTypeGlobals.GAME_OPTION_CREW_INFO, '3')
        self.request(1, gameType=TEAM_BATTLE, options=[vip, desired])
        self.request(2, gameType=TEAM_BATTLE, options=[vip, desired, opponents])
        self.request(3, gameType=TEAM_BATTLE, options=[vip, desired, opponents])
        self.request(4, gameType=TEAM_BATTLE)
        teams = self.getOnlyMatch().getTeams()
        self.assertTrue(any(1 in team and 2 in team and 3 not in team for team in teams))
        self.assertTrue(any(3 in team and 1 not in team for team in teams))

    def test_invite_roster_finds_online_friends_and_guildmates_and_limits_party(self):
        friends = Mock()
        friends.isOnline.side_effect = lambda avatarId: avatarId in (2, 3, 4, 5)
        friends.getFriendIds.return_value = [2, 4, 6]
        guildDb = Mock()
        guildDb.getAvatarGuildId.return_value = 10
        guildDb.getGuild.return_value = {'members': [[1, 'Leader', 0], [3, 'Mate', 0], [5, 'Mate', 0],
                                                   [7, 'Offline', 0]]}
        self.air.avatarFriendsManager = friends
        self.air.guildManager = SimpleNamespace(db=guildDb)
        self.mm.handleResolveInviteRoster(SHARD_A, 8, 1,
            [PiratesGlobals.LOOKOUT_INVITE_FRIENDS, PiratesGlobals.LOOKOUT_INVITE_GUILD],
            [1, 2, 8], [2, 9], PVP, BATTLE, [option(GameTypeGlobals.GAME_OPTION_MAX_PLAYERS, 4)])
        self.air.netMessenger.send.assert_called_once_with('lookoutInviteRoster',
            [SHARD_A, 8, 1, [2, 4, 3], 3])

    def test_treasure_map_requires_party(self):
        self.request(1, gameType=PiratesGlobals.GAME_STYLE_TM_BLACK_PEARL, gameCategory=TM)
        self.assertNotIn(1, self.mm.requests)
        self.assertEqual(self.sentTo(1, 'lookoutMatchFailed'), [[False]])
        self.air.systemMessage.assert_called_once_with(
            PLocalizer.LookoutPartyRequired, self.mm.GetPuppetConnectionChannel(1))

    def test_missing_party_leader_timeout_reports_reason(self):
        vip = option(GameTypeGlobals.GAME_OPTION_VIP_PASS, 99)
        self.request(1, options=[vip])
        self.mm.requests[1].timestamp -= self.mm.PartyTimeout + 1
        self.mm.findMatches()

        self.assertNotIn(1, self.mm.requests)
        self.assertEqual(self.sentTo(1, 'lookoutMatchFailed'), [[False]])
        self.air.systemMessage.assert_called_once_with(
            PLocalizer.LookoutPartyLeaderTimeout, self.mm.GetPuppetConnectionChannel(1))

    def test_treasure_map_party_hosted_by_leader(self):
        vip = option(GameTypeGlobals.GAME_OPTION_VIP_PASS, 1)
        desired = option(GameTypeGlobals.GAME_OPTION_DESIRED_PLAYERS, '1,2')
        tm = option(GameTypeGlobals.GAME_OPTION_TM_ID, 99)
        self.request(2, gameType=0, gameCategory=TM, options=[vip, desired], shardId=SHARD_B)
        self.request(1, gameType=0, gameCategory=TM, options=[vip, desired, tm], shardId=SHARD_A)
        match = self.getOnlyMatch()
        for avatarId in (1, 2):
            self.fromAvatar(avatarId)
            self.mm.requestJoin(match.matchId)

        self.air.netMessenger.send.assert_called_once_with('matchMakerCreateMatch',
            [SHARD_A, match.matchId, TM, 0, [vip, desired, tm], [[2, 1]]])

    def test_treasure_map_invitation_timeout_does_not_start_alone(self):
        vip = option(GameTypeGlobals.GAME_OPTION_VIP_PASS, 1)
        desired = option(GameTypeGlobals.GAME_OPTION_DESIRED_PLAYERS, '1,2')
        self.request(1, gameType=0, gameCategory=TM, options=[vip, desired])
        self.mm.requests[1].timestamp -= self.mm.PartyTimeout + 1
        self.mm.findMatches()
        self.assertNotIn(1, self.mm.requests)
        self.assertEqual(self.mm.matches, {})
        self.assertEqual(self.sentTo(1, 'lookoutMatchFailed'), [[False]])

    def test_match_chance_feedback(self):
        self.request(1, gameType=TEAM_BATTLE)
        self.request(2, gameType=TEAM_BATTLE)
        self.mm.sendFeedback()
        self.assertEqual(self.sentTo(1, 'lookoutFeedback'), [[33]])

        # unchanged chances are not sent again
        self.mm.sendFeedback()
        self.assertEqual(len(self.sentTo(1, 'lookoutFeedback')), 1)


class LookoutInviteClientTests(unittest.TestCase):

    def test_expired_invite_closes_prompt_and_clears_invite(self):
        prompt = Mock()
        page = SimpleNamespace(invited=[TM, 0, []], confirmMsg=prompt, TimerDisplay={},
            updateMode=Mock())
        page.invitedTimedOut = lambda: LookoutRequestLVL1.invitedTimedOut(page)
        LookoutRequestLVL1.expireInvite(page)
        self.assertIsNone(page.invited)
        self.assertIsNone(page.confirmMsg)
        prompt.messageDone.assert_called_once_with(quick=True)
        page.updateMode.assert_called_once_with(PiratesGuiGlobals.REQUEST_CAT_MODE)

    def test_failed_invitation_stops_search(self):
        page = SimpleNamespace(currMode=PiratesGuiGlobals.INVITE_ACCEPTED_MODE,
            searchParams={}, setSearchActive=Mock(), updateMode=Mock(),
            guiMgr=SimpleNamespace(messageStack=Mock()), confirmMsg=None, invitedTimedOut=Mock())
        with patch.object(builtins, 'localAvatar', Mock(), create=True):
            LookoutRequestLVL1.matchFailed(page, False)
        page.setSearchActive.assert_called_once_with(False)
        page.updateMode.assert_not_called()
        page.guiMgr.messageStack.addTextMessage.assert_called_once()

    def test_failed_match_with_restart_returns_to_search(self):
        prompt = Mock()
        page = SimpleNamespace(currMode=PiratesGuiGlobals.REQUEST_JOIN_MODE,
            searchParams={'cat': 'PvP'}, setSearchActive=Mock(), updateMode=Mock(),
            guiMgr=SimpleNamespace(messageStack=Mock()), confirmMsg=prompt, invitedTimedOut=Mock())
        with patch.object(builtins, 'localAvatar', Mock(), create=True):
            LookoutRequestLVL1.matchFailed(page, True)
        page.setSearchActive.assert_not_called()
        page.updateMode.assert_called_once_with(PiratesGuiGlobals.SEARCH_MODE)
        page.guiMgr.messageStack.addTextMessage.assert_called_once_with(
            PLocalizer.LookoutFailedMsg, icon=('lookout', None))
        prompt.messageDone.assert_called_once_with()
        self.assertIsNone(page.confirmMsg)

    def test_invited_player_without_map_receives_no_map_options(self):
        def style(category, gameType, callback):
            callback({999: {'options': {'other': 'value'}}})
            return {}

        with patch.dict(GameTypeGlobals.GameTypes, {TM: {'style': style}}):
            callback = Mock()
            GameTypeGlobals.getGameOptions(TM, 0, callback)
        callback.assert_called_once_with({})

class FakeAvatar:

    def __init__(self, doId, name='Pirate', guildId=0):
        self.doId = doId
        self.name = name
        self.guildId = guildId
        self.gameAccess = 2
        self.parent = None
        self.bandId = (0, 0)
        self.d_lookoutMatchFailed = Mock()
        self.d_requestInvitesResp = Mock()

    def getName(self):
        return self.name

    def getGuildId(self):
        return self.guildId

    def getBandId(self):
        return self.bandId

    def getFriendsList(self):
        return []

    def getInventory(self):
        return SimpleNamespace(getShipDoIdList=lambda: [55])

    def getDeleteEvent(self):
        return 'distObjDelete-%d' % self.doId

    def getParentObj(self):
        return self.parent


class MatchMakerAITests(unittest.TestCase):

    def setUp(self):
        self.air = SimpleNamespace(
            netMessenger=Mock(),
            districtId=SHARD_A,
            ourChannel=12345,
            doId2do={},
            teleportMgr=Mock(avatar2fsm={}),
            pvpManager=Mock(),
            bandManager=Mock(),
            setAI=Mock(),
            systemMessage=Mock(),
            dclassesByName=MagicMock())
        self.air.pvpManager.isAvatarInPVP.return_value = False
        self.air.bandManager.doId = 111
        self.mm = DistributedMatchMakerAI(self.air)
        self.mm.doId = 4700
        self.mm.sendUpdate = Mock()
        self.mm.sendUpdateToAvatar = Mock()

    def tearDown(self):
        self.mm.ignoreAll()
        for requestId in list(self.mm.pendingInvites):
            taskMgr.remove(self.mm.getInviteTaskName(requestId))
        for matchId in list(self.mm.matchSetups.keys()):
            taskMgr.remove(self.mm.getArrivalTaskName(matchId))

    def addAvatar(self, doId, **kwargs):
        avatar = FakeAvatar(doId, **kwargs)
        self.air.doId2do[doId] = avatar
        return avatar

    def test_request_activity_forwards_to_uberdog(self):
        avatar = self.addAvatar(1)
        self.mm.requestActivity(avatar, BATTLE, PVP, [], [55, 66])
        self.mm.sendUpdate.assert_called_once_with('requestActivity', [1, BATTLE, PVP, [], [55],
            SHARD_A, 2])

        messenger.send(avatar.getDeleteEvent())
        self.air.netMessenger.send.assert_called_once_with('matchMakerAvatarLeft', [1, SHARD_A])

    def test_request_activity_refused_while_in_pvp(self):
        avatar = self.addAvatar(1)
        self.air.pvpManager.isAvatarInPVP.return_value = True
        self.mm.requestActivity(avatar, BATTLE, PVP, [], [])
        self.mm.sendUpdate.assert_not_called()
        avatar.d_lookoutMatchFailed.assert_called_once_with(False)
        self.assertEqual(self.air.systemMessage.call_count, 1)
        self.air.systemMessage.assert_called_with(
            PLocalizer.LookoutRequestBusy, self.mm.GetPuppetConnectionChannel(1))

    def test_request_invites_refused_while_teleporting(self):
        avatar = self.addAvatar(1)
        self.air.teleportMgr.avatar2fsm[1] = object()
        self.mm.requestInvites(avatar, [PiratesGlobals.LOOKOUT_INVITE_CREW], PVP, BATTLE, [], [])

        avatar.d_requestInvitesResp.assert_called_once_with([], 1)
        self.air.systemMessage.assert_called_once_with(
            PLocalizer.LookoutRequestBusy, self.mm.GetPuppetConnectionChannel(1))
        self.air.netMessenger.send.assert_not_called()
        self.assertEqual(self.mm.pendingInvites, {})

    def test_request_invites_crew(self):
        avatar = self.addAvatar(1, name='Jack')
        self.air.bandManager.getBandMemberIds.return_value = [1, 2, 3]
        options = [option(GameTypeGlobals.GAME_OPTION_VIP_PASS, 1)]
        self.mm.requestInvites(avatar, [PiratesGlobals.LOOKOUT_INVITE_CREW], PVP, TEAM_BATTLE, options, [])
        self.air.netMessenger.send.assert_called_once_with('lookoutResolveInviteRoster',
            [SHARD_A, 1, 1, [PiratesGlobals.LOOKOUT_INVITE_CREW], [1, 2, 3], [], PVP, TEAM_BATTLE, options])
        self.mm.handleInviteRoster(SHARD_A, 1, 1, [2, 3], 0)

        inviteOptions = [option(GameTypeGlobals.GAME_OPTION_VIP_PASS, 1),
            option(GameTypeGlobals.GAME_OPTION_DESIRED_PLAYERS, '1,2,3')]
        self.mm.sendUpdateToAvatar.assert_any_call(2, 'requestLookoutInvite', [1, 'Jack', PVP,
            TEAM_BATTLE, inviteOptions])
        self.mm.sendUpdateToAvatar.assert_any_call(3, 'requestLookoutInvite', [1, 'Jack', PVP,
            TEAM_BATTLE, inviteOptions])
        avatar.d_requestInvitesResp.assert_called_once_with([2, 3], 0)

    def test_request_invites_skips_busy_avatars(self):
        avatar = self.addAvatar(1)
        self.addAvatar(2)
        self.air.teleportMgr.avatar2fsm[2] = object()
        self.mm.requestInvites(avatar, [PiratesGlobals.LOOKOUT_INVITE_NONE], PVP, BATTLE, [], [2])
        self.mm.handleInviteRoster(SHARD_A, 1, 1, [2], 0)
        self.mm.sendUpdateToAvatar.assert_not_called()
        avatar.d_requestInvitesResp.assert_called_once_with([], 1)

    def test_pvp_challenge_marks_explicit_invitee_as_opponent(self):
        avatar = self.addAvatar(1)
        self.mm.requestInvites(avatar, [PiratesGlobals.LOOKOUT_INVITE_NONE], PVP, TEAM_BATTLE, [], [2])
        self.mm.handleInviteRoster(SHARD_A, 1, 1, [2], 0)
        inviteOptions = [option(GameTypeGlobals.GAME_OPTION_VIP_PASS, 1),
                         option(GameTypeGlobals.GAME_OPTION_DESIRED_PLAYERS, '1,2'),
                         option(GameTypeGlobals.GAME_OPTION_CREW_INFO, '2')]
        self.mm.sendUpdateToAvatar.assert_called_once_with(2, 'requestLookoutInvite',
            [1, 'Pirate', PVP, TEAM_BATTLE, inviteOptions])

    def test_remote_crew_lookup_and_stale_response(self):
        avatar = self.addAvatar(1)
        avatar.bandId = (222, 42)
        self.mm.requestInvites(avatar, [PiratesGlobals.LOOKOUT_INVITE_CREW], PVP, TEAM_BATTLE, [], [])
        self.air.netMessenger.send.assert_called_once_with('lookoutInviteCrewLookup',
            [SHARD_A, 1, 1, 222, 42])
        self.mm.handleInviteCrewResult(SHARD_B, 1, 1, 222, 42, [1, 2])
        self.assertEqual(self.air.netMessenger.send.call_count, 1)
        self.mm.handleInviteCrewResult(SHARD_A, 1, 1, 222, 42, [1, 2])
        self.air.netMessenger.send.assert_called_with('lookoutResolveInviteRoster',
            [SHARD_A, 1, 1, [PiratesGlobals.LOOKOUT_INVITE_CREW], [1, 2], [], PVP, TEAM_BATTLE, []])
        self.mm.handleInviteRoster(SHARD_A, 1, 1, [2], 0)
        avatar.d_requestInvitesResp.assert_called_once_with([2], 0)

    def test_remote_crew_lookup_checks_membership(self):
        band = Mock()
        band.getMember.return_value = None
        self.air.bandManager.getBand.return_value = band
        self.mm.handleInviteCrewLookup(SHARD_B, 7, 1, 111, 42)
        self.air.netMessenger.send.assert_called_once_with('lookoutInviteCrewResult',
            [SHARD_B, 7, 1, 111, 42, []])
        band.getMember.return_value = object()
        band.getMemberIds.return_value = [1, 2]
        self.mm.handleInviteCrewLookup(SHARD_B, 8, 1, 111, 42)
        self.air.netMessenger.send.assert_called_with('lookoutInviteCrewResult',
            [SHARD_B, 8, 1, 111, 42, [1, 2]])

    def test_invite_lookup_timeout_and_superseded_request(self):
        avatar = self.addAvatar(1)
        self.mm.requestInvites(avatar, [PiratesGlobals.LOOKOUT_INVITE_NONE], PVP, BATTLE, [], [2])
        self.mm.requestInvites(avatar, [PiratesGlobals.LOOKOUT_INVITE_NONE], PVP, BATTLE, [], [3])
        self.mm.handleInviteRoster(SHARD_A, 1, 1, [2], 0)
        avatar.d_requestInvitesResp.assert_not_called()
        self.air.systemMessage.assert_not_called()
        self.mm._DistributedMatchMakerAI__inviteLookupTimedOut(2)
        avatar.d_requestInvitesResp.assert_called_once_with([], 1)
        self.assertEqual(self.air.systemMessage.call_count, 1)
        self.air.systemMessage.assert_called_with(
            PLocalizer.LookoutInviteLookupTimeout, self.mm.GetPuppetConnectionChannel(1))
        self.mm.handleInviteRoster(SHARD_A, 2, 1, [3], 0)
        avatar.d_requestInvitesResp.assert_called_once_with([], 1)
        self.air.systemMessage.assert_called_once()

    def test_cancel_pending_invitation_ignores_late_roster(self):
        avatar = self.addAvatar(1)
        self.mm.requestInvites(avatar, [PiratesGlobals.LOOKOUT_INVITE_NONE], PVP, BATTLE, [], [2])
        self.mm.handleCancelInvites(1)
        self.mm.handleInviteRoster(SHARD_A, 1, 1, [2], 0)
        avatar.d_requestInvitesResp.assert_not_called()
        self.mm.sendUpdateToAvatar.assert_not_called()
        self.air.systemMessage.assert_not_called()

    def test_remote_crew_invites_through_registered_network_messages(self):
        names = []
        repository = SimpleNamespace(_registerInternalNetMessage=names.append)
        with patch.object(OTPInternalRepository, '_registerNetMessages'):
            PiratesInternalRepository._registerNetMessages(repository)

        net = NetMessenger(SimpleNamespace(ourChannel=123, registerForChannel=Mock(), send=Mock()))
        for code, name in enumerate(names):
            net.register(code, name)
        self.air.netMessenger = net
        remoteAir = SimpleNamespace(netMessenger=net, districtId=SHARD_B, bandManager=Mock(),
                                    dclassesByName=MagicMock())
        remoteAir.bandManager.doId = 222
        band = Mock()
        band.getMember.return_value = object()
        band.getMemberIds.return_value = [1, 2]
        remoteAir.bandManager.getBand.return_value = band
        remote = DistributedMatchMakerAI(remoteAir)
        remote.doId = 4700
        friends = Mock()
        friends.isOnline.side_effect = lambda avatarId: avatarId in (1, 2)
        udAir = SimpleNamespace(netMessenger=net, avatarFriendsManager=friends, dclassesByName=MagicMock(),
                                getAvatarIdFromSender=Mock())
        ud = DistributedMatchMakerUD(udAir)
        ud.MinPlayersOverride = 0
        ud.sendUpdateToAvatar = Mock()
        for message, obj, handler in (
                ('lookoutInviteCrewLookup', remote, remote.handleInviteCrewLookup),
                ('lookoutInviteCrewResult', self.mm, self.mm.handleInviteCrewResult),
                ('lookoutResolveInviteRoster', ud, ud.handleResolveInviteRoster),
                ('lookoutInviteRoster', self.mm, self.mm.handleInviteRoster)):
            net.accept(message, obj, handler)

        avatar = self.addAvatar(1, name='Jack')
        avatar.bandId = (222, 42)
        tmOption = option(GameTypeGlobals.GAME_OPTION_TM_ID, 99)
        self.mm.requestInvites(avatar, [PiratesGlobals.LOOKOUT_INVITE_CREW], TM, 0, [tmOption], [])
        avatar.d_requestInvitesResp.assert_called_once_with([2], 0)
        inviteOptions = [tmOption, option(GameTypeGlobals.GAME_OPTION_VIP_PASS, 1),
                         option(GameTypeGlobals.GAME_OPTION_DESIRED_PLAYERS, '1,2')]
        self.mm.sendUpdateToAvatar.assert_called_once_with(2, 'requestLookoutInvite',
            [1, 'Jack', TM, 0, inviteOptions])
        self.assertFalse(self.mm.pendingInvites)
        ud.requestActivity(1, 0, TM, inviteOptions, [], SHARD_A, 2)
        ud.requestActivity(2, 0, TM, inviteOptions, [], SHARD_B, 2)
        match = next(iter(ud.matches.values()))
        for avatarId in (1, 2):
            udAir.getAvatarIdFromSender.return_value = avatarId
            ud.requestJoin(match.matchId)
        self.assertEqual(match.state, 'Creating')
        self.assertEqual(match.hostShardId, SHARD_A)
        self.assertEqual(match.getTeams(), [[1, 2]])
        match.cleanup()

    def test_create_match_for_other_district_is_ignored(self):
        self.mm.handleCreateMatch(SHARD_B, 1, PVP, BATTLE, [], [[1], [2]])
        self.air.pvpManager.createPVPInstance.assert_not_called()
        self.mm.sendUpdate.assert_not_called()

    def test_create_pvp_match(self):
        self.addAvatar(1)
        self.addAvatar(2)
        instance = SimpleNamespace(doId=5000, getDeleteEvent=lambda: 'distObjDelete-5000')
        self.air.pvpManager.createPVPInstance.return_value = instance
        self.mm.handleCreateMatch(SHARD_A, 7, PVP, BATTLE, [], [[1], [2]])

        self.air.pvpManager.createPVPInstance.assert_called_once_with(BATTLE, [[1], [2]])
        self.mm.sendUpdate.assert_called_once_with('instanceCreated', [7, SHARD_A, 5000])

        messenger.send('distObjDelete-5000')
        self.mm.sendUpdate.assert_called_with('instanceRemoved', [7, SHARD_A, 5000])

    def test_create_pvp_match_failure(self):
        self.addAvatar(1)
        self.air.pvpManager.createPVPInstance.return_value = None
        self.mm.handleCreateMatch(SHARD_A, 7, PVP, BATTLE, [], [[1]])
        self.mm.sendUpdate.assert_called_once_with('instanceCreated', [7, SHARD_A, 0])

    def test_create_match_waits_for_remote_avatars(self):
        self.addAvatar(1)
        instance = SimpleNamespace(doId=5000, getDeleteEvent=lambda: 'distObjDelete-5000')
        self.air.pvpManager.createPVPInstance.return_value = instance
        self.mm.handleCreateMatch(SHARD_A, 7, PVP, BATTLE, [], [[1], [2]])

        self.air.setAI.assert_called_once_with(2, self.air.ourChannel)
        self.air.pvpManager.createPVPInstance.assert_not_called()

        avatar = self.addAvatar(2)
        messenger.send('generate-2', [avatar])
        self.air.pvpManager.createPVPInstance.assert_called_once_with(BATTLE, [[1], [2]])

    def test_create_match_arrival_timeout(self):
        self.addAvatar(1)
        self.air.pvpManager.createPVPInstance.return_value = None
        self.mm.handleCreateMatch(SHARD_A, 7, PVP, BATTLE, [], [[1], [2]])
        self.mm._DistributedMatchMakerAI__arrivalTimedOut(7)
        self.air.pvpManager.createPVPInstance.assert_called_once_with(BATTLE, [[1]])

    def test_create_parlor_match(self):
        avatar = self.addAvatar(1)
        area = object()
        table = SimpleNamespace(doId=8000, getOpenSeatCount=lambda: 3, getParentObj=lambda: area)
        self.mm.findParlorTable = Mock(return_value=table)
        self.mm.handleCreateMatch(SHARD_A, 7, PG, BLACKJACK, [], [[1]])

        self.mm.findParlorTable.assert_called_once_with(BLACKJACK, 1)
        self.air.teleportMgr.teleportToArea.assert_called_once_with(avatar, area)
        self.mm.sendUpdate.assert_called_once_with('instanceCreated', [7, SHARD_A, 8000])


if __name__ == '__main__':
    unittest.main()
