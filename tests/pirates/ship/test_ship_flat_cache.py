import ast
import builtins
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from panda3d.core import CardMaker, CollisionNode, DSearchPath, Filename, ModelRoot, NodePath, Texture
from panda3d.core import loadPrcFileData

from tests import REPO_ROOT


@pytest.fixture
def shipFlat():
    if not hasattr(builtins, 'base'):
        loadPrcFileData('', 'audio-library-name null')
        from direct.showbase.ShowBase import ShowBase
        ShowBase(windowType='none')

    from pirates.ship import ShipFlat
    return ShipFlat


def test_load_flat_reuses_geometry_and_keeps_ship_visibility_independent(shipFlat):
    # Exercise the actual callback without loading the rest of the game client.
    path = REPO_ROOT / 'pirates/ship/DistributedShip.py'
    tree = ast.parse(path.read_text(encoding='utf-8'))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef)
               and node.name == 'DistributedShip')
    method = next(node for node in cls.body if isinstance(node, ast.FunctionDef)
                  and node.name == 'loadFlat')

    def loadModel(name):
        model = NodePath(name)
        model.attachNewNode(CardMaker(name).generate())
        return model

    loader = Mock()
    loader.loadModel.side_effect = loadModel
    namespace = dict(ShipFlat=shipFlat,
                     loader=loader, PiratesGlobals=shipFlat.PiratesGlobals,
                     base=SimpleNamespace(showShipFlats=False))
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(path), 'exec'), namespace)
    loadFlat = namespace['loadFlat']
    cr = SimpleNamespace(shipFlatCache=shipFlat.ShipFlatCache())
    navy = shipFlat.PiratesGlobals.NAVY_TEAM
    trading = shipFlat.PiratesGlobals.TRADING_CO_TEAM
    world = NodePath('world')

    def makeShip(team, height, lod):
        root = world.attachNewNode('ship')
        locators = root.attachNewNode('locators')
        locators.attachNewNode('location_mainmast_0').setZ(6)
        locators.stash()
        mast = SimpleNamespace(dna=SimpleNamespace(mastType=shipFlat.ShipGlobals.MAINMASTL2, posIndex=0),
                               getFlatPrefix=lambda mastType: 'mast', mastsState=[0] * height)
        return SimpleNamespace(root=root, flat=None, locators=locators, lastZoneLevel=lod, cr=cr,
                               hull=[SimpleNamespace(getFlatPrefix=lambda modelClass: 'hull')],
                               masts={0: (mast, None)}, getBaseTeam=lambda: team,
                               modelClass=shipFlat.ShipGlobals.WARSHIPL1)

    first = makeShip(navy, 2, 4)
    second = makeShip(navy, 2, 1)
    loadFlat(first)
    loadFlat(second)
    assert loader.loadModel.call_count == 2
    assert first.flat.getParent() == first.root
    assert second.flat.getParent() == second.root
    assert first.flat.node() != second.flat.node()
    assert second.flat.find('**/+GeomNode')
    assert first.root.isStashed()
    assert not second.root.isStashed()
    first.root.unstash()
    assert not first.flat.isStashed()
    assert second.flat.isStashed()

    loadFlat(makeShip(trading, 2, 4))
    loadFlat(makeShip(navy, 1, 4))
    assert loader.loadModel.call_count == 6


def test_key_includes_hull_layout_and_siege_logo(shipFlat):
    root = NodePath('root')
    locator = root.attachNewNode('mast')
    team = shipFlat.PiratesGlobals.PLAYER_TEAM
    placement = ((1, 1, 1), (0, 0, 0))
    masts = [(1, 0, 'mainmast', 1, locator)]
    logo = Texture('logo')

    def key(model=1, hull='hull', layout=masts, siege=1, texture=logo):
        return shipFlat.makeKey(root, model, hull, placement, layout, team, siege, texture)

    original = key()
    assert key(model=2) != original
    assert key(hull='other') != original
    assert key(layout=[(2, 0, 'mainmast', 1, locator)]) != original
    assert key(layout=[(1, 1, 'mainmast', 1, locator)]) != original
    assert key(siege=2) != original
    assert key(texture=Texture('logo')) != original
    locator.setZ(3)
    assert key() != original
    assert key(layout=[(1, 0, 'mainmast', 1, NodePath())]) is None


def test_cache_retains_session_templates_and_rejects_collision_nodes(shipFlat):
    cache = shipFlat.ShipFlatCache()
    root = NodePath('ship')
    flat = root.attachNewNode('Flat')
    cache.store(1, flat)
    cache.store(2, flat)
    copy = cache.copyTo(1, root)
    copy.setZ(2)
    cache.store(3, flat)
    assert cache.copyTo(1, root).getZ() == 0
    assert cache.copyTo(2, root)
    assert cache.copyTo(3, root)

    flat.attachNewNode(CollisionNode('collision'))
    cache.store(4, flat)
    assert cache.copyTo(4, root) is None
    cache.clear()
    assert cache.copyTo(1, root) is None


