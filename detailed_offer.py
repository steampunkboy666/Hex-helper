"""Detailed augment layout adapted from steampunk boy's Hex Helper.
Source: upstream commit 484d1c09157227a6fa3c4844bee68ebbad20ad75, ui.SidePanel.
Original copyright and CC BY-NC-ND 4.0 apply; see LICENSE.
Rendering only: input recognition, scoring and window controls remain shared.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout
from ui import (PixLabel, lab, esc, pct, tier_text, section_title,
                RARITY_COL, TIER_COL, GOLD, TXT, DIM, GREEN, RED, YELLOW)

def render_offer(self, hid, ev, game_rect):
    self._last = lambda: self.show_offer(hid, ev, game_rect)
    ctx, d, S = (self.ctx, self.ctx.data, self.ctx.S)
    lay = self._fresh(game_rect, 'offer')
    hero = d.hero(hid) if hid else None
    detail = d.detail_cached(hid) or {}
    source = detail.get('aug_source')
    label = d.source_label(source) if source else '暂无统计'
    if source == 'opgg':
        label += ' 梯队'
    self.header(lay, hid, '海克斯强化 · %s' % (hero['title'] if hero else '未识别英雄'), '本次评分已选 %d 个 &nbsp;|&nbsp; 强化数据 %s' % (len(ev['chosen']), esc(label)))
    self._n_opts = len(ev['options'])
    rank = sorted((o for o in ev['options'] if o.get('order')), key=lambda o: o['order'])
    if rank:
        lay.addWidget(lab('推荐顺序：' + ' &gt; '.join(("<b style='color:%s'>%s</b>" % (GOLD if i == 0 else TXT, esc(o['name'])) for i, o in enumerate(rank))), S(12), TXT, wrap=True))
    for i, o in enumerate(ev['options']):
        lay.addWidget(_option(self, o, i + 1))
    if ev['chosen']:
        # 紧凑布局也必须保留“已选强化”，它正是本次评分实际使用的列表。
        if self._offer_compact:
            lay.addWidget(lab('已选：' + '、'.join(("<span style='color:%s'>%s</span> %s" % (RARITY_COL[c['rarity']], esc(c['name']), pct(c['wr'], 0) if c['wr'] is not None else tier_text(c['tier'])) for c in ev['chosen'])), S(10), DIM, wrap=True))
        else:
            lay.addWidget(section_title(ctx, '已选强化'))
            lay.addWidget(lab('&nbsp;&nbsp;'.join(("<span style='color:%s'>%s</span> %s" % (RARITY_COL[c['rarity']], esc(c['name']), pct(c['wr'], 0) if c['wr'] is not None else tier_text(c['tier'])) for c in ev['chosen'])), S(11), TXT, wrap=True, width=S(346)))
    if not self._offer_compact:
        lay.addWidget(lab('综合 = 单项胜率 + 组合加分（该英雄高胜率三件组合，真实统计）+ 联动（关键词推断）' + ('· 套路说明按强化描述推断，出装为该英雄真实统计' if ctx.settings['aug_notes'] else '') + ' · 选错了可按撤销键', S(10), DIM, wrap=True))
    self._place(game_rect)

def _option(self, o, idx):
    ctx, S = (self.ctx, self.ctx.S)
    box = QFrame()
    box.setObjectName('opt')
    best = o.get('best')
    box.setStyleSheet('#opt{background:%s;border:1px solid %s;border-radius:8px;}' % ('rgba(230,192,104,0.10)' if best else 'rgba(255,255,255,0.04)', '#a8863e' if best else '#25404f'))
    bl = QHBoxLayout(box)
    bl.setContentsMargins(S(8), S(6), S(8), S(6))
    bl.setSpacing(S(8))
    bl.addWidget(PixLabel(ctx, o['icon'], S(46), S(46), 8, RARITY_COL[o['rarity']]), 0, Qt.AlignTop)
    col = QVBoxLayout()
    col.setSpacing(S(1))
    tcol = TIER_COL.get(o['tier'], DIM)
    rank = '第%d/%d' % (o['rank'], o['total']) if o['rank'] else ''
    pos = {1: '左', 2: '中', 3: '右'}[idx] if self._n_opts == 3 else '从左第%d张' % idx if self._n_opts == 4 else '已识别'
    order = o.get('order')
    col.addWidget(lab("<span style='color:%s'>%s</span> &nbsp;<b>%s</b> &nbsp;<span style='color:%s;font-size:%dpx'>%s</span>%s" % (DIM, pos, esc(o['name']), RARITY_COL[o['rarity']], S(10), o['rname'], "&nbsp; <b style='color:%s'>%s</b>" % (GOLD if best else DIM, '★ 首选' if best else '第%d选' % order) if order else ''), S(14)))
    if o['source'] != 'hero':
        stat = "<span style='color:%s'>暂无该英雄的统计</span>" % DIM
    elif o['wr'] is not None:
        stat = "胜率 <b style='color:%s'>%.1f%%</b> &nbsp; <span style='color:%s'>%s</span> &nbsp; %s" % (GREEN if o['wr'] >= 0.5 else RED, o['wr'] * 100, tcol, tier_text(o['tier']), rank)
    else:
        stat = "梯队 <b style='color:%s'>%s</b> &nbsp; %s%s &nbsp;<span style='color:%s'>(op.gg 无胜率)</span>" % (tcol, tier_text(o['tier']), rank, ' &nbsp; 综合分 %.0f' % o['perf'] if o['perf'] else '', DIM)
    col.addWidget(lab(stat, S(12), TXT))
    lite = self._offer_compact
    if lite:
        note = o.get('note') if ctx.settings['aug_notes'] else None
        line = '综合 <b>%.1f</b>' % (o['final'] * 100) if o.get('final') is not None else ''
        if note and note['styles']:
            line += " &nbsp;<span style='color:%s'>%s</span>" % (GOLD, ' / '.join(note['styles']))
        if line:
            col.addWidget(lab(line, S(11), TXT, wrap=True, width=S(268)))
        if note and note['warn']:
            col.addWidget(lab("<span style='color:%s'>⚠ %s</span>" % (YELLOW, esc(note['warn'])), S(11), TXT, wrap=True, width=S(268)))
        bl.addLayout(col, 1)
        return box
    if o.get('final') is not None:
        parts = ['单项 %.1f' % (o['score'] * 100)]
        if o.get('combo'):
            parts.append("<span style='color:%s'>组合 +%.1f</span>" % (GREEN, o['combo'] * 100))
        if o.get('tag_bonus'):
            parts.append("<span style='color:%s'>联动 %+.1f</span>" % (GREEN if o['tag_bonus'] > 0 else RED, o['tag_bonus'] * 100))
        col.addWidget(lab('综合 <b>%.1f</b> = %s' % (o['final'] * 100, ' '.join(parts)), S(11), TXT))
    ci = o.get('combo_info')
    if ci:
        have = '已选 %s，' % '+'.join((esc(x) for x in ci['have'])) if ci['have'] else ''
        need = [x for x in ci['others'] if x not in ci['have']]
        col.addWidget(lab("<span style='color:%s'>★ 组合</span> %s%s → 胜率 <b>%.1f%%</b>（%d 场）" % (GOLD, have, '再拿 ' + '+'.join((esc(x) for x in need)) if need else '已凑齐', ci['winRate'] * 100, ci['games']), S(11), TXT, wrap=True, width=S(268)))
    fc = {'高': GREEN, '中': GOLD, '一般': DIM}[o['fit']]
    note = o.get('note') if ctx.settings['aug_notes'] else None
    if note:
        style = "适合 <b style='color:%s'>%s</b>" % (GOLD, ' / '.join(note['styles'])) if note['styles'] else "<span style='color:%s'>通用效果，不挑套路</span>" % DIM
        col.addWidget(lab("适配 <b style='color:%s'>%s</b> &nbsp;%s" % (fc, o['fit'], style), S(11), TXT, wrap=True, width=S(268)))
        for s in note['links']:
            col.addWidget(lab("<span style='color:%s'>↔</span> %s" % (GREEN, esc(s)), S(11), TXT, wrap=True, width=S(268)))
        if note['warn']:
            col.addWidget(lab("<span style='color:%s'>⚠ %s</span>" % (YELLOW, esc(note['warn'])), S(11), TXT, wrap=True, width=S(268)))
        b = note['build']
        if b:
            col.addWidget(lab("<span style='color:%s'>出装</span> %s%s：%s" % (DIM, '走%s路线' % b['label'], '（胜率 %.0f%%）' % (b['winRate'] * 100) if b.get('winRate') else '', ' → '.join((esc(n) for n in b['items']))), S(11), TXT, wrap=True, width=S(268)))
        elif note.get('nobuild'):
            col.addWidget(lab('出装 这个英雄很少走对应路线，选了仍按常用出装', S(11), DIM, wrap=True, width=S(268)))
    else:
        col.addWidget(lab("适配 <b style='color:%s'>%s</b> <span style='color:%s'>%s</span>" % (fc, o['fit'], DIM, esc(o['fit_reason'])), S(11), TXT, wrap=True, width=S(268)))
    if o['follow']:
        col.addWidget(lab('后续可搭配：' + ' · '.join(("<span style='color:%s'>%s%s</span>" % (RARITY_COL[f['rarity']], esc(f['name']), '(组合)' if f.get('combo_mate') else '') for f in o['follow'])), S(11), DIM, wrap=True, width=S(268)))
    bl.addLayout(col, 1)
    return box
