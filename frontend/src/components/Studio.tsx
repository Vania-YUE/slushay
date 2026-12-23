import React, {useEffect, useState} from 'react';
import {CheckCircle2, Focus, Maximize2, Minimize2, Shrink} from 'lucide-react';

export function Skeleton({study=false}:{study?:boolean}) {
  return <main aria-busy="true" role="status" className={'skeleton '+(study?'lesson':'')}>
    <span className="sr-only">{study?'正在加载学习工作台':'正在加载资料库'}</span>
    <div/>{[1,2,3,4].map(i=><section key={i}><i/><i/><i/></section>)}
  </main>
}

export function Toast({message}:{message:string}) {
  const [visible,setVisible]=useState(true);
  useEffect(()=>{
    setVisible(true);
    const timer=setTimeout(()=>setVisible(false),2600);
    return ()=>clearTimeout(timer);
  },[message]);
  return visible?<div role="status" className="studio-toast"><CheckCircle2 size={17}/>{message}</div>:null;
}

export function ModeButtons({focus,toggle}:{focus:boolean; toggle:()=>void}) {
  const [full,setFull]=useState(Boolean(document.fullscreenElement));
  const [failed,setFailed]=useState(false);
  useEffect(()=>{
    const sync=()=>setFull(Boolean(document.fullscreenElement));
    document.addEventListener('fullscreenchange',sync);
    return ()=>document.removeEventListener('fullscreenchange',sync);
  },[]);
  return <>
    <button className="mode" type="button" aria-pressed={focus} aria-label="沉浸模式"
      data-tip={focus?'退出沉浸模式':'沉浸模式'} onClick={toggle}>{focus?<Shrink/>:<Focus/>}</button>
    {document.fullscreenEnabled && <button className="mode" type="button" aria-pressed={full}
      data-tip={full?'退出全屏':'全屏学习'} aria-label="全屏学习" onClick={async()=>{
        try {
          setFailed(false);
          if(document.fullscreenElement) await document.exitFullscreen();
          else await document.documentElement.requestFullscreen();
        } catch {setFailed(true)}
      }}>{full?<Minimize2/>:<Maximize2/>}</button>}
    {failed&&<button role="alert" onClick={()=>setFailed(false)}>全屏不可用 ×</button>}
  </>
}

// A shared, viewport-clamped tooltip for icon controls, including native dialogs.
export function Tooltips(){
  useEffect(()=>{
    const tip=document.createElement('div');
    tip.className='studio-tip';
    tip.setAttribute('aria-hidden','true');
    let anchor:HTMLElement|null=null, timer=0;
    function hide(){
      clearTimeout(timer);

      anchor=null;
      tip.remove();
    }
    function show(e:Event){
      if(!(e.target instanceof Element))return;
      const button=e.target.closest<HTMLElement>('button');
      if(button===anchor)return;
      hide();
      if(!button?.dataset.tip || button.matches(':disabled') || (e instanceof PointerEvent && e.pointerType==='touch'))return;
      anchor=button;
      tip.textContent=button.dataset.tip;
      timer=window.setTimeout(()=>{
        if(!button.isConnected || document.querySelector('dialog[open]') && !button.closest('dialog'))return hide();
        (button.closest('dialog')||document.body).append(tip);
        const r=button.getBoundingClientRect();
        tip.style.left=Math.max(8,Math.min(innerWidth-tip.offsetWidth-8,r.left+(r.width-tip.offsetWidth)/2))+'px';
        tip.style.top=(r.top>tip.offsetHeight+10?r.top-tip.offsetHeight-7:r.bottom+7)+'px';
      },420);
    }
    function leave(e:PointerEvent){
      if(anchor && !anchor.contains(e.relatedTarget as Node|null)) hide();
    }
    document.addEventListener('pointerout',leave);
    const events=['pointerdown','focusout','scroll','keydown'];
    document.addEventListener('pointerover',show);
    document.addEventListener('focusin',show);
    events.forEach(name=>document.addEventListener(name,hide,true));
    return ()=>{
      hide();
      document.removeEventListener('pointerout',leave);
      document.removeEventListener('pointerover',show);
      document.removeEventListener('focusin',show);
      events.forEach(name=>document.removeEventListener(name,hide,true));
    };
  },[]);
  return null;
}

export function StudioTabs({index, label, children, as: Tag='div', className=''}:{
  as?:'div'|'nav'; className?:string;
  index:number; label:string; children:React.ReactNode;
}) {
  return <Tag className={('studio-tabs '+className).trim()} role={Tag==='nav'?undefined:'group'} aria-label={label}
    style={{'--selected':index,'--count':React.Children.count(children)} as React.CSSProperties}>
    {children}
  </Tag>
}
