from direct.directnotify.DirectNotifyGlobal import directNotify
from direct.distributed.PyDatagram import *

from otp.distributed.DistributedDirectoryAI import DistributedDirectoryAI
from otp.distributed.OtpDoGlobals import *

from pirates.distributed.PiratesInternalRepository import PiratesInternalRepository
from pirates.distributed.DistrictTrackerUD import DistrictTrackerUD
from pirates.uberdog.GameStatsUD import GameStatsUD
from pirates.ai.NewsManagerUD import NewsManagerUD
from pirates.discord.DiscordNotificationsUD import DiscordNotificationsUD
from pirates.web.PiratesRPCServiceUD import PiratesRPCServiceUD
from pirates.web.PiratesHTTPRestUD import PiratesHTTPRestUD
from pirates.web.AdminRPCServiceUD import AdminRPCService
from pirates.web.RPCGlobals import rpcservice, ResponseCodes
from pirates.web.RPCServiceUD import RPCServiceUD

class PiratesUberRepository(PiratesInternalRepository):
    notify = directNotify.newCategory('PiratesUberRepository')
    notify.setInfo(True)

    def __init__(self, baseChannel, serverId):
        PiratesInternalRepository.__init__(self, baseChannel, serverId, dcSuffix='UD')
        self.rpc = None
        self.districtTracker = None
        self.gameStats = None
        self.http = None

    def handleConnected(self):
        PiratesInternalRepository.handleConnected(self)

        rootObj = DistributedDirectoryAI(self)
        rootObj.generateWithRequiredAndId(self.getGameDoId(), 0, 0)

        self.createGlobals()
        if config.GetBool('want-rpc-server', True):
            self.rpc = PiratesRPCServiceUD(self)
            self.rpc.daemon = True
            self.rpc.start()

        self.serverSetupFinished()

    def serverSetupFinished(self):
        PiratesInternalRepository.serverSetupFinished(self)
        self.notify.info('UberDOG ready!')

    def createGlobals(self):
        """
        Create "global" objects.
        """

        self.rest = PiratesHTTPRestUD(self)
        self.discordNotifications = DiscordNotificationsUD(self)
        self.gameStats = GameStatsUD(self)
        self.districtTracker = DistrictTrackerUD(self)
        self.newsManager = NewsManagerUD(self)

        self.settingsMgr = self.generateGlobalObject(OTP_DO_ID_PIRATES_SETTINGS_MANAGER, 'PiratesSettingsMgr')
        self.centralLogger = self.generateGlobalObject(OTP_DO_ID_CENTRAL_LOGGER, 'CentralLogger')
        self.csm = self.generateGlobalObject(OTP_DO_ID_CLIENT_SERVICES_MANAGER, 'ClientServicesManager')
        self.avatarManager = self.generateGlobalObject(OTP_DO_ID_PIRATES_AVATAR_MANAGER, 'DistributedAvatarManager')
        self.chatManager = self.generateGlobalObject(OTP_DO_ID_CHAT_MANAGER, 'DistributedChatManager')
        self.travelAgent = self.generateGlobalObject(OTP_DO_ID_PIRATES_TRAVEL_AGENT, 'DistributedTravelAgent')
        self.accessoriesManager = self.generateGlobalObject(OTP_DO_ID_PIRATES_AVATAR_ACCESSORIES_MANAGER, 'AvatarAccessoriesManager')
        self.awardMaker = self.generateGlobalObject(OTP_DO_ID_PIRATES_AWARD_MAKER, 'AwardMaker')
        self.codeRedemption = self.generateGlobalObject(OTP_DO_ID_PIRATES_CODE_REDEMPTION, 'CodeRedemption')
        self.inventoryManager = self.generateGlobalObject(OTP_DO_ID_PIRATES_INVENTORY_MANAGER, 'DistributedInventoryManager')
        self.shipLoader = self.generateGlobalObject(OTP_DO_ID_PIRATES_SHIP_MANAGER, 'DistributedShipLoader')
        self.avatarFriendsManager = self.generateGlobalObject(OTP_DO_ID_AVATAR_FRIENDS_MANAGER, 'PCAvatarFriendsManager')
        self.playerFriendsManager = self.generateGlobalObject(OTP_DO_ID_PLAYER_FRIENDS_MANAGER, 'PCPlayerFriendsManager')
        self.guildManager = self.generateGlobalObject(OTP_DO_ID_PIRATES_GUILD_MANAGER, 'PCGuildManager')
        self.matchMaker = self.generateGlobalObject(OTP_DO_ID_PIRATES_MATCH_MAKER, 'DistributedMatchMaker')

    def avatarNameChanged(self, avId, accountId, name):
        """
        Called once an avatar's new name has been written to the database.
        Lets everybody that keeps a copy of the avatar's name know about it.
        """

        self.avatarFriendsManager.avatarNameChanged(avId, accountId, name)
        self.playerFriendsManager.avatarNameChanged(avId, accountId, name)
        self.guildManager.avatarNameChanged(avId, accountId, name)

@rpcservice(serviceName='cluster')
class ClusterService(RPCServiceUD):
    """
    Handles all cluster related handlers for the RPC
    """

    def ping(self, response):
        """
        Summary:
            Responds with the [data] that was sent. This method exists only for
            testing purposes.
        Parameters:
            [any data] = The data to be given back in response.
        Example response: 'pong'
        """

        return self._formatResults(response=response)

    def systemMessage(self, message):
        return self._formatResults(code=ResponseCodes.UNAUTHORIZED,
            message='Unsigned broadcasts are disabled; use admin.broadcastSystemMessage.')

    def systemMessageChannel(self, message, channel):
        return self._formatResults(code=ResponseCodes.UNAUTHORIZED, message='Unsigned broadcasts are disabled.')

    def kickChannel(self, channel, reason=1, message=''):
        return self._formatResults(code=ResponseCodes.UNAUTHORIZED,
            message='Unsigned kicks are disabled; use admin.kickChannel.')