import os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtWidgets import QApplication,QPushButton
import config,ui
q=QApplication([]);s=config.Settings();w=ui.ControlWindow(s,s['hotkeys']);w.show();q.processEvents()
assert w.navigation.count()==8
assert w.stack.currentIndex()==0
assert w.settings_window is w
for i in range(8):
 w.navigation.setCurrentRow(i);q.processEvents();assert w.stack.currentIndex()==i
changes=[];w.setting_changed.connect(lambda k,v:changes.append((k,v)))
w.option_checks['show_shop_panel'].toggle();assert changes[-1][0]=='show_shop_panel'
w.offer_zoom.setValue(120);assert changes[-1]==('offer_scale',1.2)
w.shortcut_editors['shop'].setKeySequence('F9');w.save_shortcuts();assert changes[-1][0]=='hotkeys'
w.set_status('ocr','测试异常',False);assert '强化识别异常' in w.home_ready.text()
w.set_checks([{'level':'fail','name':'测试','detail':'异常','fix':'重试'}]);w.add_log('测试日志');assert '测试日志' in w.log.toPlainText()
assert w.shortcut_editors['shop'].isAncestorOf(w) is False
w.navigation.setCurrentRow(0);q.processEvents();assert w.home_page.layout().minimumSize().height()<=w.home_page.height()
print('PASS navigation, settings signals, shortcuts, diagnostic updates and home layout');w.hide()
