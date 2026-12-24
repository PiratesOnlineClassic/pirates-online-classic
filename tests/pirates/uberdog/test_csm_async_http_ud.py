import socket
import time
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

from tests.test_avatar_lifecycle_ud import csm as csm_mod


class _DeferredAccountDB(csm_mod.AccountDB):
    """AccountDB subclass that records and defers async HTTP callbacks for deterministic testing."""

    def __init__(self, csm):
        self.csm = csm
        self.events = []
        self.pending_callbacks = []

    def addNameRequestAsync(self, avId, name, callback):
        self.events.append(('add', avId, name))
        self.pending_callbacks.append(('add', avId, name, callback))

    def getNameStatusAsync(self, avId, callback):
        self.events.append(('status', avId))
        self.pending_callbacks.append(('status', avId, callback))

    def removeNameRequestAsync(self, avId, callback):
        self.events.append(('remove', avId))
        self.pending_callbacks.append(('remove', avId, callback))

    def getNameStatus(self, avId):
        raise AssertionError('Synchronous getNameStatus should not be called when using async path')

    def removeNameRequest(self, avId):
        raise AssertionError('Synchronous removeNameRequest should not be called when using async path')


def _make_csm(account_db):
    db_interface = SimpleNamespace(
        updateObject=Mock(),
        queryObject=Mock(),
    )
    air = SimpleNamespace(
        dbId=4003,
        dbInterface=db_interface,
        dclassesByName={'DistributedPlayerPirateUD': 'PirateDClass', 'AccountUD': 'AccountDClass'},
        writeServerEvent=Mock(),
        avatarNameChanged=Mock(),
        avatarFriendsManager=SimpleNamespace(avatarDeleted=Mock()),
        playerFriendsManager=SimpleNamespace(avatarDeleted=Mock()),
        guildManager=SimpleNamespace(avatarDeleted=Mock()),
    )
    csm = SimpleNamespace(
        air=air,
        accountDB=account_db,
        account2fsm={},
        sendUpdateToAccountId=Mock(),
        killAccount=Mock(),
    )
    return csm


