from pirates.economy.EconomyGlobals import ItemId
from pirates.piratesbase import PLocalizer
from pirates.quest.QuestReward import WandUpgradeReward


def test_wand_upgrade_description_uses_staff_fallback(monkeypatch):
    names = dict(PLocalizer.InventoryTypeNames)
    names.pop(ItemId.WAND_L4, None)
    monkeypatch.setattr(PLocalizer, 'InventoryTypeNames', names)

    assert WandUpgradeReward(ItemId.WAND_L4).getDescriptionText() == PLocalizer.StaffRewardDesc


def test_wand_upgrade_description_prefers_item_name(monkeypatch):
    monkeypatch.setattr(PLocalizer, 'InventoryTypeNames', {ItemId.WAND_L4: 'Test staff'})

    assert WandUpgradeReward(ItemId.WAND_L4).getDescriptionText() == 'Test staff'
