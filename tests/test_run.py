from __future__ import annotations

import socket
import unittest

from run import _pick_port, _port_free


class RunCliTests(unittest.TestCase):
    def test_port_free_and_busy_skip(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        busy_port = sock.getsockname()[1]
        try:
            self.assertFalse(_port_free("127.0.0.1", busy_port))
            picked = _pick_port("127.0.0.1", busy_port, attempts=10)
            self.assertNotEqual(picked, busy_port)
            self.assertGreater(picked, busy_port)
            self.assertTrue(_port_free("127.0.0.1", picked))
        finally:
            sock.close()

    def test_config_default_port_not_8090(self):
        from bot_pto.config import Config

        config, tmp = None, None
        from tests.helpers import temp_config, cleanup

        config, tmp = temp_config()
        try:
            self.assertEqual(config.web_port, 8095)
        finally:
            cleanup(tmp)


if __name__ == "__main__":
    unittest.main()
