"""Independent desktop previews; never mutate live game or import equipment."""
import copy
import time
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QScrollArea
import advisor
import itemsets
import report
import ui
import winfx
from preview_samples import SAMPLE_EOG

NAMES = {'champ':'选人参考','shop':'出装推荐','offer3':'强化三选一','offer4':'强化四选一',
         'overview':'强化速查','report':'赛后战报','itemset':'配装导入内容'}

class PreviewShell(QWidget):
    closed = Signal()
    def __init__(self, title):
        super().__init__()
        self.setWindowFlags(Qt.Window | Qt.WindowStaysOnTopHint)
        self.setWindowTitle(title)
        self.setStyleSheet("QWidget{background:#0c1a24;color:#eef3f6;font-family:'Microsoft YaHei UI';font-size:13px;}QPushButton{background:#17303e;color:#e6c068;border:1px solid #34505e;border-radius:6px;padding:6px 12px;}QScrollArea{border:0;}")
    def closeEvent(self,event):
        self.closed.emit()
        event.accept()

class PreviewChamp(ui.ChampSelectWindow):
    ended = Signal()

    def dismiss(self):
        super().dismiss()
        self.ended.emit()


class FeaturePreviews(QObject):
    prepared = Signal(int, object)
    def __init__(self, helper):
        super().__init__(helper)
        self.helper=helper
        self.kind=None
        self.loading=False
        self.error=None
        self.embedded=False
        self.generation=0
        self.hid=None
        self.key_test=False
        self.previous_down=False
        self.deadline=0.0
        def ctx():return ui.Ctx(helper.data,helper.loader,helper.settings)
        self.panel=ui.SidePanel(ctx())
        self.champ=PreviewChamp(ctx())
        self.champ.ended.connect(self.stop)
        self.toolbar=PreviewShell('功能预览 · 模拟数据')
        layout=QVBoxLayout(self.toolbar)
        row=QHBoxLayout()
        self.title=QLabel('功能预览');row.addWidget(self.title,1)
        self.test_button=QPushButton('测试快捷键');self.test_button.setCheckable(True)
        self.test_button.toggled.connect(self._set_key_test);row.addWidget(self.test_button)
        close=QPushButton('结束预览');close.clicked.connect(self.stop);row.addWidget(close)
        layout.addLayout(row)
        self.status=QLabel();self.status.setWordWrap(True);layout.addWidget(self.status)
        self.toolbar.resize(520,100)
        self.toolbar.closed.connect(self.stop)
        helper.control.preview_dismissed.connect(self.stop)
        helper.control.float_preview_requested.connect(self._float_preview)
        self.sheet=PreviewShell('预览 · 模拟数据')
        shell=QVBoxLayout(self.sheet)
        self.sheet_scroll=QScrollArea();self.sheet_scroll.setWidgetResizable(True);shell.addWidget(self.sheet_scroll)
        self.sheet.closed.connect(self.stop)
        self.prepared.connect(self._ready)
        self.timer=QTimer(self);self.timer.setInterval(40);self.timer.timeout.connect(self._poll);self.timer.start()
        self.panel.equipment_lock_changed.connect(self._lock_changed)

    def _blocked(self):
        return self.helper.live is not None or self.helper.phase in ('ChampSelect','InProgress')

    def _float_preview(self, kind):
        if self.embedded and kind == self.kind:
            self.open(kind, floating=True)

    def open(self,kind,*,floating=False):
        if kind not in NAMES:raise ValueError(kind)
        if self._blocked():
            self.helper.log('请在对局外预览，当前继续显示实战推荐')
            return
        if not self.helper.data.meta.get('summary'):
            self.helper.log('英雄数据尚未就绪，加载完成后即可预览')
            return
        self.stop()
        self.kind=kind;self.loading=True;self.error=None
        generation=self.generation
        self.hid=self.helper.data.hero_by_alias('Yone') or next(iter(self.helper.data.meta['summary']))
        control = self.helper.control
        self.embedded = not floating and control.can_inline_preview(kind)
        if self.embedded:
            self.panel.preview_sink = control.show_inline_preview
            control.begin_inline_preview(kind)
        else:
            self.title.setText('预览 · '+NAMES[kind]+' · 模拟数据')
            self.status.setText('正在准备预览数据…')
            self.test_button.setVisible(kind=='shop')
            self.toolbar.show();self.toolbar.raise_()
            _,(l,t,w,h)=ui.logical_game(winfx.screen_rect())
            self.toolbar.move(int(l+(w-self.toolbar.width())/2),int(t+16))
        hid = self.hid
        def prepare():
            try:
                if kind not in ('report',):
                    data=self.helper.data
                    if not (data.ensure_detail(hid,offline=True) or data.ensure_detail(hid)):
                        raise ValueError('暂时没有可用的英雄详情，请更新数据后重试')
                result=None
            except Exception as exc:
                result=str(exc)
            self.prepared.emit(generation,result)
        self.helper.pool.submit(prepare)

    def _ready(self,generation,error):
        if generation!=self.generation or not self.kind:return
        if self._blocked():self.stop();return
        self.loading=False;self.error=error
        if error:
            self._report_error(error)
            return
        self.refresh()
        if self.kind=='champ':
            for cid,_,_ in self.champ.cards:
                self.helper.fetch_detail_async(cid)

    def stop(self):
        self.generation+=1;self.kind=None;self.loading=False;self.error=None
        self.key_test=False;self.deadline=0;self.previous_down=False
        if self.embedded:
            self.helper.control.clear_inline_preview()
        self.embedded=False
        self.panel.preview_sink=None
        self.test_button.blockSignals(True);self.test_button.setChecked(False);self.test_button.blockSignals(False)
        self.panel.dismiss();self.champ.hide();self.sheet.hide();self.toolbar.hide()

    def _report_error(self, error):
        message = '预览失败：' + error
        if self.embedded:
            self.helper.control.preview_caption.setText(message)
        else:
            self.status.setText(message)
        self.helper.log(message)

    def refresh(self,key=None):
        if not self.kind or self.loading or self.error:return
        if self._blocked():self.stop();return
        data,settings=self.helper.data,self.helper.settings
        rect=winfx.screen_rect();kind=self.kind
        try:
            if kind=='champ':
                if key=='champ_expand_mode':
                    self.champ.details_expanded=False;self.champ.expanded_hero=None
                ids=[str(cid) for cid in data.meta['summary'] if str(cid)!=str(self.hid)]
                cards=[(str(self.hid),'mine')]+[(cid,'bench') for cid in ids[:5]]
                if settings['include_teammates']:cards += [(cid,'team') for cid in ids[5:7]]
                from app import order_cards
                self.champ.dismissed=False;self.champ.set_cards(order_cards(cards,data));self.champ.show()
            elif kind=='shop':
                if key in ('shop_trigger_mode','shop_auto_hide_secs','hotkeys'):
                    self.deadline=0;self.previous_down=False
                if not self.key_test or not self.panel.equipment_locked or self._shop_requested():self._show_shop(rect)
                else:self.panel.dismiss()
            elif kind in ('offer3','offer4'):
                detail=data.detail_cached(self.hid) or {}
                rows=max(detail.get('allAugmentsByRarity',{}).values(),key=len,default=[])
                n=3 if kind=='offer3' else 4
                ids=[str(r['augmentId']) for r in rows]
                if len(ids)<n:raise ValueError('当前英雄的强化数据不足，请更新数据后重试')
                self.panel.show_offer(self.hid,advisor.evaluate_offer(data,self.hid,ids[:n],ids[n:n+1]),rect)
            elif kind=='overview':self.panel.show_overview(self.hid,rect)
            elif kind=='report':
                rep=report.parse_eog(copy.deepcopy(SAMPLE_EOG),data)
                self._show_sheet(ui.report_card(ui.Ctx(data,self.helper.loader,settings),rep),'战报预览 · 虚构数据')
            elif kind=='itemset':
                model=itemsets.build_item_set(data,self.hid)
                if not model:raise ValueError('暂无可用配装，请更新数据后重试')
                page=QWidget();layout=QVBoxLayout(page)
                layout.addWidget(ui.lab(ui.esc(model['title']),18,ui.GOLD,True))
                layout.addWidget(ui.lab('仅预览导入内容，不会写入游戏客户端。',11,ui.DIM,wrap=True))
                ctx=ui.Ctx(data,self.helper.loader,settings)
                for block in model['blocks']:
                    layout.addWidget(ui.section_title(ctx,block['type']))
                    for entry in block['items']:
                        item=data.item(entry['id']) or {}
                        row=QHBoxLayout();row.addWidget(ui.PixLabel(ctx,item.get('icon'),32,32,5))
                        row.addWidget(ui.lab(ui.esc(item.get('name') or entry['id']),12),1);layout.addLayout(row)
                self._show_sheet(page,'配装导入预览')
            self._update_status()
        except Exception as exc:
            self.error=str(exc)
            self._report_error(self.error)

    def _show_sheet(self,page,title):
        self.sheet.setWindowTitle(title);self.sheet_scroll.setWidget(page)
        self.sheet.resize(min(720,self.sheet.screen().availableGeometry().width()-40),min(760,self.sheet.screen().availableGeometry().height()-100))
        self.sheet.show();self.sheet.raise_()

    def _show_shop(self,rect):
        builds=self.helper.data.builds(self.hid,1)
        owned=[builds[0]['items'][0]['itemId']] if builds else []
        self.panel.show_shop(self.hid,owned,2200,rect)

    def _update_status(self):
        if self.kind=='shop' and self.key_test:
            mode=self.helper.settings['shop_trigger_mode']
            self.status.setText('按设置的 '+self.helper.settings['hotkeys']['shop']+' 测试'+('按住显示、松开隐藏' if mode=='hold' else '单击显示和自动隐藏')+'；解锁后可拖动。')
        else:self.status.setText('预览持续显示，修改本页设置会即时刷新；点击“结束预览”关闭。')

    def _set_key_test(self,enabled):
        self.key_test=enabled;self.deadline=0;self.previous_down=False
        if self.kind=='shop':self.refresh()

    def _shop_requested(self):
        settings=self.helper.settings
        if settings['shop_trigger_mode']=='hold':return winfx.hotkey_down(winfx.parse_hotkey(settings['hotkeys']['shop']))
        return time.monotonic()<self.deadline

    def _lock_changed(self):
        if self.key_test and self.panel.equipment_locked and self.helper.settings['shop_trigger_mode']=='press':
            self.deadline=time.monotonic()+max(1,int(self.helper.settings['shop_auto_hide_secs']))
        self._update_status()

    def _poll(self):
        if not self.kind:return
        if self._blocked() or self.helper.stop.is_set():self.stop();return
        if self.loading or self.error or self.kind!='shop' or not self.key_test:return
        focus=self.helper.qapp.focusWidget()
        if focus and any(editor is focus or editor.isAncestorOf(focus) for editor in self.helper.control.shortcut_editors.values()):return
        settings=self.helper.settings
        down=winfx.hotkey_down(winfx.parse_hotkey(settings['hotkeys']['shop']))
        if settings['shop_trigger_mode']=='press' and down and not self.previous_down:
            self.deadline=time.monotonic()+max(1,int(settings['shop_auto_hide_secs']))
        self.previous_down=down
        visible=self._shop_requested() or not self.panel.equipment_locked
        if visible and not self.panel.isVisible():self._show_shop(winfx.screen_rect())
        elif not visible and self.panel.isVisible():self.panel.dismiss()
