import os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtWidgets import QApplication,QPushButton,QScrollArea
import ui,config
from data_source import Data
q=QApplication([]);d=Data(config.CACHE_DIR);assert d.load_cached()
ids=list(d.meta['summary'])[:3]
settings=config.Settings();settings.v["champ_expand_mode"]="single"
w=ui.ChampSelectWindow(ui.Ctx(d,ui.ImageLoader(config.CACHE_DIR),settings))
w.set_cards([(ids[0],'mine',True),(ids[1],'bench',False),(ids[2],'bench',False)]);w.show();q.processEvents()
def click(hid):
    w.recommendation_buttons[hid].click();q.processEvents()
    shown=[x for x in w.findChildren(QScrollArea) if x.objectName()=='heroRecommendations' and x.isVisible()]
    assert len(shown)==int(w.details_expanded)
assert not w.details_expanded
click(ids[0]);assert w.expanded_hero==ids[0]
click(ids[1]);assert w.expanded_hero==ids[1]
assert w.recommendation_buttons[ids[0]].text()=='展开推荐'
click(ids[2]);assert w.expanded_hero==ids[2]
click(ids[2]);assert not w.details_expanded
click(ids[1]);w.set_cards([(ids[0],'mine',True),(ids[2],'bench',False)]);q.processEvents()
assert not w.details_expanded
print('PASS current/bench exclusive expansion, collapse and removed hero');w.hide()