class CSMAsyncHttpTests(unittest.TestCase):
    def test_execute_http_request_passes_explicit_timeout_and_handles_timeout_error(self):
        fake_resp = MagicMock()
        fake_resp.read.return_value = b'Success'
        with patch.object(csm_mod, 'accountServerEndpoint', 'http://127.0.0.1/'), \
                patch.object(csm_mod.urllib.request, 'urlopen', return_value=fake_resp) as mock_open:
            res = csm_mod.executeHttpRequest('names/append', timeout=3.5, ID='1', Name='Test')
            self.assertEqual(res, 'Success')
            self.assertEqual(mock_open.call_args.kwargs.get('timeout'), 3.5)

        with patch.object(csm_mod, 'accountServerEndpoint', 'http://127.0.0.1/'), \
                patch.object(csm_mod.urllib.request, 'urlopen', side_effect=socket.timeout('timed out')):
            res = csm_mod.executeHttpRequest('names/status/?Id=1', timeout=0.5)
            self.assertIsNone(res)

    def test_remote_account_db_async_name_request_is_non_blocking_and_bounded(self):
        csm = SimpleNamespace(air=SimpleNamespace())
        with patch.object(csm_mod.AccountDB, '__init__', lambda self, c: None):
            db = csm_mod.RemoteAccountDB(csm)
        try:
            results = []

            def slow_http(avId, name):
                time.sleep(0.05)
                return 'Success'

            db.addNameRequest = slow_http

            t0 = time.perf_counter()
            db.addNameRequestAsync(101, 'Blackbeard', results.append)
            dispatch_ms = (time.perf_counter() - t0) * 1000.0
            self.assertLess(dispatch_ms, 25.0)
            self.assertEqual(len(db.pending), 1)

            deadline = time.perf_counter() + 2.0
            while not results and time.perf_counter() < deadline:
                taskMgr.step()
                time.sleep(0.005)
            self.assertEqual(results, ['Success'])
            self.assertEqual(len(db.pending), 0)

            # Queue saturation returns fallback immediately without submitting.
            for i in range(32):
                db.pending[object()] = f'dummy-{i}'
            overflow = []
            db.addNameRequestAsync(102, 'Overflow', overflow.append)
            self.assertEqual(overflow, [None])
            db.pending.clear()
        finally:
            db.executor.shutdown(wait=False, cancel_futures=True)

    def test_get_avatars_pending_name_checks_async_once_without_duplicate_sync_lookup(self):
        db = _DeferredAccountDB(None)
        csm = _make_csm(db)
        fsm = csm_mod.GetAvatarsFSM(csm, 1001)
        csm.account2fsm[1001] = fsm
        fsm.avList = [501, 0, 0, 0]
        fsm.avatarFields = {
            501: {
                'setName': ('Temp Pirate',),
                'WishNameState': (csm_mod.WishNamePending,),
                'WishName': ('Captain Jack',),
            }
        }
        fsm.demand('SendAvatars')

        # Exactly one async status request issued; response not yet sent.
        self.assertEqual(db.events, [('status', 501)])
        csm.sendUpdateToAccountId.assert_not_called()

        # Resolve pending status as still PENDING: __finishSendAvatars must NOT call sync getNameStatus.
        _, _, cb = db.pending_callbacks.pop(0)
        cb(csm_mod.WishNamePending)
        self.assertEqual(db.events, [('status', 501)])
        csm.air.dbInterface.updateObject.assert_not_called()
        csm.sendUpdateToAccountId.assert_called_once()
        self.assertEqual(fsm.state, 'Off')

    def test_get_avatars_cancelled_before_callback_skips_db_write_and_allows_reconnect(self):
        db = _DeferredAccountDB(None)
        csm = _make_csm(db)

        # First connection starts GetAvatarsFSM, then disconnects/cancels before HTTP completes.
        old_fsm = csm_mod.GetAvatarsFSM(csm, 1001)
        csm.account2fsm[1001] = old_fsm
        old_fsm.avList = [501, 0, 0, 0]
        old_fsm.avatarFields = {
            501: {
                'setName': ('Temp Pirate',),
                'WishNameState': (csm_mod.WishNamePending,),
                'WishName': ('Captain Jack',),
            }
        }
        old_fsm.demand('SendAvatars')
        old_cb = db.pending_callbacks.pop(0)[2]

        # Disconnect cancels old FSM; user reconnects with a fresh FSM.
        old_fsm.demand('Off')
        new_fsm = csm_mod.GetAvatarsFSM(csm, 1001)
        csm.account2fsm[1001] = new_fsm
        new_fsm.avList = [501, 0, 0, 0]
        new_fsm.avatarFields = {
            501: {
                'setName': ('Temp Pirate',),
                'WishNameState': (csm_mod.WishNamePending,),
                'WishName': ('Captain Jack',),
            }
        }
        new_fsm.demand('SendAvatars')
        new_cb = db.pending_callbacks.pop(0)[2]

        # Stale callback from old connection arrives: must NOT touch DB or send response.
        old_cb(csm_mod.WishNameApproved)
        csm.air.dbInterface.updateObject.assert_not_called()
        csm.sendUpdateToAccountId.assert_not_called()

        # New connection callback arrives: updates DB and sends response cleanly.
        new_cb(csm_mod.WishNameApproved)
        csm.air.dbInterface.updateObject.assert_called_once()
        csm.sendUpdateToAccountId.assert_called_once()
        self.assertEqual(new_fsm.state, 'Off')

    def test_set_name_typed_preserves_remove_before_append_and_guards_stale_fsm(self):
        db = _DeferredAccountDB(None)
        csm = _make_csm(db)
        fsm = csm_mod.SetNameTypedFSM(csm, 1001)
        csm.account2fsm[1001] = fsm
        fsm.avId = 501
        fsm.name = 'Dread Pirate'
        fsm.avList = [501, 0, 0, 0]
        fsm.demand('RetrieveAvatar')

        with patch.object(csm_mod, 'judgeName', return_value=True):
            fsm._SetNameTypedFSM__handleAvatar(
                'PirateDClass',
                {'WishNameState': (csm_mod.WishNameRejected,)},
            )
            # Only removeNameRequestAsync has been issued so far; append must wait.
            self.assertEqual(db.events, [('remove', 501)])
            _, _, remove_cb = db.pending_callbacks.pop(0)
            remove_cb('Success')

            # Now append is issued strictly after remove completed.
            self.assertEqual(db.events, [('remove', 501), ('add', 501, 'Dread Pirate')])
            _, _, _, add_cb = db.pending_callbacks.pop(0)

            # Cancel FSM before add callback resolves -> no DB write, no response.
            fsm.demand('Off')
            add_cb('Success')
            csm.air.dbInterface.updateObject.assert_not_called()
            csm.sendUpdateToAccountId.assert_not_called()

    def test_set_name_pattern_and_acknowledge_use_async_remove_and_guard_stale_fsm(self):
        db = _DeferredAccountDB(None)
        csm = _make_csm(db)

        # SetNamePatternFSM with REJECTED state
        pat_fsm = csm_mod.SetNamePatternFSM(csm, 1001)
        csm.account2fsm[1001] = pat_fsm
        pat_fsm.avId = 502
        pat_fsm.pattern = [(0, 0), (1, 0), (1, 0), (1, 0)]
        pat_fsm.avatarFields = {'setGender': ('m',), 'WishNameState': (csm_mod.WishNameRejected,)}
        with patch.object(csm_mod, 'makePatternName', return_value='Jack Sparrow'):
            pat_fsm.demand('SetName')
        self.assertEqual(db.events, [('remove', 502)])
        csm.air.dbInterface.updateObject.assert_not_called()
        pat_fsm.demand('Off')
        db.pending_callbacks.pop(0)[2]('Success')
        csm.air.dbInterface.updateObject.assert_not_called()

        # AcknowledgeNameFSM with APPROVED state
        ack_fsm = csm_mod.AcknowledgeNameFSM(csm, 1001)
        csm.account2fsm[1001] = ack_fsm
        ack_fsm.avId = 503
        ack_fsm.avList = [503, 0, 0, 0]
        ack_fsm.demand('GetTargetAvatar')
        ack_fsm._AcknowledgeNameFSM__handleAvatar(
            'PirateDClass',
            {
                'WishNameState': ('APPROVED',),
                'WishName': ('Captain Hook',),
                'setName': ('Temp Name',),
            },
        )
        self.assertEqual(db.events[-1], ('remove', 503))
        csm.air.dbInterface.updateObject.assert_not_called()
        db.pending_callbacks.pop(0)[2]('Success')
        csm.air.dbInterface.updateObject.assert_called_once()
        csm.air.avatarNameChanged.assert_called_once_with(503, 1001, 'Captain Hook')
        csm.sendUpdateToAccountId.assert_called_once_with(1001, 'acknowledgeAvatarNameResp', [])

        # avatarDeleted also dispatches async remove without blocking
        real_csm = csm_mod.ClientServicesManagerUD.__new__(csm_mod.ClientServicesManagerUD)
        real_csm.air = csm.air
        real_csm.accountDB = db
        with patch.object(csm_mod, 'DeleteAvatarObjectsFSM') as mock_del_fsm:
            real_csm.avatarDeleted(504, 1001, {})
            mock_del_fsm.assert_called_once()
        self.assertEqual(db.events[-1], ('remove', 504))


if __name__ == '__main__':
    unittest.main()
