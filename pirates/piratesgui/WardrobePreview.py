from direct.actor.Actor import Actor
from otp.avatar.ShadowCaster import ShadowCaster
from pirates.makeapirate import ClothingGlobals, JewelryGlobals, TattooGlobals


def _allocateHuman(cls):
    # Normal delete assumes the entire Biped constructor succeeded.
    human = cls.__new__(cls)
    try:
        cls.__init__(human)
    except Exception:
        human.ignoreAll()
        if hasattr(human, 'nametag'):
            human.nametag.setAvatar(None)
        mixer = getattr(human, 'animationMixer', None)
        if mixer:
            mixer.delete()
        human.mixingEnabled = False
        if hasattr(human, 'dropShadow'):
            ShadowCaster.delete(human)
        if hasattr(human, '_Actor__geomNode'):
            Actor.cleanup(human)
        raise
    return human


def _deleteHuman(human, generated):
    if human is None:
        return
    human.ignoreAll()
    try:
        if generated:
            human.cleanupHuman()
    finally:
        # NametagGroup retains a strong reference to its avatar.
        human.nametag.setAvatar(None)
        human.delete()


class WardrobePreview:
    """Owns the mutable master used exclusively by one wardrobe preview."""

    JewelryFields = {
        JewelryGlobals.LEAR: 'JewelryZone1', JewelryGlobals.REAR: 'JewelryZone2',
        JewelryGlobals.LBROW: 'JewelryZone3', JewelryGlobals.RBROW: 'JewelryZone4',
        JewelryGlobals.NOSE: 'JewelryZone5', JewelryGlobals.MOUTH: 'JewelryZone6',
        JewelryGlobals.LHAND: 'JewelryZone7', JewelryGlobals.RHAND: 'JewelryZone8'}

    def __init__(self, gender):
        from pirates.pirate import HumanDNA, MasterHuman

        if gender not in ('m', 'f'):
            raise ValueError('Unsupported preview gender: %s' % gender)
        self.gender = gender
        self.master = None
        self.masterGenerated = False
        try:
            self.master = _allocateHuman(MasterHuman.MasterHuman)
            self.master.billboardNode.removeNode()
            self.master.style = HumanDNA.HumanDNA(gender)
            self.master.generateHuman(gender)
            self.masterGenerated = True
            self.master.ignoreAll()
        except Exception:
            self.destroy()
            raise

    def createActor(self, style, mode, slot, item):
        from pirates.pirate import Pirate

        actor = _allocateHuman(Pirate.Pirate)
        generated = False
        try:
            actor.setDNAString(style)
            if item is not None:
                if mode == 'garb':
                    uid, color = item
                    clothing = ClothingGlobals.getItemById(uid)
                    actor.setClothesByType(ClothingGlobals.CLOTHING_STRING[slot],
                                           clothing[1], clothing[2], color)
                elif mode == 'trinkets':
                    jewelry = JewelryGlobals.jewelry_id[item]
                    getattr(actor, 'set' + self.JewelryFields[slot])(
                        jewelry[0], jewelry[4], jewelry[5])
                else:
                    field = TattooGlobals.TattooZoneFields[slot]
                    getattr(actor, 'set' + field)(*TattooGlobals.getTattooDNA(self.gender, item))
            masters = [None, None]
            masters[0 if self.gender == 'm' else 1] = self.master
            actor.generateHuman(self.gender, masters)
            generated = True
            actor.useLOD(2000)
            Actor.pose(actor, 'idle', 0)
            return actor
        except Exception:
            _deleteHuman(actor, generated)
            raise

    def destroy(self):
        master, self.master = self.master, None
        _deleteHuman(master, self.masterGenerated)
        self.masterGenerated = False


def deleteActor(actor):
    _deleteHuman(actor, True)
