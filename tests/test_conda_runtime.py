import sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools.conda_runtime import runtime_dlls
class RuntimeTests(unittest.TestCase):
 def test_only_named_runtime_families_are_added(self):
  with tempfile.TemporaryDirectory(prefix='conda runtime ') as tmp:
   root=Path(tmp);lib=root/'Library'/'bin';lib.mkdir(parents=True)
   wanted=['libssl-3-x64.dll','libcrypto-3-x64.dll','ffi-8.dll','vcruntime140.dll','msvcp140.dll']
   for name in wanted+['mkl_core.dll','avcodec-61.dll','Qt6Core.dll','sqlite3.dll','other.dll']:(lib/name).touch()
   (root/'python3.dll').touch()
   (root/'msvcp140.dll').touch()
   actual=runtime_dlls(root)
   self.assertEqual({p.name for p in actual},set(wanted+['python3.dll']))
   self.assertTrue(all(p.is_absolute() for p in actual))
   self.assertEqual(len(actual),len(set(p.name.lower() for p in actual)))
   self.assertIn(root.resolve()/"msvcp140.dll",actual)
 def test_regular_python_is_untouched(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);(root/'python3.dll').touch();self.assertEqual(runtime_dlls(root),[])
if __name__=='__main__':unittest.main(verbosity=2)
