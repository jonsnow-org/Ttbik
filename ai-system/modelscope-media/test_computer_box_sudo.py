import os, sys, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(__file__))
import computer_box as box


class SudoTests(unittest.TestCase):
    def setUp(self):
        box._SUDO_OK = None

    def test_a_normal_user_with_passwordless_sudo_counts_as_able_to_install(self):
        with mock.patch.object(box, "is_root", return_value=False), mock.patch("shutil.which", return_value="/usr/bin/sudo"), \
                mock.patch("subprocess.run", return_value=mock.Mock(returncode=0)):
            self.assertTrue(box.can_root())

    def test_without_sudo_it_does_not(self):
        with mock.patch.object(box, "is_root", return_value=False), mock.patch("shutil.which", return_value=None):
            self.assertFalse(box.can_root())

    def test_as_root_wraps_the_command_and_keeps_the_environment_for_sudo(self):
        with mock.patch.object(box, "is_root", return_value=False):
            cmd, env = box.as_root(["apt-get", "update"], {"DEBIAN_FRONTEND": "noninteractive"})
        self.assertEqual(cmd[:4], ["sudo", "-n", "env", "DEBIAN_FRONTEND=noninteractive"])
        self.assertEqual(cmd[-2:], ["apt-get", "update"])
        with mock.patch.object(box, "is_root", return_value=True):
            self.assertEqual(box.as_root(["x"], {"A": "1"}), (["x"], {"A": "1"}))


if __name__ == "__main__":
    unittest.main()
