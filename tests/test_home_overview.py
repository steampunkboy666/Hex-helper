import os,sys
from pathlib import Path
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication,QPushButton
import ui,config
q=QApplication([]);s=config.Settings()
for k in ('show_champ_select','show_shop_panel','show_offer_panel','post_game_report','augment_ocr'):s.v[k]=True
w=ui.ControlWindow(s,s['hotkeys']);w.show();q.processEvents()
assert '逐项' in w.home_setup_note.text() and '预览' in w.home_setup_note.text()
for key,page in (('show_champ_select',1),('show_shop_panel',2),('show_offer_panel',3),('post_game_report',4)):
 assert '已开启' in w.home_feature_states[key].text()
 w.home_feature_buttons[key].click();assert w.navigation.currentRow()==page
w.home_setup_button.click();assert w.navigation.currentRow()==1
w.option_checks['show_shop_panel'].setChecked(False)
assert '已关闭' in w.home_feature_states['show_shop_panel'].text()
w.shop_mode_combo.setCurrentIndex(1);assert '详细版' in w.home_feature_hints['show_shop_panel'].text()
w.shop_press_button.click();assert '按一下' in w.home_feature_hints['show_shop_panel'].text()
w.offer_mode_combo.setCurrentIndex(1);assert '详细版' in w.home_feature_hints['show_offer_panel'].text()
w.set_status('data','16.23 版',True);w.set_status('ocr','就绪',True)
assert '已就绪' in w.home_ready.text()
w.setting_changed.emit('augment_ocr',False);w.set_status('ocr','已关闭',None)
assert '准备' not in w.home_ready.text()
w.setting_changed.emit('augment_ocr',True);w.set_status('ocr','测试异常',False)
assert '强化识别异常' in w.home_ready.text() and not w.home_diagnostics.isHidden()
w.navigation.setCurrentRow(0)
for width,height in ((900,640),(760,520)):
 w.resize(width,height);q.processEvents()
 assert w.home_page.width()<=w.stack.width()
 assert w.home_page.layout().minimumSize().height()<=w.home_page.height()
 for button in w.home_feature_buttons.values():
  assert button.x()>=0 and button.geometry().right()<w.home_page.width()
 scroll=w.stack.currentWidget();scroll.ensureWidgetVisible(w.home_feature_buttons['post_game_report']);q.processEvents()
 assert w.home_feature_buttons['post_game_report'].geometry().bottom()<=w.home_page.height()
assert not any(b.text() in ('功能预览','功能设置') for b in w.home_page.findChildren(QPushButton))
w.hide();print('PASS home setup guidance, feature states, navigation, disabled OCR and small layout')
