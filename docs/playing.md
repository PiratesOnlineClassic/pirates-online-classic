# Playing

This page covers your first hour: the controls, the tutorial and the opening
main-story quests. It also lists the [magic words](magic-words.md) that help
when you're testing a particular part.

## Controls

| Key | Action |
|---|---|
| Arrow keys or WASD | Move and turn |
| `R` | Auto-run (any movement key stops it) |
| `Ctrl` | Draw your weapon or attack |
| Mouse | Look around, click NPCs and objects |
| `Tab` | Sea chest: inventory, quests, skills and more |
| `` ` `` | SpeedChat menu |
| `Enter` | Type a chat message, or a `~magic word` |
| `Esc` | Main menu (options, log out, quit) |
| `F9` / `Shift+F9` | Take a screenshot / open the screenshot viewer |
| `F12` | Hide or show the interface |
| `Shift+F2` | Log out |

A ray of light shows where to go next for your active quest. If you lose track,
open the Quests page in your sea chest and make the quest active.

## Weapons and ammunition

Train weapon skills from the Skills page in your sea chest. When you use a
learned pistol Take Aim skill, nearby players can see the aiming animation;
aiming does not itself fire a shot. Grenade charging and wand spell charging
and fizzles are also visible to nearby players. Switching cannon ammunition
starts a reload before the next shot. Switching weapons or ammunition cancels
the current charge; after an interruption, a held attack must charge again.
Skill training and trainer skill resets appear when server inventory updates arrive.
On the weapons page, **Ammunition** shows stored ammunition and learned finite
ammunition types, including current stock and pouch-adjusted capacity. Some
attacks use unlimited ammunition regardless of stored stock.
The Skills page also refreshes ammunition counts while it is open.

## Garb, trinkets and tattoos

Open the sea chest with `Tab`, then choose the clothing icon on its side tray.
The Garb page lists owned hats, shirts, vests, coats, pants, belts and shoes by
slot; select an item and choose **Wear**. The Trinkets page lists owned jewelry
for brow, ear, nose, mouth and hand slots. The Tattoos page lists owned tattoos
for the chest, arms and face. The center preview shows your pirate; the slot
buttons flank it, and the selected slot's owned items appear below. Use the
arrows at the bottom of the preview to turn your pirate, and the `+` and `-`
buttons to zoom in or out.
Selecting an owned item tries it on in the preview only; choose **Wear** to
request the change for your pirate. Changing slots, clearing the selection,
or removing an item returns the preview to the current worn appearance. The
preview uses a still pose and does not show held weapons.
**Remove** clears a removable slot; pants and a female pirate's starting shirt
cannot be removed. Wearing or removing an item updates the pirate's appearance.
Wardrobe changes are unavailable while playing parlor games.
Enter a name or color in the search field and press Enter to filter the selected
slot; **Clear** shows all items again. Scroll the item list with the mouse
wheel or scrollbar.

This page supports the owned equipment shown in those lists. Outfit presets,
color editing and a shop/acquisition flow are not
implemented here.

## The tutorial

Each new pirate plays the tutorial once. Doors lock behind you as you go, so
there's no wandering back.

1. **Make a pirate.** Pick your pirate's look and name. Make-A-Pirate carries
   on into the start of the tutorial. If you leave the game before it's
   finished, the half-made pirate is removed from your account, so you don't end
   up with a default pirate in your slot.
2. **Jail on Rambleshack.** You start in the jail. Make your way out.
3. **Grab your sea chest.** Doggerel Dan, the island's bartender, has it.
4. **Catch a ship.** Find Captain Bo Beck at the docks and board his boat.
5. **Cannon practice.** An undead ship sails up alongside, to the left of the
   ship already anchored there. Man the cannon and sink it.
6. **The Jolly Roger.** Once the undead ship goes down, Jolly Roger shows up and
   a cutscene plays. Jump off the boat when it's over and you'll arrive in Port
   Royal.

Only one pirate can be in the tutorial at a time on a server. Anyone else waits
in a queue for up to two minutes; if it's still busy after that, they get a
connection error and can try again.

Want to skip it while developing? See [configuration](configuration.md#the-tutorial).

## The opening quests in Port Royal

These come in order, and each one is handed to you when the one before it is
done:

| Quest | What to do |
|---|---|
| Arm Yourself | Get a cutlass from Will Turner in the warehouse near the shore. He teaches you your first cutlass moves. |
| Defeat A Skeleton | Defeat one skeleton with your new cutlass. |
| Find Tia Dalma | Find Tia Dalma in the jungle. She gives you a compass. |
| Recover Release Orders | Take the Black Pearl's impound release orders from the Navy soldiers near the Governor's mansion. |
| Get Governor's Stamp | Take the orders to the Governor's mansion to be stamped. |
| Visit Darby Drydock | The shipwright gives you your first ship. A name panel opens: pick or type a name and wait while he builds it. |
| Launch Your Ship | Launch your new ship from a dinghy at the docks. |
| Find Captain Barbossa | Sail to the cave on Devil's Anvil. He gives you a pistol. |
| Find Jack Sparrow | Jack is in the Faithful Bride tavern on Tortuga. |

After that the story branches into Chapter 3, and the side quests, crews,
guilds, treasure maps and parlor games open up.

Will Turner's sword lesson raises your cutlass to level 2 when it starts,
making Sweep available and granting the skill point you spend on it. Finishing
or repeating the lesson does not grant another point.

Forest, swamp, cave and interior lighting is applied when you enter that area,
not when nearby areas are loaded. Leaving restores the outdoor lighting.

## Enemy loot and tonics

Each player eligible for an enemy's normal combat rewards independently has a
10% chance of rolling one potion, in addition to existing gold, cards and
collection drops. The potion is added to your inventory automatically; there is
no object to pick up. A personal system message identifies the potion. Before
any full-stack loss, the odds are:

| Potion | Share of potion rolls | Chance per rewarded enemy |
|---|---:|---:|
| Tonic | 50% | 5% |
| Remedy | 25% | 2.5% |
| Holy Water | 15% | 1.5% |
| Elixir | 8% | 0.8% |
| Miracle Water | 2% | 0.2% |

These odds do not vary by enemy type or level. Potion stacks normally hold
three of each kind; if the selected kind is full, it is lost rather than
rerolled as another kind. Roast pork and ship repair kits do not drop this way.
Normal reward eligibility still applies (including the Freebooter level cap
when membership is enabled). Ship cargo, treasure chests and quest rewards are
unchanged. Use the tonic button or `T` to drink a potion.

## Ships

- You get your first ship, a light sloop, from Darby Drydock. Finishing his
  quest also lets the shipwrights sell you more ships. Until then they turn
  purchases down with "Trade timeout!".
- Shipwrights also repair your ships and buy them back.
- To sail, walk up to a dinghy at the docks and launch a ship. It spawns at sea
  next to the island. Take the wheel to sail, or man a cannon to fight.
- Boarding waits for the deck and ocean interests to finish loading, even if
  the ship changes ocean cells while loading.
- Player ships are put away when their last crew member leaves or disconnects.
  Disconnecting before boarding finishes is also handled.
- Logging out, switching pirates or disconnecting unloads the owner's ships
  and ship parts. Any remaining crew are sent home.
- Putting a ship away does not remove it from your inventory. Logging back in
  regenerates its inventory view so it can be launched again.

## Dying

When your health runs out on land you're thrown in jail. Kick the cell door
open to get out.

## Useful magic words while playing

| Goal | Command |
|---|---|
| Skip the main-story step you're on | `~skipQuest` |
| Get around faster | `~run`, `~tp Tortuga`, `~tp Port Royal` |
| Stop dying | `~god` |
| Money for ships and gear | `~gold 50000` |

The full list is in [magic words](magic-words.md).
