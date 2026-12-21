from collections import deque
import sys

from panda3d.core import ConfigVariableInt, Filename, GeomNode, ModelNode, ModelRoot, NodePath, PandaNode
from panda3d.core import TextureStage, Thread, VirtualFileSystem, getModelPath
from direct.directnotify.DirectNotifyGlobal import directNotify

from pirates.piratesbase import PiratesGlobals
from pirates.ship import ShipGlobals
from pirates.shipparts import CabinDNA, HullDNA, MastDNA, SailDNA


HiddenSails = {
    PiratesGlobals.PLAYER_TEAM: ('b', 'c'),
    PiratesGlobals.NAVY_TEAM: ('a', 'c'),
    PiratesGlobals.TRADING_CO_TEAM: ('a', 'b'),
}


def findMastLocator(locators, mastType, posIndex):
    category = ShipGlobals.getMastClassification(mastType)[0]
    if category == ShipGlobals.FOREMAST:
        return locators.find('**/location_foremast;+s')
    if category == ShipGlobals.AFTMAST:
        return locators.find('**/location_aftmast;+s')
    return locators.find('**/location_mainmast_%s;+s' % posIndex)


def hullTransform(modelClass):
    return (tuple(ShipGlobals.ShipFlatScales.get(modelClass, (1, 1, 1))),
            tuple(ShipGlobals.ShipFlatOffsets.get(modelClass, (0, 0, 0))))


def makeKey(root, modelClass, hullPrefix, hullPlacement, masts, team, siegeTeam, logo):
    if not hullPrefix or any(not prefix or locator.isEmpty()
                             for mastType, posIndex, prefix, height, locator in masts):
        return None

    # The AI can replay mast generates in a different order from their
    # authored slots. Canonicalize by slot while preserving actual placement.
    mastLayout = tuple((mastType, posIndex, prefix, height, locator.getTransform(root))
                       for mastType, posIndex, prefix, height, locator in
                       sorted(masts, key=lambda mast: mast[1]))
    return (modelClass, hullPrefix, hullPlacement, mastLayout, team, siegeTeam, logo)


def addHull(flat, hull, placement):
    hull.reparentTo(flat)
    scale, pos = placement
    hull.setScale(*scale)
    hull.setPos(*pos)
    hull.findAllMatches('**/+GeomNode').wrtReparentTo(flat)
    hull.detachNode()


def addMast(flat, mast, locator, height, team, logo):
    mast.reparentTo(locator)
    if logo is not None:
        sails = mast.findAllMatches('**/*_a')
        sails.addPathsFrom(mast.findAllMatches('**/*_a_*'))
        stage = TextureStage('logo')
        stage.setTexcoordName('uvLogo')
        sails.setTexture(stage, logo)

    for suffix in HiddenSails.get(team, ()):
        mast.findAllMatches('**/*_%s' % suffix).detach()
        mast.findAllMatches('**/*_%s_*' % suffix).detach()

    for level in range(max(1, height), 4):
        mast.findAllMatches('**/*_%s*' % level).detach()

    mast.findAllMatches('**/+GeomNode').wrtReparentTo(flat)
    mast.detachNode()


def isVisualOnly(flat):
    # Reject specialized nodes (including Actor, collision and LOD nodes),
    # Python tags, and stashed subgraphs before retaining an asset.
    node = flat.node()
    return (type(node) in (PandaNode, ModelNode, GeomNode) and
            not node.getPythonTagKeys() and not node.getNumStashed() and
            all(isVisualOnly(child) for child in flat.getChildren()))


def warmShipRecipes():
    # Use the same authored ship configurations and factions as the AI, not
    # a Cartesian product of hulls, mast layouts and teams.
    classes = dict.fromkeys((ShipGlobals.NAVY_PANTHER, ShipGlobals.EITC_SEA_VIPER) +
                            ShipGlobals.PLAYER_SHIPS + (ShipGlobals.DINGHY,) +
                            tuple(ShipGlobals.shipData))
    for shipClass in classes:
        if not ShipGlobals.getShipConfigAll(shipClass):
            continue
        team = ShipGlobals.getShipTeam(shipClass)
        siegeTeams = (0, 1, 2) if shipClass in ShipGlobals.PLAYER_SHIPS else (
            (0,) if team == PiratesGlobals.PLAYER_TEAM else (None,))
        for siegeTeam in siegeTeams:
            yield shipClass, team, siegeTeam


