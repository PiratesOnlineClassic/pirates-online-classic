from otp.uberdog.RejectCode import RejectCode
from pirates.piratesbase import PLocalizer


def offerRejectionMessage(reason):
    return {
        RejectCode.NO_INVENTORY: PLocalizer.TradeOfferNoInventory,
        RejectCode.CONTENT_TYPE_NOT_ALLOWED: PLocalizer.TradeOfferNotTradable,
        RejectCode.HAS_NONE_OF_THAT_TYPE: PLocalizer.TradeOfferNotOwned,
        RejectCode.TRADE_NOT_ACTIVE: PLocalizer.TradeNotActive,
    }.get(reason, PLocalizer.TradeOfferRejected)


def statusRejectionMessage(reason):
    return {
        RejectCode.TRADE_NOT_ACTIVE: PLocalizer.TradeNotActive,
    }.get(reason, PLocalizer.TradeStatusRejected)


def removeRejectionMessage(reason):
    return {
        RejectCode.NOT_YOUR_TRADE: PLocalizer.TradeRemoveNotYours,
        RejectCode.TRADE_NOT_ACTIVE: PLocalizer.TradeNotActive,
    }.get(reason, PLocalizer.TradeRemoveRejected)


def completionMessages(reason):
    return {
        RejectCode.AVATAR_NOT_HERE: (PLocalizer.TradeFailedGeneric, PLocalizer.TradeFailedPartnerGone),
        RejectCode.NO_INVENTORY: (PLocalizer.TradeFailedInventorySelf, PLocalizer.TradeFailedInventoryOther),
        RejectCode.CONTENT_TYPE_NOT_ALLOWED: (PLocalizer.TradeFailedInvalidSelf, PLocalizer.TradeFailedInvalidOther),
        RejectCode.HAS_NONE_OF_THAT_TYPE: (PLocalizer.TradeFailedMissingSelf, PLocalizer.TradeFailedMissingOther),
        RejectCode.OVERFLOW: (PLocalizer.TradeFailedFullSelf, PLocalizer.TradeFailedFullOther),
    }.get(reason, (PLocalizer.TradeFailedGeneric, PLocalizer.TradeFailedGeneric))
