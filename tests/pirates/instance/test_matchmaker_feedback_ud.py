import builtins
import random
from types import SimpleNamespace
import unittest

from panda3d.core import ClockObject

if not hasattr(builtins, 'globalClock'):
    builtins.globalClock = ClockObject.getGlobalClock()

from pirates.instance.DistributedMatchMakerUD import DistributedMatchMakerUD, LookoutRequest
from pirates.piratesbase import PiratesGlobals


class _FakeMatchMaker(DistributedMatchMakerUD):
    def __init__(self):
        self.air = SimpleNamespace(
            dclassesByName={},
            ourChannel=1000000,
            send=lambda dg: None,
        )
        self.requests = {}
        self.matches = {}
        self.sent = []

    def d_lookoutFeedback(self, avatarId, chance):
        self.sent.append((avatarId, chance))


class MatchMakerFeedbackTests(unittest.TestCase):
    def test_send_feedback_matches_get_match_chance_with_wildcards_and_skip_timers(self):
        mm = _FakeMatchMaker()
        rng = random.Random(123)
        styles = [
            (PiratesGlobals.GAME_TYPE_PVP, PiratesGlobals.GAME_STYLE_BATTLE),
            (PiratesGlobals.GAME_TYPE_PVP, PiratesGlobals.GAME_STYLE_TEAM_BATTLE),
            (PiratesGlobals.GAME_TYPE_PVP, PiratesGlobals.GAME_STYLE_SHIP_BATTLE),
            (PiratesGlobals.GAME_TYPE_PVP, PiratesGlobals.GAME_STYLE_ANY),
            (PiratesGlobals.GAME_TYPE_PG, PiratesGlobals.GAME_STYLE_BLACKJACK),
            (PiratesGlobals.GAME_TYPE_PG, PiratesGlobals.GAME_STYLE_POKER),
            (PiratesGlobals.GAME_TYPE_PG, PiratesGlobals.GAME_STYLE_ANY),
        ]
        now = globalClock.getRealTime()
        for i in range(60):
            cat, style = rng.choice(styles)
            req = LookoutRequest(500000 + i, style, cat, [], [], 401000000, 2)
            if i % 9 == 0:
                req.skipUntil = now + 60.0
            req.lastChance = -1
            mm.requests[req.avatarId] = req

        expected = {
            req.avatarId: mm.getMatchChance(req)
            for req in mm.getSearchingRequests()
        }
        mm.sendFeedback()
        actual = dict(mm.sent)
        self.assertEqual(actual, expected)

        # Calling sendFeedback again with no change sends nothing.
        mm.sent.clear()
        mm.sendFeedback()
        self.assertEqual(mm.sent, [])


if __name__ == '__main__':
    unittest.main()
