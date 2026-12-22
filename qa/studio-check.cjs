const {chromium}=require('playwright'),fs=require('fs'),assert=require('node:assert/strict');
const lessons=JSON.parse(fs.readFileSync('examples.json','utf8')), origin='http://127.0.0.1:18768';
(async()=>{
 const b=await chromium.launch({channel:'chrome',headless:true,timeout:10000});
 try{
 const p=await b.newPage({serviceWorkers:'block'}),errors=[];
 p.on('pageerror',e=>{errors.push(e.message);console.log('ERROR',String(e.stack).slice(0,220))});
 p.on('console',m=>{if(m.type()==='error')errors.push(m.text().slice(0,140))});
 p.setDefaultTimeout(4200);
 await p.route('**/*',r=>{
  const u=new URL(r.request().url()),path=u.pathname;
  if(u.origin!==origin)return r.fulfill({contentType:'application/javascript',body:''});
  if(path==='/api/auth/me')return r.fulfill({json:{id:1,username:'admin',role:'admin'}});
  if(path==='/api/quota/me')return r.fulfill({json:{translation:{limit:100,remaining:100},asr:{limit:60,remaining:60}}});
  if(path.startsWith('/api/')){
   const lesson=path.endsWith('/expressions')?{expressions:[]}:path.endsWith('/difficulty')?{estimated_level:'B1',total_tokens:80,unique_lemmas:51,lexical_diversity:0.64,new_ratio:0.62,avg_words_per_sentence:10,speech_rate_wpm:110,top_unknown_lemmas:[]}:path.endsWith('/upgrade-preview')?{sample_diffs:[],integrity_ok:true}:lessons.find(l=>path==='/api/videos/'+l.video.id);
   const json=lesson|| (path==='/api/videos'?lessons.map(l=>({...l.video,sentence_count:l.sentences.length,translated_count:l.sentences.length})):path==='/api/translate'?{zh:'你好',en:'Hello'}:path==='/api/nlp/analyze'?{candidates:[],dictionaries:[],paradigm:[],surface:'Привет'}:[]);
   return r.fulfill({json});
  }
  return r.fulfill({path:(process.env.SLUSHAY_DIST||'dist')+(path==='/'?'/index.html':path)});
 });
 const click=s=>p.locator(s).first().click();
 const snap=async name=>{await p.waitForTimeout(270);await p.screenshot({path:name+'.png'})};
 for(const [width,height] of [[1440,900],[1024,768],[768,1024],[390,844]]){
  await p.setViewportSize({width,height});
  await p.goto(origin+'/');
  if(width===1024) await p.emulateMedia({reducedMotion:'reduce'});
  if(width===768) await click('[aria-label="切换深浅色主题"]');
  await p.getByRole('button',{name:'Русский'}).click();
  await p.waitForSelector('.unit');
  await snap('shelf'+width);
  console.log('library',width,await p.evaluate(()=>document.body.scrollWidth));
  if(width>960){await click('.rail-toggle');await p.waitForTimeout(240);await click('.rail-toggle')}
  await click('.unit');
  await p.waitForSelector('.word-token');
  await p.getByText('智能断句预览',{exact:true}).first().click();
  await p.getByRole('dialog').waitFor();
  await snap('preview'+width); await p.keyboard.press('Escape');
  await p.setInputFiles('#study-file','silent.wav');
  await p.waitForFunction(()=>document.querySelector('video')?.readyState>=1);
  await click('[aria-label="播放/暂停"]');
  await p.waitForFunction(()=>document.querySelector('video').currentTime>.05);
  await click('[aria-label="播放/暂停"]');
  await click('[aria-label="下一句"]');
  await p.waitForTimeout(180);
  console.log('seek',await p.evaluate(()=>document.querySelector('video').currentTime));
  await p.mouse.move(1,1);
  await snap('study'+width);
  const playing = p.getByRole('button',{name:'播放/暂停',pressed:true});
  assert(await playing.evaluate(el=>{
    const bg=getComputedStyle(el).backgroundColor;
    return getComputedStyle(el).color!==bg && getComputedStyle(el.querySelector('svg')).color!==bg;
  }), 'Playback label and icon must remain visible in both themes');
  assert(await p.evaluate(()=>document.querySelector('.study-transcript').scrollWidth===document.querySelector('.study-transcript').clientWidth));
  await click('[aria-label="下一句"]');
  await p.waitForFunction(()=>document.querySelector('video').currentTime>=4.55);
  await click('[aria-label="重播当前句"]');
  await click('[aria-label="上一句"]');
  await p.waitForFunction(()=>document.querySelector('video').currentTime<3);
  await click('[aria-label="快进 5 秒"]');
  await p.waitForFunction(()=>document.querySelector('video').currentTime>5);
  await click('[aria-label="快退 5 秒"]');
  await p.waitForFunction(()=>document.querySelector('video').currentTime<3);
  await p.evaluate(()=>document.querySelector('video').pause());
  if(width===1440){
    await click('[aria-label="全屏学习"]');await p.waitForFunction(()=>!!document.fullscreenElement);
    await click('[aria-label="全屏学习"]');await p.waitForFunction(()=>!document.fullscreenElement);
  }
  console.log(width,await p.evaluate(()=>['body','.study-transcript','.study-media','.study-tools','.study-play','.study-cue'].map(s=>{let e=document.querySelector(s);return [e.clientWidth,e.clientHeight,e.scrollWidth-e.clientWidth]})));
  await click('[aria-label="沉浸模式"]');await p.waitForSelector('.study[data-focus=true]');await p.keyboard.press('Escape');
  await click('[aria-label="单句循环"]');await p.waitForSelector('[aria-label="单句循环"][aria-pressed=true]');
  await p.selectOption('[aria-label="播放倍速"]',{index:1});
  await p.selectOption('[aria-label="字幕显示模式"]','source_only');
  assert.equal(await p.locator('.study-copy .study-zh').count(),0);
  await p.selectOption('[aria-label="字幕显示模式"]','all');
  await click('.study-cue:nth-child(2) .word-token');
  await p.waitForFunction(()=>document.querySelector('video').currentTime>=4.5);
  await click('[aria-label="关闭词卡"]');
  await click('.word-token');await p.waitForFunction(()=>{const v=document.querySelector('video');return v.currentTime>0.4&&v.currentTime<2.5&&!v.paused});await p.waitForSelector('.study-word');
  await snap('word'+width);
  console.log('word',await p.locator('.study-inspector').boundingBox());
  await click('.save-word');await p.waitForSelector('[data-saved=true]');
  await click('[aria-label="关闭词卡"]');
  await p.evaluate(()=>document.querySelector('video').pause());
  await click('[aria-label="语料库"]');await p.getByRole('dialog').getByRole('button',{name:'复习'}).click();await snap('corpus'+width);
  assert(await p.getByRole('group',{name:'语料库栏目'}).isVisible());await p.keyboard.press('Escape');
  for(const label of ['设置','导入字幕','深度分析']){
    if(label==='导入字幕')await p.getByRole('button',{name:'阅读设置'}).click();
    await click('.study button[aria-label="'+label+'"]');await p.waitForSelector('dialog[open]');await snap(label+width);await click('dialog .studio-tabs button:nth-child(2)');await click('dialog .studio-tabs button:first-child');
    assert(await p.locator('dialog .studio-tabs button:first-child').getAttribute('aria-pressed')==='true');
    assert(await p.evaluate(()=>document.querySelector('dialog').scrollWidth<=innerWidth));await p.keyboard.press('Escape');
  }
 }
 await p.goto(origin+'/');await p.getByRole('button',{name:'Español'}).click();await click('.unit');await p.waitForSelector('.study-copy [lang=es]');
 console.log('es OK',errors);assert.deepEqual(errors,[]);
 }finally{await b.close()}
})().catch(e=>{console.log(String(e).slice(0,700));process.exitCode=1})
