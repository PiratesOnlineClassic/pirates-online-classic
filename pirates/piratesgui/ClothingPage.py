from direct.gui.DirectGui import *
from panda3d.core import *
from pirates.piratesbase import PLocalizer, PiratesGlobals
from pirates.piratesgui import PiratesGuiGlobals
from pirates.piratesgui import InventoryPage

class ClothingPage(InventoryPage.InventoryPage):
    
    def __init__(self):
        InventoryPage.InventoryPage.__init__(self)
        self.initialiseoptions(ClothingPage)
        self.infoLabel = DirectLabel(
            parent = self, relief = None, state = DGG.DISABLED, pos = (0.53, 0, 0.75),
            text = PLocalizer.ClothingPageInfo, text_align = TextNode.ACenter,
            text_scale = 0.045, text_wordwrap = 18, text_fg = PiratesGuiGlobals.TextFG2,
            text_shadow = PiratesGuiGlobals.TextShadow, text_font = PiratesGlobals.getInterfaceFont())
