import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from radar import core, ideas, transcripts

ITEM = {"id":"video", "url":"https://www.douyin.com/video/7695774571525410074", "title":"我的AI编程实验", "creator":"测试上传者", "creator_id":"douyin:test", "platform":"抖音", "source_id":"browser-douyin", "published":"2026-10-20T12:00:00+08:00", "primary_confirmed":False}
FETCH_ITEM = {**ITEM, "url":"https://www.bilibili.com/video/BV17VJk6AEg7/", "platform":"B站"}


class VideoTextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root/'config.example.json').write_text(json.dumps({'video_text_enabled':True,'local_model_enabled':True,'video_text_limit':2}),encoding='utf-8')
        self.patches = [patch.object(core,'ROOT',self.root),patch.object(core,'DATA',self.root/'data')]
        for p in self.patches:p.start()
        with core.connection() as db: db.execute('INSERT INTO items VALUES (?,?,?)',(ITEM['id'],ITEM['published'],json.dumps(ITEM)))
    def tearDown(self):
        for p in reversed(self.patches):p.stop()
        self.tmp.cleanup()
    def ready(self):
        body='个人实践需要记录真实用时和失败案例，才能进行下一轮改进。'*20
        return {'state':'ready','body':body,'source_url':ITEM['url'],'kind':'本机语音转写','chars':len(body),'timed_text':[{'start':0,'end':30,'text':body}],'sha256':'test','message':'待核对'}
    def test_timestamped_captions_and_duplicate_frames(self):
        text='必须先明确问题并记录失败案例，然后再设计小规模对照实验。'
        segments=transcripts.parse_captions(json.dumps({'events':[{'tStartMs':n*1000,'dDurationMs':1000,'segs':[{'utf8':text+str(n//2)}]} for n in range(10)]}),'json3')
        self.assertEqual(len(segments),5)
        self.assertEqual(segments[0]['end'],2)
        self.assertEqual(segments[-1]['start'],8)
    def test_vtt_and_srt_are_source_text_not_ai_page_summaries(self):
        text='这是一个真实的个人实验，需要保留失败过程和限制。'*3
        value='WEBVTT\n\n00:00:01.000 --> 00:00:04.000\n'+text+'\n\n00:00:05.000 --> 00:00:08.000\n'+text+'下一步验证。\n'
        rows=transcripts.parse_captions(value,'vtt')
        self.assertEqual(rows[0]['start'],1)
        self.assertEqual(rows[1]['end'],8)
    def test_media_urls_cannot_target_localhost_foreign_hosts_or_credentials(self):
        for url in ['http://x.bilivideo.com/a','https://127.0.0.1/a','https://x.bilivideo.com.evil.test/a','https://user:pass@x.bilivideo.com/a','https://x.bilivideo.com:8765/a']:
            with self.assertRaises(transcripts.Unavailable):transcripts.valid_media(url,'B站')
        self.assertTrue(transcripts.valid_media('https://x.bilivideo.com/audio','B站'))
    def test_success_is_cached_and_private_body_is_not_public(self):
        value=self.ready()
        value['source_url']=FETCH_ITEM['url']
        with patch.object(transcripts,'acquire',return_value=value) as acquire:
            transcripts.process([FETCH_ITEM],core.config())
            transcripts.process([FETCH_ITEM],core.config())
            self.assertEqual(acquire.call_count,1)
        public=transcripts.status()['items']['video']
        self.assertNotIn('body',public);self.assertNotIn('timed_text',public)
        report=ideas.decorate({'profile':ideas.PROFILE,'items':[ITEM]})
        self.assertFalse(report['items'][0]['primary_confirmed'])
        self.assertNotIn('idea',report['items'][0])
        stale=ideas.decorate({'profile':ideas.PROFILE,'items':[{**ITEM,'idea':{'kind':'model','claim':'withdrawn'}}]})
        self.assertNotIn('idea',stale['items'][0])
    def test_failure_cooldown_manual_retry_and_no_generated_claim(self):
        with patch.object(transcripts,'acquire',side_effect=transcripts.Unavailable('需要本人验证')) as acquire:
            transcripts.process([FETCH_ITEM],core.config())
            transcripts.process([FETCH_ITEM],core.config())
            self.assertEqual(acquire.call_count,1)
            transcripts.process([FETCH_ITEM],core.config(),force=True)
            self.assertEqual(acquire.call_count,2)
        self.assertEqual(transcripts.states()['video']['state'],'unavailable')
        self.assertNotIn('body',transcripts.states()['video'])
    def test_douyin_waits_for_automatic_browser_queue_without_using_download_budget(self):
        with patch.object(transcripts,'acquire') as acquire:
            result=transcripts.process([ITEM],core.config())
            acquire.assert_not_called()
        self.assertEqual(result['video']['state'],'waiting_browser')
        self.assertIn('自动',result['video']['message'])
    def test_existing_human_review_is_never_replaced(self):
        with core.connection() as db:db.execute('INSERT INTO idea_reviews VALUES (?,?)',('video',json.dumps({'kind':'human','claim':'用户已核对'})))
        with patch.object(transcripts,'acquire') as acquire:
            transcripts.summarize('video',force=True)
            acquire.assert_not_called()
    def test_recording_chunks_are_ordered_and_incomplete_capture_is_rejected(self):
        rid=transcripts.begin_recording({'item_id':'video','duration':60})['recording_id']
        with self.assertRaises(ValueError):transcripts.recording_chunk({'recording_id':rid,'seq':1,'audio':'AA=='})
        transcripts.recording_chunk({'recording_id':rid,'seq':0,'audio':base64.b64encode(b'fixture').decode()})
        result=transcripts.recording_chunk({'recording_id':rid,'seq':1,'audio':'','final':True,'position':15})
        self.assertFalse(result['transcribe'])
        self.assertEqual(transcripts.states()['video']['state'],'unavailable')
        with self.assertRaises(ValueError):transcripts.recording_chunk({'recording_id':'../escape','seq':0})
    def test_short_line_subtitles_offer_relevant_quote_choices(self):
        body='大家好\n我们能不能直接把个人网站转成二维码发给对方\n这可以解决部分求职平台屏蔽链接的问题\n好了今天就到这里谢谢大家观看'
        choices=ideas.evidence_sentences(body)
        self.assertIn('我们能不能直接把个人网站转成二维码发给对方',choices)
        self.assertTrue(all(quote in body for quote in choices))
        passages=ideas.evidence_passages(body)
        self.assertTrue(all(len(quote)>=40 and quote in body for quote in passages))
    def test_selection_retains_chinese_platforms_and_blog_among_many_youtube_results(self):
        rows=[{'id':str(n),'platform':'YouTube'} for n in range(30)]+[{'id':'b'+str(n),'platform':'B站'} for n in range(5)]+[{'id':'blog','platform':'个人博客'}]
        chosen=ideas.choose_candidates(rows,15)
        self.assertEqual(len(chosen),15)
        self.assertEqual(sum(r['platform']=='B站' for r in chosen),4)
        self.assertEqual(sum(r['platform']=='个人博客' for r in chosen),1)
    def test_second_hand_income_and_assets_as_complete_business_are_rejected_even_if_model_agrees(self):
        base={'has_viewpoint':True,'claim':'作者声称可获得月收入八万卢比','evidence':'作者自述在推特上看到别人的故事','novelty':'将自然语言变成应用','use':'建议小规模验证','novelty_type':'个人实验','quote':'这是来源中实际存在的一段足够长的测试证据。'}
        cases=[base,{**base,'claim':'AI在一天内构建完整业务','evidence':'作者描述业务资产，但客户为零','novelty':'使用AI构建业务资产'}]
        for value in cases:
            replies=[{}, {'message':{'content':json.dumps(value)},'done_reason':'stop'}]
            with patch.object(ideas,'request_json',side_effect=replies),patch.object(ideas,'check_summary') as check:
                with self.assertRaises(ValueError):ideas.analyze({**ITEM,'transcript_verified':True},value['quote']*20,{})
                check.assert_not_called()


if __name__=='__main__':unittest.main()
