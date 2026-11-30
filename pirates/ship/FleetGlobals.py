from pirates.ship import ShipGlobals

# NPC fleets sail in formation, a leader escorted by heavy warships. Like the
# original game's fleets they leave passing ships alone, but attacking any one
# of the fleet's ships brings the whole fleet down on the attacker...

EXPEDITION_FLEET = 'expedition'
TREASURE_FLEET = 'treasure'

# the escorts either trail the leader in a V, or surround it on every side:
LAYOUT_V = 'V'
LAYOUT_SURROUND = 'Surround'

# there is no Ship of the Line hull, the heaviest warships stand in for it,
# escorted by heavy warships standing in for the War Frigates...
FleetDefs = {
    # the EITC's expedition fleets, led by their heaviest warship:
    EXPEDITION_FLEET: {
        'leader': ShipGlobals.EITC_JUGGERNAUT,
        'escorts': [ShipGlobals.EITC_WARLORD] * 4,
        'layout': LAYOUT_V,
        'treasure': False,
    },
    # the treasure fleets guard a heavy galleon, laden with treasure:
    TREASURE_FLEET: {
        'leader': ShipGlobals.EITC_BEHEMOTH,
        'escorts': [ShipGlobals.NAVY_DREADNOUGHT, ShipGlobals.EITC_WARLORD,
                    ShipGlobals.NAVY_DREADNOUGHT, ShipGlobals.EITC_WARLORD],
        'layout': LAYOUT_SURROUND,
        'treasure': True,
    },
}

FLEET_TYPES = [EXPEDITION_FLEET, TREASURE_FLEET]
