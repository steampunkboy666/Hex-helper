import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication,QScrollArea
import ui,config
from data_source import Data
q=QApplication([]);s=config.Settings();s.v['champ_expand_mode']='single';control=ui.ControlWindow(s,s['hotkeys']);changes=[];control.setting_changed.connect(lambda k,v:changes.append((k,v)))
control.champ_all_button.click();assert changes[-1]==('champ_expand_mode','all');assert not control.champ_single_button.isChecked();control.hide()
d=Data(config.CACHE_DIR);assert d.load_cached();ids=list(d.meta['summary'])[:3];w=ui.ChampSelectWindow(ui.Ctx(d,ui.ImageLoader(config.CACHE_DIR),s));w.set_cards([(ids[1],'bench',False),(ids[0],'mine',True),(ids[2],'bench',False)]);w.show();q.processEvents()
assert not any(x.isVisible() for x in w.findChildren(QScrollArea) if x.objectName()=='allHeroRecommendations')
s.v['champ_expand_mode']='all';w.render();q.processEvents()
scroll=w.findChild(QScrollArea,'allHeroRecommendations');assert scroll and scroll.isVisible()
cards=[x for x in scroll.findChildren(ui.HeroCard) if x.isVisible()];assert len(cards)==3
assert cards[0].findChild(ui.Banner).tag=='mine'
assert w.height()<=ui.screens_info()[0]['avail'][3]
w.toggle();q.processEvents();assert w.collapsed and not w.body.isVisible();w.toggle();q.processEvents();assert w.body.isVisible()
s.v['champ_expand_mode']='single';w.render();q.processEvents();w.recommendation_buttons[ids[0]].click();q.processEvents();w.recommendation_buttons[ids[1]].click();q.processEvents();assert w.expanded_hero==ids[1]
w.hide();print('PASS all-expanded scroll, selected hero first, global collapse and exclusive single mode')
