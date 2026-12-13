"""The taskbar drawn INSIDE the Linux desktop (owner 2026-11-09): configuration and launcher scripts, no X11 needed."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
import desktop_computer as d  # noqa: E402


class PanelTests(unittest.TestCase):
    def test_config_has_a_button_per_app_and_the_taskbar(self):
        text = d.panel_config([("Browser", "/h/browser.sh"), ("Terminal", "/h/terminal.sh"), ("Files", "/h/files.sh")])
        self.assertIn("panel_items = PPPTC", text)
        self.assertEqual(text.count("button = new"), 3)
        self.assertIn("button_lclick_command = /h/terminal.sh", text)
        self.assertIn(f"panel_size = 100% {d.PANEL_HEIGHT}", text)
        self.assertIn("panel_position = bottom center horizontal", text)

    def test_a_hub_that_has_the_programs_never_runs_apt(self):
        # live 2026-12-12: which("xvfb") never finds the program (it is Xvfb), so every start ran apt-get update and failed
        have = {"Xvfb", "xauth", "openbox", "xterm", "xdotool", "pcmanfm", "xclip", "tint2", "xsetroot"}
        calls = []
        old_which, old_update, old_install = d.shutil.which, d.box.apt_update, d.box.apt_install
        d.shutil.which = lambda name: "/usr/bin/" + name if name in have else None
        d.box.apt_update = lambda **k: calls.append("update")
        d.box.apt_install = lambda *a, **k: calls.append("install")
        try:
            d._install_packages()
        finally:
            d.shutil.which, d.box.apt_update, d.box.apt_install = old_which, old_update, old_install
        self.assertEqual(calls, [])

    def test_a_missing_optional_package_never_triggers_apt_when_the_essentials_are_there(self):
        have = {"Xvfb", "xauth", "openbox", "xterm", "xdotool", "tint2", "xsetroot"}          # pcmanfm and xclip are missing
        calls = []
        old_which, old_update, old_install, old_root = d.shutil.which, d.box.apt_update, d.box.apt_install, d.box.is_root
        d.shutil.which = lambda name: "/usr/bin/" + name if name in have or name == "apt-get" else None
        d.box.is_root = lambda: True
        d.box.apt_update = lambda **k: calls.append("update")
        d.box.apt_install = lambda *a, **k: calls.append("install")
        try:
            d._install_packages()
        finally:
            d.shutil.which, d.box.apt_update, d.box.apt_install, d.box.is_root = old_which, old_update, old_install, old_root
        self.assertEqual(calls, [])

    def test_a_missing_essential_still_installs_and_names_itself_in_the_error(self):
        import subprocess
        have = {"xauth", "openbox", "xterm", "xdotool"}                                      # Xvfb is missing
        old_which, old_update, old_install, old_root = d.shutil.which, d.box.apt_update, d.box.apt_install, d.box.is_root
        d.shutil.which = lambda name: "/usr/bin/" + name if name in have or name == "apt-get" else None
        d.box.is_root = lambda: True
        d.box.apt_update = lambda **k: subprocess.CompletedProcess([], 100, "", "timed out")
        d.box.apt_install = lambda *a, **k: subprocess.CompletedProcess([], 100, "", "E: dpkg was interrupted")
        try:
            with self.assertRaises(RuntimeError) as ctx:
                d._install_packages()
        finally:
            d.shutil.which, d.box.apt_update, d.box.apt_install, d.box.is_root = old_which, old_update, old_install, old_root
        self.assertIn("absent: Xvfb", str(ctx.exception))

    def test_terminal_leaves_room_for_the_panel(self):
        cmd = d._terminal_command()
        geometry = cmd[cmd.index("-geometry") + 1]
        rows = int(geometry.split("x")[1].split("+")[0])
        self.assertLessEqual(rows * 15, d.HEIGHT - d.PANEL_HEIGHT)

    def test_files_launcher_uses_options_this_pcmanfm_knows(self):
        # the live log said "Unknown option --new-window": this pcmanfm opens a folder window from a plain path
        old = d.shutil.which
        d.shutil.which = lambda name: "/usr/bin/" + name if name == "pcmanfm" else old(name)
        try:
            script = d._launcher_script("s", "files")
        finally:
            d.shutil.which = old
        self.assertIn("exec pcmanfm ", script)
        self.assertNotIn("--new-window", script)
        self.assertNotIn("--no-desktop", script)

    def test_browser_script_finds_chromium_when_clicked(self):
        script = d._launcher_script("s", "browser")
        self.assertTrue(script.startswith("#!/bin/sh"))
        self.assertIn("--no-sandbox", script)
        self.assertIn("find ", script)
        self.assertIsNone(d._launcher_script("s", "unknown"))


class AssetsTests(unittest.TestCase):
    def test_desktop_icons_wallpaper_and_quick_exec(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            scripts = {"browser": "/h/browser.sh", "terminal": "/h/terminal.sh", "files": "/h/files.sh"}
            desktop = d.write_desktop_assets(home, scripts)
            names = sorted(p.name for p in desktop.iterdir())
            self.assertEqual(names, ["Browser.desktop", "Files.desktop", "Terminal.desktop"])
            text = (desktop / "Terminal.desktop").read_text()
            self.assertIn("Exec=/h/terminal.sh", text)
            self.assertIn("Terminal=false", text)
            self.assertTrue((home / ".desktop" / "icons" / "browser.png").exists())
            conf = (home / ".config" / "pcmanfm" / "default" / "desktop-items-0.conf").read_text()
            self.assertIn("wallpaper_mode=color", conf)
            libfm = (home / ".config" / "libfm" / "libfm.conf").read_text()
            self.assertIn("quick_exec=1", libfm)
            self.assertIn("single_click=1", libfm)



    def test_home_screen_sites_open_fixed_https_pages(self):
        script = d._launcher_script("s", "browser", "https://www.youtube.com/")
        self.assertIn("https://www.youtube.com/", script)
        self.assertNotIn(";", script.split("https://www.youtube.com/")[-1])
        with self.assertRaises(ValueError):
            d._launcher_script("s", "browser", "https://evil.example/$(touch /tmp/x)")

    def test_site_icons_join_the_home_screen_only_when_their_script_exists(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            scripts = {"browser": "/h/browser.sh", "terminal": "/h/terminal.sh", "files": "/h/files.sh", "youtube": "/h/youtube.sh"}
            desktop = d.write_desktop_assets(home, scripts)
            names = sorted(p.name for p in desktop.iterdir())
            self.assertIn("YouTube.desktop", names)
            self.assertIn("Browser.desktop", names)
            self.assertNotIn("Search.desktop", names)
            self.assertIn("Exec=/h/youtube.sh", (desktop / "YouTube.desktop").read_text())
            self.assertTrue((home / ".desktop" / "icons" / "youtube.png").exists())

class SizeTests(unittest.TestCase):
    def test_start_size_is_clamped_and_only_applies_to_a_stopped_desktop(self):
        old = (d.WIDTH, d.HEIGHT, d._PHASE)
        try:
            d._PHASE = "stopped"
            d._set_size(900, 1300)
            self.assertEqual((d.WIDTH, d.HEIGHT), (900, 1300))
            d._set_size(99999, 5)
            self.assertEqual((d.WIDTH, d.HEIGHT), (1600, 600))
            d._set_size("x", None)                       # no usable size -> the default landscape screen
            self.assertEqual((d.WIDTH, d.HEIGHT), d.DEFAULT_SIZE)
            d._set_size(99999, 5)
            d._PHASE = "running"
            d._set_size(700, 700)
            self.assertEqual((d.WIDTH, d.HEIGHT), (1600, 600))
        finally:
            d.WIDTH, d.HEIGHT, d._PHASE = old

    def test_small_screens_get_bigger_ui(self):
        old = (d.WIDTH, d.HEIGHT)
        try:
            d.WIDTH, d.HEIGHT = 640, 1070
            small = d.ui()
            d.WIDTH, d.HEIGHT = 1344, 840
            big = d.ui()
        finally:
            d.WIDTH, d.HEIGHT = old
        self.assertGreater(small["fs"], big["fs"])
        self.assertGreater(small["panel"], big["panel"])
        self.assertGreater(small["icon"], big["icon"])

    def test_input_actions_settle_so_their_reply_can_carry_a_picture(self):
        for action in ("click", "key", "type", "scroll", "launch"):
            self.assertIn(action, d.SETTLE)


class AptTests(unittest.TestCase):
    def test_a_stuck_apt_update_is_a_failed_result_not_an_exception(self):
        box = d.box
        saved = (box.subprocess.run, box.is_root, box.prepare_ubuntu_apt_sources, box.shutil.which, box._APT_INDEX_UPDATED_AT)
        seen = {}

        def fake_run(cmd, **kw):
            seen["cmd"] = cmd
            raise box.subprocess.TimeoutExpired(cmd, kw.get("timeout", 1))
        try:
            box.subprocess.run = fake_run
            box.is_root = lambda: True
            box.prepare_ubuntu_apt_sources = lambda: None
            box.shutil.which = lambda name: "/usr/bin/" + name
            box._APT_INDEX_UPDATED_AT = 0
            result = box.apt_update(timeout=5)
        finally:
            box.subprocess.run, box.is_root, box.prepare_ubuntu_apt_sources, box.shutil.which, box._APT_INDEX_UPDATED_AT = saved
        self.assertEqual(result.returncode, 124)
        self.assertIn("timed out", result.stderr)
        self.assertIn("Acquire::http::Timeout=25", seen["cmd"])
        self.assertIn("DPkg::Lock::Timeout=120", seen["cmd"])


class AptRepairTests(unittest.TestCase):
    """Live 2026-12-12: «E: dpkg was interrupted» made the hub desktop fail on every start; apt_install now finishes the cut-off install once and retries."""

    def test_interrupted_dpkg_is_repaired_once_then_the_install_is_retried(self):
        import subprocess
        import computer_box as box
        calls = []

        def fake_run(cmd, **kw):
            calls.append(list(cmd))
            if "install" in cmd and "-f" not in cmd and len([c for c in calls if "xterm" in c]) == 1:
                return subprocess.CompletedProcess(cmd, 100, "", "E: dpkg was interrupted, you must manually run 'dpkg --configure -a' to correct the problem.")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        old = (box.subprocess.run, box.is_root, box.shutil.which)
        box.subprocess.run, box.is_root, box.shutil.which = fake_run, (lambda: True), (lambda name: "/usr/bin/" + name)
        try:
            result = box.apt_install(["xterm"])
        finally:
            box.subprocess.run, box.is_root, box.shutil.which = old
        self.assertEqual(result.returncode, 0)
        self.assertTrue(any(c[:2] == ["dpkg", "--configure"] for c in calls), calls)
        self.assertEqual(len([c for c in calls if "xterm" in c]), 2, calls)

    def test_other_failures_are_not_retried(self):
        import subprocess
        import computer_box as box
        calls = []
        old = (box.subprocess.run, box.is_root, box.shutil.which)
        box.subprocess.run = lambda cmd, **kw: (calls.append(list(cmd)), subprocess.CompletedProcess(cmd, 100, "", "E: Unable to locate package nope"))[1]
        box.is_root, box.shutil.which = (lambda: True), (lambda name: "/usr/bin/" + name)
        try:
            result = box.apt_install(["nope"])
        finally:
            box.subprocess.run, box.is_root, box.shutil.which = old
        self.assertEqual(result.returncode, 100)
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
