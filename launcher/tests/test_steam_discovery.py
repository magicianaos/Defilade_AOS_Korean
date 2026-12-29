"""Exercise the auto and manual Steam discovery paths without starting Steam."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import defilade_patch as D
import launcher


class SteamDiscovery(unittest.TestCase):
    def test_auto_and_browse_return_the_reason_and_log_discovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            steamapps = root / 'steamapps'
            other = root / 'Other'
            game = steamapps / 'common' / 'Defilade'
            subfolder = game / 'subfolder'
            subfolder.mkdir(parents=True)
            for name in (D.EXE_NAME, D.PCK_NAME):
                (game / name).touch()
            (steamapps / 'libraryfolders.vdf').write_text(f'"path" "{other.as_posix()}"', encoding='utf-8')
            manifest = steamapps / f'appmanifest_{D.APP_ID}.acf'
            manifest.write_text(
                f'"appid" "{D.APP_ID}"\n"installdir" "Defilade"\n"buildid" "{D.STEAM_BUILD}"\n'
                '"TargetBuildID" "99999999"\n"StateFlags" "6"\n"LastOwner" "76561198000000000"',
                encoding='utf-8',
            )
            api = launcher.Api.__new__(launcher.Api)
            api._settings = {}
            api._window = Mock()
            api._window.create_file_dialog.return_value = [str(subfolder)]
            webview = Mock(FOLDER_DIALOG=1)
            with patch.object(D, '_steam_roots', return_value=[root]), \
                    patch.object(launcher, 'log_file') as log, \
                    patch.dict(sys.modules, {'webview': webview}):
                auto = api.find_game()
                manual = api.browse()
                self.assertEqual(auto['result'], 'not_genuine')
                self.assertIn('99999999', auto['reason'])
                self.assertEqual(manual, {'error': auto['reason'], 'steam_failed': True})
                self.assertEqual(api._settings, {})
                messages = '\n'.join(call.args[0] for call in log.call_args_list)
                self.assertIn(f'Steam 루트: {root}', messages)
                self.assertIn(f'{manifest.name} 있음', messages)
                self.assertIn(f'{other} · {manifest.name} 없음', messages)
                self.assertIn(auto['reason'], messages)


if __name__ == '__main__':
    unittest.main()
