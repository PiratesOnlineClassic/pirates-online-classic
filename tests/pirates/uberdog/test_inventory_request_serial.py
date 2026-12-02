import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pirates.uberdog import DistributedInventoryBase as inventory


class NextMethodOnly:
    def __init__(self):
        self.value = 0

    def next(self):
        self.value += 1
        return self.value


class InventoryRequestSerialTests(unittest.TestCase):
    def test_pending_requests_use_serial_generator_next_method(self):
        cls = inventory.DistributedInventoryBase
        callback = Mock()
        tasks = SimpleNamespace(doMethodLater=Mock(), remove=Mock())
        base = SimpleNamespace(cr=SimpleNamespace(getDo=Mock(return_value=None)))
        with patch.dict(inventory.__builtins__, {"base": base}), \
                patch.object(inventory, "taskMgr", tasks, create=True), \
                patch.object(cls, "InvRequestSerialGen", NextMethodOnly()), \
                patch.object(cls, "GetInvRequests", {}), \
                patch.object(cls, "GetInvRequestId2InvId", {}):
            first = cls.getInventory(100, callback)
            second = cls.getInventory(100, callback)
            self.assertEqual((first, second), (1, 2))
            self.assertEqual(set(cls.GetInvRequests[100]), {1, 2})
            cls.cancelGetInventory(first)
            self.assertEqual(set(cls.GetInvRequests[100]), {2})
            self.assertNotIn(first, cls.GetInvRequestId2InvId)
            tasks.remove.assert_called_once_with("getInventoryTimedOut-1")


if __name__ == "__main__":
    unittest.main()
