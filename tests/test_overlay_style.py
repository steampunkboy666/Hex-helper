import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from unittest.mock import patch
import winfx
for start,through in ((0,False),(winfx.WS_EX_LAYERED,False),(0,True)):
 with patch.object(winfx.user32,'GetWindowLongW',return_value=start),patch.object(winfx.user32,'SetWindowLongW') as apply,patch.object(winfx,'raise_topmost'):
  winfx.overlay_style(123,click_through=through)
  result=apply.call_args.args[2]
  assert bool(result & winfx.WS_EX_LAYERED)==bool(through or start & winfx.WS_EX_LAYERED)
  assert bool(result & winfx.WS_EX_TRANSPARENT)==through
print('PASS opaque interactive, Qt-managed layered and click-through native styles')
