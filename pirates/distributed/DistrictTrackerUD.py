from direct.directnotify.DirectNotifyGlobal import directNotify
import threading
import time
import copy

from pirates.web.RPCGlobals import rpcservice, ResponseCodes
from pirates.web.RPCServiceUD import RPCServiceUD


class DistrictTrackerUD:
    notify = directNotify.newCategory('DistrictTrackerUD')

    def __init__(self, air):
        self.air = air
        self.shards = {}
        self.updated = {}
        self.lock = threading.Lock()

        self.air.netMessenger.accept('districtStatus', self, self.handleDistrictStatus)
        self.air.netMessenger.accept('unregisterShard', self, self.handleDistrictGone)
        self.requestStatus()

    def handleDistrictStatus(self, channel, status):
        self.notify.debug('Received update for channel %d; %s' % (channel, str(status)))
        with self.lock:
            self.shards.setdefault(channel, {}).update(status)
            self.updated[channel] = time.monotonic()

        gameStats = getattr(self.air, 'gameStats', None)
        if gameStats is not None:
            gameStats.recordPopulation(sum(int(shard.get('population', 0) or 0)
                                           for shard in self.getShards().values()))

    def handleDistrictGone(self, channel, shardId):
        self.notify.info('District %d (channel %d) has gone down.' % (shardId, channel))
        with self.lock:
            self.shards.pop(channel, None)
            self.updated.pop(channel, None)

    def getShards(self):
        with self.lock:
            now = time.monotonic()
            for channel in list(self.shards):
                if now - self.updated[channel] >= 60:
                    del self.shards[channel]
                    del self.updated[channel]
            return copy.deepcopy(self.shards)

    def requestStatus(self):
        self.air.netMessenger.send('queryDistrictStatus')

@rpcservice(serviceName='districtTracker')
class DistrictTrackerService(RPCServiceUD):
    """
    Handles all district tracker related handlers for the RPC
    """

    def getShards(self):
        """
        Summary:
            Retrieves the last reported status of all the districts in the server cluster
        Returns:
            districts: List containing all districts
        """

        districts = self.air.districtTracker.getShards()
        return self._formatResults(districts=districts)

    def requestStatus(self):
        """
        Summary:
            Requests the latest district status from the cluster on the UD
        Return:
            None
        """

        self.air.districtTracker.requestStatus()
        return self._formatResults()
