import unittest,tempfile
from pathlib import Path
import sys
_parent=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(_parent/('setup56' if (_parent/'setup56').exists() else 'installatiebroncode')))

class ShortcutTests(unittest.TestCase):
    def test_only_old_owned_version_shortcuts_removed_after_new_ones_exist(self):
        from install_helpers import cleanup_old_shortcuts
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder);target=p/'installed/ABEL PDF Pro.exe';pinned={}
            for name,exe in [('ABEL PDF Pro 5.3.lnk',target),('ABEL PDF Pro 5.1.lnk',p/'other/ABEL PDF Pro.exe'),('ABEL PDF Pro.lnk',target),('Other.lnk',target)]:
                path=p/name;path.touch();pinned[str(path)]=str(exe)
            class Shell:
                def CreateShortcut(self,path):return type('Link',(),{'TargetPath':pinned[path]})()
            removed=cleanup_old_shortcuts(Shell(),[p],target,'ABEL PDF Pro 5.4')
            self.assertEqual(removed,[str(p/'ABEL PDF Pro 5.3.lnk')]);self.assertTrue((p/'ABEL PDF Pro 5.1.lnk').exists());self.assertTrue((p/'ABEL PDF Pro.lnk').exists());self.assertTrue((p/'Other.lnk').exists())

if __name__=='__main__':unittest.main()
