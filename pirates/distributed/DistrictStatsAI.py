"""
Aggregate, anonymous statistics about a district, sent to the UberDOG with each
district status heartbeat (see DistrictTrackerAI) and served to the website by
the gameStats RPC service (see pirates/uberdog/GameStatsUD.py).

Only counts and the names of game areas leave the district: never avatar ids,
names, accounts or addresses.
"""

import traceback

from direct.directnotify.DirectNotifyGlobal import directNotify

notify = directNotify.newCategory('DistrictStatsAI')

AT_SEA = 'At Sea'
ELSEWHERE = 'Elsewhere'

# Player ship game states (see GameFSMShipAI) that mean the ship is not out:
SHIP_STOWED_STATES = ('Off', 'PutAway', 'Sunk')
SHIP_DOCKED_STATES = ('Docked',)

# Enemy NPC game states that mean it is fighting someone:
COMBAT_STATES = ('Battle', 'AttackChase')

MAX_PARENT_DEPTH = 8


def isA(obj, className):
    """isinstance by class name, so this module needn't import the world, ship and NPC classes."""
    return any(cls.__name__ == className for cls in type(obj).__mro__)


def getAreaName(area):
    for getter in ('getLocalizerName', 'getName'):
        try:
            name = getattr(area, getter)()
        except Exception:
            continue

        if name:
            return str(name)

    return None


def getAvatarArea(air, avatar):
    """The island (or other game area) an avatar is in, AT_SEA or ELSEWHERE."""
    fallback = None
    obj = air.doId2do.get(getattr(avatar, 'parentId', None))
    for _ in range(MAX_PARENT_DEPTH):
        if obj is None:
            break

        if isA(obj, 'DistributedIslandAI'):
            return getAreaName(obj) or fallback or ELSEWHERE

        if isA(obj, 'DistributedShipAI') or isA(obj, 'DistributedOceanGridAI'):
            return AT_SEA

        if isA(obj, 'DistributedGameAreaAI') and fallback is None:
            fallback = getAreaName(obj)

        # A building's interior is generated beside its island, its exterior door is on the island:
        door = getattr(obj, 'exteriorFrontDoor', None) if isA(obj, 'DistributedGAInteriorAI') else None
        if door is not None:
            obj = air.doId2do.get(getattr(door, 'parentId', None))
        else:
            obj = air.doId2do.get(getattr(obj, 'parentId', None))

    return fallback or ELSEWHERE


def getState(obj, getter):
    try:
        return getattr(obj, getter)()
    except Exception:
        return None


def isLiveShip(ship):
    try:
        return not ship.isEmpty()
    except Exception:
        return True


def collectShipStats(air):
    shipManager = getattr(air, 'shipManager', None)
    if shipManager is None:
        return {}

    deployed = docked = 0
    for ship in shipManager.getPlayerShips():
        state = getState(ship, 'getCurrentGameState')
        if not isLiveShip(ship) or state in SHIP_STOWED_STATES:
            continue

        deployed += 1
        if state in SHIP_DOCKED_STATES:
            docked += 1

    npcShips = [ship for ship in shipManager.getShips() if isLiveShip(ship)]
    flagships = [ship for ship in shipManager.getFlagships() if isLiveShip(ship)]
    return {
        'playerShips': deployed,
        'playerShipsDocked': docked,
        'playerShipsAtSea': deployed - docked,
        'npcShips': len(npcShips),
        'flagships': len(flagships),
    }


def collectObjectStats(air):
    """One pass over the district's objects: players by area and enemies."""
    areas = {}
    playersInCombat = 0
    enemies = 0
    enemiesInCombat = 0
    for obj in list(air.doId2do.values()):
        if isA(obj, 'DistributedPlayerPirateAI'):
            area = getAvatarArea(air, obj)
            areas[area] = areas.get(area, 0) + 1
            if getState(obj, 'getGameState') in COMBAT_STATES:
                playersInCombat += 1
        elif isA(obj, 'DistributedBattleNPCAI') and not isA(obj, 'DistributedNPCTownfolkAI'):
            state = getState(obj, 'getGameState')
            if state == 'Death':
                continue

            enemies += 1
            if state in COMBAT_STATES:
                enemiesInCombat += 1

    return {
        'areas': areas,
        'playersInCombat': playersInCombat,
        'enemies': enemies,
        'enemiesInCombat': enemiesInCombat,
    }


def collectDistrictStats(air):
    """
    The district's statistics. A collector that fails leaves its numbers out
    rather than dropping the whole heartbeat.
    """

    stats = {}
    for collector in (collectObjectStats, collectShipStats):
        try:
            stats.update(collector(air))
        except Exception:
            notify.warning('%s failed:\n%s' % (collector.__name__, traceback.format_exc()))

    return stats
