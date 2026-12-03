"""Selection bookkeeping must use the actual selection click and survive reconnects."""
import sys,unittest
from pathlib import Path
from types import SimpleNamespace as State
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app

RECT=(0,0,1920,1080)
def hits(ids=('a','b','c')):
 return [dict(aid=a,cx=x,cy=.4) for a,x in zip(ids,(.3,.5,.7))]
def helper():
 h=State(offer=hits(),chosen=[],last_click=None,last_card_click=None,offer_t0=90,
   CARD_Y=app.Helper.CARD_Y,REROLL_Y=app.Helper.REROLL_Y,HIDE_Y=app.Helper.HIDE_Y,
   log=Mock(),toast=State(say=Mock()),data=State(augment_name=lambda a:a))
 h.click_zone=lambda r,c:app.Helper.click_zone(h,r,c)
 return h
class ChoiceTests(unittest.TestCase):
 def test_later_battlefield_click_does_not_replace_choice(self):
  h=helper()
  app.Helper.capture_offer_click(h,RECT,(960,450,100))
  h.last_click=(50,950,101)
  with patch('app.time.time',return_value=102),patch('winfx.game_rect',return_value=RECT):
   self.assertEqual(app.Helper.record_choice(h),'b')
  self.assertEqual(h.chosen,['b'])
 def test_followup_battlefield_click_over_old_card_area_keeps_first_pick(self):
  h=helper();app.Helper.capture_offer_click(h,RECT,(576,450,100))
  app.Helper.capture_offer_click(h,RECT,(960,450,100.5));h.last_click=(960,450,100.5)
  with patch('app.time.time',return_value=102),patch('winfx.game_rect',return_value=RECT):
   self.assertEqual(app.Helper.record_choice(h),'a')
 def test_followup_click_in_old_button_bands_keeps_selection(self):
  for y in (770,820):
   h=helper();app.Helper.capture_offer_click(h,RECT,(576,450,100))
   app.Helper.capture_offer_click(h,RECT,(960,y,100.5));h.last_click=(960,y,100.5)
   with patch('app.time.time',return_value=102),patch('winfx.game_rect',return_value=RECT):
    self.assertEqual(app.Helper.record_choice(h),'a')
 def test_candidate_is_bound_to_clicked_snapshot(self):
  h=helper();app.Helper.capture_offer_click(h,RECT,(960,450,100))
  h.offer=hits(('x','y','z'));h.last_click=(960,450,100)
  with patch('app.time.time',return_value=101),patch('winfx.game_rect',return_value=RECT):
   self.assertEqual(app.Helper.record_choice(h),'b')
 def test_explicit_hide_or_reroll_cancels_old_card_candidate(self):
  for y in (770,820):
   h=helper();app.Helper.capture_offer_click(h,RECT,(960,450,100))
   h._offer_observed=(frozenset(x['aid'] for x in h.offer),100.8)  # OCR confirms cards still visible
   app.Helper.capture_offer_click(h,RECT,(960,y,101));h.last_click=(960,y,101)
   with patch('app.time.time',return_value=102),patch('winfx.game_rect',return_value=RECT):
    self.assertIsNone(app.Helper.record_choice(h))
   self.assertEqual(h.chosen,[]);self.assertIsNone(h._maybe)
 def test_new_offer_does_not_reuse_previous_round_click(self):
  h=helper();app.Helper.capture_offer_click(h,RECT,(960,450,89));h.last_click=(960,450,89)
  with patch('app.time.time',return_value=91),patch('winfx.game_rect',return_value=RECT):
   self.assertIsNone(app.Helper.record_choice(h))
 def test_transient_disconnect_and_recovery_preserve_choices(self):
  h=State(live={'time':200},chosen=['a','b'],prev_time=200,game_no=1,previews=State(stop=Mock()),
   settings={'any_mode':False},log=Mock(),ocr=State(stats={'n':0}),bus=State(status=State(emit=Mock())),
   refresh=Mock(),shop_revision=0,shop_state=False,shop_manual=False,offer=hits(),_gone=None,
   note_layout=Mock(),_seen_events=set(),hero_id=None,champ_hero=None,data=State(hero=lambda _:None))
  app.Helper.on_live(h,None)
  self.assertEqual(h.chosen,['a','b']);self.assertIsNotNone(h.live)
  snap={'time':203,'alias':None,'champ_name':None}
  app.Helper.on_live(h,snap)
  self.assertEqual(h.chosen,['a','b']);self.assertEqual(h.game_no,1)
  for _ in range(3):app.Helper.on_live(h,None)
  self.assertIsNone(h.live)
  app.Helper.on_live(h,dict(snap,time=212))
  self.assertEqual(h.chosen,['a','b']);self.assertEqual(h.game_no,1)
  app.Helper.on_live(h,dict(snap,time=1))
  self.assertEqual(h.chosen,[]);self.assertEqual(h.game_no,2)
  h.chosen=['old'];h._new_game_pending=True
  app.Helper.on_live(h,dict(snap,time=250))
  self.assertEqual(h.chosen,[]);self.assertEqual(h.game_no,3)
if __name__=='__main__':unittest.main(verbosity=2)