def test_part_warmup_holds_a_model_pool_reference_without_copying_children(shipFlat, tmp_path, monkeypatch):
    partDir = tmp_path / 'models' / 'shipparts'
    partDir.mkdir(parents=True)
    (partDir / 'wheel.bam').touch()
    charDir = tmp_path / 'models' / 'char'
    charDir.mkdir(parents=True)
    (charDir / 'interceptorL1-rigging_0.bam').touch()
    modelPath = DSearchPath()
    modelPath.appendDirectory(Filename.fromOsSpecific(str(tmp_path)))
    monkeypatch.setattr(shipFlat, 'getModelPath', lambda: modelPath)

    cache = shipFlat.ShipFlatCache()
    steps = cache._warmPartModels()
    source = None
    paths = []
    work = next(steps)
    while True:
        paths.append(work)
        model = None
        if work is not None:
            model = NodePath(ModelRoot(work))
            model.attachNewNode('geometry')
            if work == 'models/shipparts/wheel.bam':
                source = model
        try:
            work = steps.send(model)
        except StopIteration:
            break

    assert 'models/textureCards/shipTextures' in paths
    assert 'models/textureCards/mastTextures' in paths
    assert 'models/textureCards/sailTextures' in paths
    assert 'models/textureCards/sailLogo' in paths
    assert 'models/effects/battleEffects' in paths
    assert 'models/char/interceptorL1-rigging_0.bam' in paths
    assert 'models/shipparts/wheel.bam' in paths
    assert source is not None
    assert source.node().getModelRefCount() == 2
    assert cache._partPoolRefs['models/shipparts/wheel.bam'].getNumChildren() == 0
    cache.clear()
    assert source.node().getModelRefCount() == 1


def test_part_warmup_is_queued_before_flat_template_work(shipFlat, monkeypatch):
    cache = shipFlat.ShipFlatCache()
    partSteps = iter(())
    task = SimpleNamespace(remove=Mock())
    monkeypatch.setattr(cache, '_warmPartModels', lambda: partSteps)
    monkeypatch.setattr(shipFlat, 'config', SimpleNamespace(GetBool=lambda name, default: default), raising=False)
    monkeypatch.setattr(shipFlat, 'Thread', SimpleNamespace(isThreadingSupported=lambda: True))
    monkeypatch.setattr(shipFlat, 'ConfigVariableInt', lambda name, value: SimpleNamespace(getValue=lambda: 1))
    monkeypatch.setattr(builtins, 'taskMgr', SimpleNamespace(add=Mock(return_value=task)))

    cache.startWarmup()

    assert cache._steps is partSteps
    assert cache._warmingParts
    cache.cancelWarmup()
    task.remove.assert_called_once_with()


def test_all_authored_configs_and_siege_recipes_warm_without_eviction(shipFlat):
    recipes = list(shipFlat.warmShipRecipes())
    globals = shipFlat.ShipGlobals
    assert len(recipes) == len(set(recipes))
    assert {shipClass for shipClass, _, _ in recipes} == {
        shipClass for shipClass in globals.PLAYER_SHIPS + (globals.DINGHY,) + tuple(globals.shipData)
        if globals.getShipConfigAll(shipClass)}
    assert (globals.WARSHIPL3, globals.PLAYER_TEAM, 0) in recipes
    assert (globals.WARSHIPL3, globals.PLAYER_TEAM, 1) in recipes
    assert (globals.WARSHIPL3, globals.PLAYER_TEAM, 2) in recipes
    for shipClass, team, siege in recipes:
        assert team == globals.getShipTeam(shipClass)
        if team != globals.PLAYER_TEAM:
            assert siege is None

    cache = shipFlat.ShipFlatCache()
    for key in recipes:
        cache.store(key, NodePath('Flat'))
    assert len(cache._templates) == len(recipes)
    assert len(set(shipFlat.warmSailRecipes())) == len(list(shipFlat.warmSailRecipes()))
    assert len(list(shipFlat.warmSailRecipes())) > 32


def test_cancelled_recipe_retries_and_late_callback_is_ignored(shipFlat):
    from collections import deque
    cache = shipFlat.ShipFlatCache()
    recipe = next(shipFlat.warmShipRecipes())
    cache._warmShips = deque()
    cache._activeRecipe = recipe
    cache._request = Mock()
    cache._requestPending = True
    oldToken = cache._requestToken
    cache._cancelStep(retry=True)
    assert list(cache._warmShips) == [recipe]
    cache._warmReady(oldToken, NodePath('stale'))
    assert cache._result is None


def test_flat_key_is_independent_of_mast_generate_order(shipFlat):
    root = NodePath('root')
    first = root.attachNewNode('fore')
    second = root.attachNewNode('main')
    first.setX(10)
    second.setZ(20)
    masts = [(10, 3, 'fore', 1, first), (2, 0, 'main', 2, second)]
    params = (root, 1, 'hull', shipFlat.hullTransform(1))
    team = shipFlat.PiratesGlobals.NAVY_TEAM
    key = shipFlat.makeKey(*params, masts, team, None, None)
    reverse = shipFlat.makeKey(*params, list(reversed(masts)), team, None, None)
    assert reverse == key

    cache = shipFlat.ShipFlatCache()
    cache.store(key, NodePath('Flat'))
    assert cache.copyTo(reverse, root)
    second.setZ(21)
    changed = shipFlat.makeKey(*params, masts, team, None, None)
    assert cache.copyTo(changed, root) is None
