from unittest import TestCase
from tempfile import TemporaryDirectory
from pathlib import Path
from services.video import DEMO,analyze,clip,load,save,ff

class VideoTest(TestCase):
    def test_video(self):
        import cv2
        with TemporaryDirectory() as folder:
            root = Path(folder)
            raw = DEMO.read_bytes()
            state = analyze(raw,"demo.mp4",root,False)
            project = load(state)
            scenes = project["scenes"]
            self.assertEqual([(s["start"],s["end"]) for s in scenes],[(0,5000),(5000,10000),(10000,15000)])
            for s in scenes:
                capture = cv2.VideoCapture(str(clip(state,s)))
                self.assertTrue(capture.read()[0])
                self.assertEqual(capture.get(cv2.CAP_PROP_FRAME_COUNT),125)
                capture.release()
            scenes[1]["label"] = "Блокнот"
            save(state,project)
            self.assertEqual(load(analyze(raw,"demo.mp4",root))["scenes"][1]["label"],"Блокнот")
            silent = root/"silent.mp4"
            ff("-i",DEMO,"-t","2","-an","-c:v","libx264",silent)
            muted = load(analyze(silent.read_bytes(),"silent.mp4",root))
            self.assertEqual(len(muted["scenes"]),1)
            self.assertFalse(muted["scenes"][0]["subtitle"])

from services.edit import recommend,sheet,srt,validate

class EditingTest(TestCase):
    def test_edit(self):
        scenes = [dict(id=1,start=0,end=2500,subtitle="Текст",label=""),
                  dict(id=2,start=2500,end=6100,subtitle="",label="")]
        for order in [[3],[1,1],[],[True]]:
            with self.assertRaises(ValueError):
                validate(order,scenes)
        self.assertEqual(sheet(scenes,[2,1])[0]["Вход"],"00:02.500")
        self.assertIn("00:00:03,600 --> 00:00:06,100",srt(scenes,[2,1]))
        self.assertEqual(srt(scenes,[2]),"")
        with self.assertRaises(ValueError):
            recommend(scenes[1:])
        with TemporaryDirectory() as folder:
            p = Path(folder)/"test.json"
            save(p,dict(scenes=scenes,order=[2,1]))
            self.assertEqual(load(p)["order"],[2,1])
            self.assertEqual(load(p)["scenes"][0]["subtitle"],"Текст")


    def test_mp4(self):
        import os,cv2,av
        from unittest.mock import patch
        from services.video import render
        from db import Store,posts
        from core import Campaign
        from datetime import datetime,timezone,timedelta
        with TemporaryDirectory() as folder,patch.dict(os.environ,{"PRESENTAI_MEDIA":folder}):
            root=Path(folder)
            state=analyze(DEMO.read_bytes(),"demo.mp4",root,False)
            scenes=load(state)["scenes"]
            scenes[2]["subtitle"]="Третий кадр"
            movie=render(state,scenes,[3,1])
            with av.open(str(movie)) as video:
                self.assertTrue(video.streams.audio)
                self.assertTrue(video.streams.subtitles)
                self.assertAlmostEqual(video.duration/1e6,10,delta=.1)
            def frame(path,at):
                cap=cv2.VideoCapture(str(path))
                cap.set(cv2.CAP_PROP_POS_MSEC,at)
                ok,image=cap.read()
                cap.release()
                self.assertTrue(ok)
                return image.mean(axis=(0,1))
            for at,orig in [(500,10500),(5500,500)]:
                self.assertLess(abs(frame(movie,at)-frame(DEMO,orig)).max(),6)
            db=Store(root/"attach.db")
            when=datetime.now(timezone(timedelta(hours=2)))
            cid=db.save_week(Campaign(start=when.date()),1)
            pid=db.manual(cid,when,dict(topic="Тема",draft="Пост",channel="Telegram",format="Пост",goal="Цель"))
            name=movie.relative_to(root).as_posix()
            db.attach(db.one(posts,pid),name)
            self.assertEqual(Store(root/"attach.db").one(posts,pid).content["video"],name)
            db.attach(db.one(posts,pid),None)
            self.assertNotIn("video",db.one(posts,pid).content)
            silent=root/"silent.mp4"
            ff("-i",DEMO,"-an","-t",1,"-c:v","libx264",silent)
            mute=analyze(silent.read_bytes(),"silent.mp4",root,False)
            self.assertTrue(render(mute,load(mute)["scenes"],[1]).is_file())