def warmSailRecipes():
    seen = set()
    for shipClass, team, _ in warmShipRecipes():
        for mastType, _, sails in ShipGlobals.getMastInfo(shipClass):
            prefix = MastDNA.MastDict.get(mastType)
            if not prefix:
                continue
            for posIndex, sailType in enumerate(sails):
                if not sailType:
                    continue
                suffix = 'flag' if sailType == ShipGlobals.FLAG else 'sail_%s' % posIndex
                recipe = (prefix, suffix, team, posIndex)
                if recipe not in seen:
                    seen.add(recipe)
                    yield recipe


class ShipFlatCache:
    notify = directNotify.newCategory('ShipFlatCache')
    def __init__(self):
        # Keep authored variants resident for the game session.
        self._templates = {}
        self._partPoolRefs = {}
        self._partsComplete = False
        self._warmingParts = False
        self._started = False
        self._task = None
        self._request = None
        self._requestPending = False
        self._steps = None
        self._result = None
        self._warmModelClass = None
        self._lastMiss = float('-inf')
        self._activeRecipe = None
        self._requestToken = 0
        self._sailsComplete = False
        self._warmingSails = False
        self._hullsComplete = False
        self._warmingHulls = False

    def copyTo(self, key, parent):
        if key is not None and key in self._templates:
            return self._templates[key].copyTo(parent)
        return None

    def store(self, key, flat):
        if key is None or not isVisualOnly(flat):
            return
        if flat.hasParent():
            flat = flat.copyTo(NodePath('ship-flat-template'))
            flat.detachNode()
        self._templates[key] = flat

    def noteMiss(self, modelClass):
        self._lastMiss = globalClock.getRealTime()
        if modelClass == self._warmModelClass and self._steps is not None:
            # A visible ship can build immediately. Drop the current speculative
            # build if it may be reading or flattening the same assets.
            self._cancelStep(retry=True)

    def startWarmup(self):
        if (self._started or not Thread.isThreadingSupported() or
                ConfigVariableInt('loader-num-threads', 1).getValue() < 1 or
                not config.GetBool('support-threads', True) or
                config.GetBool('disable-ship-geom', False)):
            return

        self._warmShips = deque(warmShipRecipes())
        self._started = True
        self._warmingParts = True
        self._steps = self._warmPartModels()
        self._task = taskMgr.add(self._advanceWarmup, 'warm-ship-flats', sort=40)

    def _advanceWarmup(self, task):
        if self._requestPending or globalClock.getRealTime() - self._lastMiss < 0.25:
            return task.cont

        if self._steps is None:
            if not self._partsComplete:
                self._warmModelClass = None
                self._warmingParts = True
                self._steps = self._warmPartModels()
            elif not self._sailsComplete:
                self._warmingSails = True
                self._steps = self._warmSailTemplates()
            elif not self._hullsComplete and not self._warmShips:
                self._warmingHulls = True
                self._steps = self._warmHullTemplates()
            else:
                if not self._warmShips:
                    self._task = None
                    return task.done
                self._activeRecipe = self._warmShips.popleft()
                shipClass, team, siegeTeam = self._activeRecipe
                self._warmModelClass = ShipGlobals.getModelClass(shipClass)
                self._steps = self._buildWarmTemplate(shipClass, self._warmModelClass, team, siegeTeam)

        try:
            work = self._steps.send(self._result)
        except StopIteration:
            self._steps = None
            if self._warmingParts:
                self._partsComplete = True
                self._warmingParts = False
            elif self._warmingSails:
                self._sailsComplete = True
                self._warmingSails = False
            elif self._warmingHulls:
                self._hullsComplete = True
                self._warmingHulls = False
            self._activeRecipe = None
            self._warmModelClass = None
        else:
            self._requestToken += 1
            token = self._requestToken
            if isinstance(work, NodePath):
                # The worker flattens a copy of a detached graph. The main
                # thread leaves that graph alone while the request is pending.
                self._requestPending = True
                self._request = loader.asyncFlattenStrong(work, inPlace=False, callback=lambda result: self._warmReady(token, result))
            elif work is not None:
                self._requestPending = True
                self._request = loader.loadModel(work, allowInstance=self._warmingParts,
                                                 okMissing=True, priority=-10, callback=lambda result: self._warmReady(token, result))
        self._result = None
        return task.cont

    def _warmReady(self, token, result):
        if token != self._requestToken or not self._requestPending:
            return
        self._requestPending = False
        self._request = None
        self._result = result

    def _warmPartModels(self):
        vfs = VirtualFileSystem.getGlobalPtr()
        mastPrefixes = tuple(sorted({prefix.rsplit('/', 1)[-1] for prefix in MastDNA.MastDict.values()}))
        riggingPrefixes = tuple(sorted({prefix.rsplit('/', 1)[-1] for prefix in MastDNA.RiggingDict.values()}))
        modelPath = getModelPath()
        seen = set(self._partPoolRefs)

        # Sails use these models directly when the ship enters their LOD.
        # Rigging and shared sail/mast cards are loaded when those parts are built.
        for path in ('models/textureCards/shipTextures',
                     'models/textureCards/mastTextures',
                     'models/textureCards/sailTextures',
                     'models/textureCards/sailLogo',
                     'models/effects/battleEffects',
                     'models/char/rope_high'):
            if path in seen:
                continue
            seen.add(path)
            model = yield path
            if model and isinstance(model.node(), ModelRoot):
                self._partPoolRefs[path] = model.node().makeCopy()

        # Hulls, cabins, wheels, cannon assets and bowsprits are in ship-parts.
        for directory, prefixes in (('models/char', mastPrefixes + riggingPrefixes),
                                    ('models/shipparts', ('',))):
            for i in range(modelPath.getNumDirectories()):
                yield
                files = vfs.scanDirectory(Filename(modelPath.getDirectory(i), directory))
                if files is None:
                    continue
                for file in files:
                    name = file.getFilename().getBasename()
                    if not name.endswith('.bam') or not name.startswith(prefixes):
                        continue
                    path = directory + '/' + name
                    if path in seen:
                        continue
                    seen.add(path)
                    model = yield path
                    if model and isinstance(model.node(), ModelRoot):
                        # ModelPool collection counts ModelRoot copies. A shallow
                        # copy keeps the source resident without copying its graph.
                        self._partPoolRefs[path] = model.node().makeCopy()

    def _warmSailTemplates(self):
        from pirates.shipparts import Mast, Sail
        from pirates.battle import Cannon
        # These helpers already keep detached collision templates. Prime them
        # now, discarding the independent copies just as a ship would.
        for prefix in sorted({recipe[0] for recipe in warmSailRecipes()}):
            yield
            try:
                Mast._copyMastCollisions(prefix).removeNode()
            except IOError as err:
                self.notify.warning('mast collision warmup skipped %s: %s' % (prefix, err))
        yield
        try:
            Cannon._copyCannonCollisions().removeNode()
        except IOError as err:
            self.notify.warning('cannon collision warmup skipped: %s' % err)
        for prefix, suffix, team, posIndex in warmSailRecipes():
            yield
            try:
                Sail.warmSailTemplate(prefix, suffix, team, posIndex)
            except (IOError, AssertionError) as err:
                self.notify.warning('sail warmup skipped %s%s: %s' % (prefix, suffix, err))

    def _warmHullTemplates(self):
        from pirates.shipparts import SplattableObject
        helper = SplattableObject.SplattableObject()
        NodePath.__init__(helper, 'ship-hull-warmup')
        seen = set()
        for shipClass, _, _ in warmShipRecipes():
            if shipClass in seen:
                continue
            seen.add(shipClass)
            data = ShipGlobals.getShipConfigAll(shipClass)
            # Match the hull/cabin fields sent by the authored AI recipe.
            dna = HullDNA.HullDNA()
            dna.setShipClass(data['setShipClass'])
            for field in SplattableObject.ColorFields:
                setattr(dna, field, data.get('set' + field[0].upper() + field[1:], []))
            helper.dna = dna
            for prefix, cabin in ((HullDNA.HullDict.get(dna.modelClass), False),
                                  (CabinDNA.CabinDict.get(data.get('setCabinType')), True)):
                if not prefix or prefix + '-geometry_High' not in ShipGlobals.shipGeoms:
                    continue
                try:
                    yield from helper.warmGeometry(prefix, cabin)
                except (IOError, AssertionError) as err:
                    self.notify.warning('hull/cabin warmup skipped %s: %s' % (prefix, err))

    def _buildWarmTemplate(self, shipClass, modelClass, team, siegeTeam=None):
        hullPrefix = HullDNA.HullFlatDict.get(modelClass)
        locatorPrefix = HullDNA.HullDict.get(modelClass)
        mastTypes = [(mastType, posIndex, MastDNA.MastFlatDict.get(mastType),
                      len(ShipGlobals.getMastStats(mastType)['maxArrayHp']))
                     for mastType, posIndex, _ in ShipGlobals.getMastInfo(shipClass)]
        if not hullPrefix or not locatorPrefix or any(not mast[2] for mast in mastTypes):
            return

        locators = yield locatorPrefix + '-locators'
        if not locators:
            return
        flat = NodePath('Flat')
        locators.reparentTo(flat)
        masts = [(*mast, findMastLocator(locators, mast[0], mast[1])) for mast in mastTypes]
        placement = hullTransform(modelClass)
        logo = None
        logoIndex = {1: 210, 2: 211}.get(siegeTeam)
        if logoIndex:
            from pirates.shipparts.Sail import Sail
            try:
                Sail.setupTextures()
            except IOError as err:
                self.notify.warning('siege flat warmup skipped: %s' % err)
                return
            if not Sail.logoCard:
                return
            logo = Sail.logoCard.find('**/%s' % SailDNA.LogoDict[logoIndex]).findTexture('*')
            if logo is None:
                return
        key = makeKey(flat, modelClass, hullPrefix, placement, masts, team, siegeTeam, logo)
        if key is None or key in self._templates:
            return

        hull = yield hullPrefix
        if not hull:
            return
        addHull(flat, hull, placement)
        for _, _, prefix, height, locator in masts:
            mast = yield prefix
            if not mast:
                return
            addMast(flat, mast, locator, height, team, logo)

        locators.detachNode()
        yield
        if not isVisualOnly(flat):
            return
        result = yield flat
        if result:
            # Panda's async reducer may promote a GeomNode to the root.
            # Keep a plain node for each ship's Flat visibility controls.
            template = NodePath('Flat')
            result.reparentTo(template)
            self.store(key, template)

    def _cancelStep(self, retry=False):
        if retry and self._activeRecipe is not None:
            self._warmShips.append(self._activeRecipe)
        self._activeRecipe = None
        self._warmModelClass = None
        self._requestToken += 1
        if self._request is not None:
            self._request.cancel()
            self._request = None
        self._steps = None
        self._result = None
        self._requestPending = False
        self._warmingParts = False
        self._warmingSails = False
        self._warmingHulls = False

    def cancelTemplateBuild(self):
        # Raw part assets serve all zones and can finish after world entry.
        if self._warmModelClass is not None and self._steps is not None:
            self._cancelStep(retry=True)

    def cancelWarmup(self):
        if self._task is not None:
            self._task.remove()
            self._task = None
        self._cancelStep()

    def clear(self):
        self.cancelWarmup()
        self._templates.clear()
        self._partPoolRefs.clear()
        # Sail can also be used with login warmup disabled. Don't import the
        # client-only module just to clear an unused cache.
        sailModule = sys.modules.get('pirates.shipparts.Sail')
        if sailModule is not None:
            sailModule.clearSailTemplates()
        hullModule = sys.modules.get('pirates.shipparts.SplattableObject')
        if hullModule is not None:
            hullModule.clearPreparedGeometry()
        self._partsComplete = False
        self._sailsComplete = False
        self._hullsComplete = False
        self._warmingSails = False
        self._started = False
