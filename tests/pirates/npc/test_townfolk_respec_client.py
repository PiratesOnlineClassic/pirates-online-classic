import builtins
from types import SimpleNamespace
from unittest.mock import Mock

from tests.pirates.pirate.test_player_pirate_ai import makePlayer  # noqa: F401
from pirates.distributed import InteractGlobals
from pirates.npc.DistributedNPCTownfolk import DistributedNPCTownfolk


def test_respec_waits_for_server_inventory_updates(monkeypatch):
    skillPage = SimpleNamespace(respec=Mock())
    avatar = SimpleNamespace(guiMgr=SimpleNamespace(skillPage=skillPage))
    monkeypatch.setattr(builtins, 'localAvatar', avatar, raising=False)
    npc = SimpleNamespace(
        getIGToITMap=Mock(return_value={InteractGlobals.RESPEC_DOLL: 1}),
        hasEnoughRespecMoney=Mock(return_value=True), respecWeapon=InteractGlobals.RESPEC_DOLL,
        b_selectOption=Mock())

    DistributedNPCTownfolk.respecTransaction(npc, InteractGlobals.RESPEC_DOLL)

    skillPage.respec.assert_not_called()
    npc.b_selectOption.assert_called_once_with(InteractGlobals.RESPEC_DOLL)
