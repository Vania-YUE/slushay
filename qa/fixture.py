import sys,os,tempfile,json,pathlib,faulthandler
faulthandler.dump_traceback_later(12,exit=True)
sys.path.insert(0,str(pathlib.Path(sys.executable).parents[2]))
with tempfile.TemporaryDirectory(dir='.') as td:
 os.environ['SLUSHAY_DB_PATH']=str(pathlib.Path(td,'qa.db').resolve())
 from app.db import init_db
 from app.routers.videos import list_videos,seed_sample_video,get_video
 init_db()
 assert list_videos()==[]
 for lang in ['ru','es']:seed_sample_video(lang)
 json.dump([get_video(v['id']) for v in list_videos('all')],open('examples.json','w'))
import wave
with wave.open('silent.wav','wb') as w:
 w.setparams((1,2,8000,0,'NONE',''))
 w.writeframes(bytes(8000*2*45))
