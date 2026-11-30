"""Page entries open persistent previews and retain responsive settings navigation."""
import os,sys,time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication,QPushButton
from PySide6.QtTest import QTest
import app,config
from data_source import DETAIL_TTL
q=QApplication([])
with patch.object(config.Settings,'save'),patch.object(app.Helper,'fetch_detail_async'):
 h=app.Helper(q,SimpleNamespace(demo=False,minimized=False))
 button=h.control.preview_buttons['shop'];button.click()
 assert '尚未就绪' in h.control.log.toPlainText()
 assert h.data.load_cached()
 hid=h.data.hero_by_alias('Yone');det=h.data.ensure_detail(hid,offline=True)
 with patch('data_source.time.time',return_value=det['fetched_at']+DETAIL_TTL+1):assert h.data.detail_stale(hid)
 h.control.resize(780,640);h.control.show();q.processEvents()
 assert h.control.layout().sizeHint().height()<=h.control.height()
 assert set(h.control.preview_buttons)=={'champ','shop','offer3','offer4','overview','report','itemset'}
 assert not any(b.text()=='功能预览' for b in h.control.home_page.findChildren(QPushButton))
 button.click()
 end=time.monotonic()+4
 while h.previews.loading and time.monotonic()<end:QTest.qWait(20)
 assert h.previews.error is None and h.previews.panel.isVisible()
 assert not h.side.isVisible() and h.previews.panel._mode=='shop'
 h.control.shop_mode_combo.setCurrentIndex(1);q.processEvents()
 assert h.settings['shop_display_mode']=='original' and h.previews.panel._mode=='shop'
 h.control.preview_buttons['offer3'].click()
 end=time.monotonic()+4
 while h.previews.loading and time.monotonic()<end:QTest.qWait(20)
 assert h.previews.kind=='offer3' and h.previews.panel._mode=='offer'
 h.previews.toolbar.close();QTest.qWait(250)
 assert h.previews.kind is None and not h.previews.panel.isVisible()
 h.quit()
print('PASS page entries, menu, cache expiry, settings refresh and manual close')
