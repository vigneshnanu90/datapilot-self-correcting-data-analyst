import {Workspace,Results} from './Workspace'
import React,{useState as use,useEffect,useRef} from 'react'
import {createRoot} from 'react-dom/client'
import {ArrowUpRight,ArrowRight,ArrowLeft,Play,Pause,RotateCcw,Check,FileSpreadsheet,ChevronLeft,ChevronRight,X,SkipForward,SkipBack,Download,Maximize,VolumeX,BarChart3,Dot} from 'lucide-react'
import './courtside.css'
import hero from '../assets/hero.png'
import dunk from '../assets/dunk.png'
import swish from '../assets/swish.png'
import clips from './clips'
import './room.css'
import {createCourt, holds, moves, catches} from './courtEngine'
const names=['Planner','Coder','Executor','Reviewer']
const rows=[
 [0,'Read the question','Which category lost the most revenue in September, and which region accounted for most of the drop?','Compare August and September by category, then split the largest fall by region.'],
 [1,'Write the first script','The Coder groups orders by month and category, then tries to sum revenue.',"df.groupby(keys)['revenue'].sum()"],
 [2,'A missing column','The sales file contains units, unit price and discount. The script asked for a column that didn’t exist.',"KeyError: 'revenue'"],
 [1,'Revenue restored.','The Coder calculates revenue after discounts, then groups the orders by month and category.','revenue = units × unit_price × (1 − discount)'],
 [2,'The first result','Electronics fell from ₹18.4 lakh in August to ₹13.1 lakh in September. That’s the largest category decline.','₹5.3 lakh lost  /  28.8% decline'],
 [3,'One more check','The totals match. The regional chart leaves out the currency and the axis labels. The Reviewer sends it back.','Add region names and units in ₹ lakh.'],
 [1,'Label the chart.','The Coder adds region names and labels the revenue axis in lakhs of rupees.','Revenue decline (₹ lakh)'],
 [2,'Run it again.','The totals still match. The South accounts for ₹4.2 lakh of the ₹5.3 lakh decline.','4.2 ÷ 5.3 × 100 ≈ 79%'],
 [3,'Review approved.','The figures reconcile. Both charts now show the units. You can review the answer and accept it.','09 handoffs · 03 runs · 02 fixes']
]
const pts=[[50,32],[74,55],[50,80],[26,55]]
const pad=i=>String(i).padStart(2,'0')
function Brand({click}){return <button className="brand" onClick={click}><svg viewBox="0 0 44 36"><path fill="currentColor" d="M1 2h25a16 16 0 0 1 0 32H1l6-11h18a5 5 0 0 0 0-10H7Z"/></svg>DataPilot</button>}
function Film({type,playing=true,mutedMotion=false,ended}){
 const ref=useRef()
 useEffect(()=>{if(!ref.current)return;ref.current.playbackRate=type==='dunk'?.83:type==='hero'?.78:.96;if(playing&&!mutedMotion)ref.current.play().catch(()=>{});else ref.current.pause()},[playing,mutedMotion])
 return <div className={'film '+type}><img src={{hero,dunk,swish}[type]} alt=""/>{clips[type]&&<video ref={ref} muted playsInline onEnded={ended} aria-hidden='true' disablePictureInPicture preload="auto" src={clips[type]} onPlaying={e=>e.currentTarget.classList.add('live')} onError={e=>e.currentTarget.classList.remove('live')}/>}</div>
}
let launch,receiver,backlog=[]
const roles=['planner','coder','executor','reviewer']
const accept=e=>e&&['start','handoff','error','rejected','approved','failed'].includes(e.type)
window.DataPilot={handleEvent(e){
 if(!accept(e))return false
 if(receiver)receiver({...e})
 else {backlog.push({...e});launch?.()}
 return true
}}
const plays=[
 ['start',0,0],['handoff',0,1],['handoff',1,2],['error',2,1],['handoff',1,2],['handoff',2,3],['rejected',3,1],['handoff',1,2],['handoff',2,3],['approved',3,3]
].map(([type,a,b],i)=>({type,from:roles[a],to:roles[b],attempt:1,i}))
const roster=['14 Planner','27 Coder','35 Executor','07 Reviewer']
function Room({entry,go,setReport,setLive}){
 const court=useRef(), buttons=useRef({}),[state,set]=use({mode:'Demo',step:0,owner:0,runs:0,fixes:0})
 useEffect(()=>{
 const canvas=court.current.querySelector('canvas')
 const reduced=matchMedia('(prefers-reduced-motion: reduce)')
 const film=createCourt(canvas,reduced,freeze)
 let q=[],active,source,mode,paused,stopped,frame,owner,step,runs,fixes,delay,waiting,score,info,connection,finished,dirty,pose
 const update=()=>set({mode,paused,stopped,owner,step,runs,fixes,score,info,connection,finished,waiting})
 function freeze(message){
 stopped=true;paused=true;q=[];film.pause();source?.close();info={heading:'Run stopped',message};update()
 }
 function receive(e){
 if(!accept(e))return
 if(mode!=='Live'||(e.type==='start'&&(finished||stopped)))reset(true)
 if(stopped||finished||score)return
 if(e.type==='failed'){freeze(e.message||'The run stopped.');return}
 if(e.type==='approved'&&!e.report){freeze('The approved result is missing. Restart the stream or run the analysis again.');return}
 q.push(e)
 }
 function reset(live,i=0,stream=false){
 source?.close();source=null;film.clear();active=null;q=[];mode=live?'Live':'Demo';connection='';setLive(!!live)
 paused=stopped=score=finished=false;waiting=true;owner=live?0:plays[i].from===undefined?0:roles.indexOf(plays[i].from)
 pose=holds[owner];dirty=true;delay=0;step=i;runs=[2,4,7].filter(k=>k<i).length;fixes=[3,6].filter(k=>k<i).length
 info=live?{heading:'Ready for tipoff',message:'Waiting for the first agent event.'}:null
 if(!live)q=plays.slice(i)
 else if(stream){
 if(location.protocol==='file:')connection='Serve over HTTP for SSE. Direct events are ready.'
 else{
 source=new EventSource('/api/run/stream'+(entry.run?'?run='+encodeURIComponent(entry.run):''))
 const current=source
 connection='Connecting…'
 source.onopen=()=>{if(source===current){connection='Connected';update()}}
 source.onerror=()=>{if(source===current&&!stopped&&!finished){connection=current.readyState===2?'No live analysis to show. Start one in the workspace.':'Reconnecting…';update()}}
 function read(ev){if(source!==current||ev.type==='error'&&!ev.data)return;try{const e=JSON.parse(ev.data);if(ev.type!=='message')e.type=ev.type;if(e.type==='approved'||e.type==='failed')current.close();receive(e)}catch{connection='Invalid stream message';update()}}
 for(const t of ['message','start','handoff','error','approved','rejected','failed'])source.addEventListener(t,read)
 }}
 update()
 }
 function cue(clip, kind, event, to){
  canvas.dataset.prev=canvas.dataset.play||''
  const v=film.play(clip)
  active={clip,kind,event,to,v,elapsed:0}
  if(!reduced.matches){
   const next=kind==='hold'?[moves[owner],...([[],[],['miss'],['slam']][owner])]:
    kind==='move'?[holds[to],moves[to]]:kind==='slam'?['cheer']:[]
   if(to===1)next.push('reset')
   next.forEach(film.load)
  }
 }
 function possession(repeat=false){
  const clip=owner===1&&(repeat||fixes>0)?'reset':holds[owner]
  cue(clip,'hold',null,owner)
  waiting=false
 }
 function begin(e){
  const start=e.type==='start',reject=e.type==='rejected',error=e.type==='error',approve=e.type==='approved'
  const from=roles.indexOf(e.from??roles[owner]),to=start?0:reject||error?1:approve?3:roles.indexOf(e.to)
  if(!start&&(from!==owner||(!approve&&to!==(error||reject?1:from+1))||((approve||reject)&&from!==3)||(error&&from!==2)||to>3)){freeze('Unexpected handoff. Expected a play from '+names[owner]+'.');return}
  if(mode==='Demo')step=e.i;else step=start?0:step+1
  if(to===2)runs++
  if(error||reject)fixes++
  if(start){owner=0;runs=fixes=0}
  waiting=false
  const row=rows[Math.min(8,step)]
  info={heading:error?'Retry '+(e.attempt||1):reject?'Review returned':approve?'Final shot':mode==='Demo'?(step===8?'The revised chart is back with the Reviewer.':row[1]):names[to]+' working',message:e.message||(mode==='Demo'?(step===8?'The revised chart is back with the Reviewer.':row[2]):''),detail:mode==='Demo'&&step!==8&&!approve?row[3]:'',route:start?'Tipoff':approve?'Reviewer → Basket':names[from]+' → '+names[to]}
  if(start)possession()
  else cue(approve?'slam':error?'miss':moves[from],approve?'slam':'move',e,to)
  update()
 }
 function finish(){
  const {kind,event,to}=active
  film.pause()
  active=null
  owner=to
  if(kind==='slam'){
   setReport(event.report||null)
   score=true
   source?.close()
   q=[]
   info={heading:'Review approved',message:event.message,route:'Basket made'}
   cue('cheer','cheer',null,owner)
  }else if(kind==='cheer'){
   finished=true
   delay=350
  }else if(kind==='move'){
   if(reduced.matches){pose=holds[owner];dirty=true}
   else if(q.length&&owner===2&&fixes>0)begin(q.shift())
   else possession()
  }else if(q.length)begin(q.shift())
  else if(!reduced.matches)possession(true)
  update()
 }
 let last=performance.now()
 function draw(now){
  frame=requestAnimationFrame(draw)
  const dt=Math.min(100,now-last);last=now
  if(stopped||paused)return
  if(dirty&&film.poster(pose))dirty=false
  if(delay>0){delay-=dt;return}
  if(finished){go('report');return}
  if(!active&&q.length)begin(q.shift())
  const a=active
  if(!a)return
  const {clip,v,kind,to}=a
  a.elapsed+=dt
  if(reduced.matches||!v){
   film.pause()
   if(kind==='move'&&owner!==to){owner=to;update()}
   pose=kind==='cheer'?'cheer':holds[owner]
   dirty=!film.poster(pose)
   if(a.elapsed>= (mode==='Demo'?1850:700))finish()
   return
  }
  if(v.error){freeze('Cannot load '+clip+'.mp4');return}
  if(v.readyState<2||v.seeking){if(a.elapsed>30000)freeze('The court video is unavailable. Restart to try again.');return}
  dirty=false
  film.paint(clip)
  if(kind==='move'){
   // The passing relay goes through 35. The backend repair still goes to Coder.
   const carrier=v.currentTime>=catches[clip]?to:clip==='return'&&v.currentTime>=1.15?2:owner
   if(carrier!==owner){owner=carrier;update()}
  }
  if(v.ended)finish()
 }

 function toggle(){
 if(stopped)return
 paused=!paused
 if(paused)film.pause()
 else if(active)film.resume()
 update()
 }
 function key(e){if(e.code==='Space'&&!e.target.closest('button')){e.preventDefault();toggle()}}
 function hide(){if(document.hidden&&!paused)toggle()}
 buttons.current={toggle,restart:()=>reset(mode==='Live',0,true),switcher:()=>reset(mode!=='Live',0,true)}
 receiver=receive
 reset(entry.live,entry.i===8?9:entry.i||0,entry.live&&!backlog.length)
 backlog.splice(0).forEach(receive)
 window.addEventListener('keydown',key);document.addEventListener('visibilitychange',hide)
 frame=requestAnimationFrame(draw)
 return ()=>{receiver=null;source?.close();cancelAnimationFrame(frame);window.removeEventListener('keydown',key);document.removeEventListener('visibilitychange',hide);film.dispose()}
 },[entry])

 const {mode,owner,step,info,paused,stopped,runs,fixes,score,connection,waiting}=state
 return <div className="room">
 <section className="match">
 <div className="arena"><div className="courtView" ref={court}>
 <canvas width="1440" height="1080" role="img" aria-label={'Half court · '+roster[owner]+' in possession'}/>
 <small className="filmTitle"><i/>Film Room　/　{mode}</small>
 </div></div>
 <article aria-live="polite" key={step+mode+score+stopped}>
 <small><i/>{info?.route||mode}　/　{mode==='Demo'?pad(Math.min(step+1,9))+' of 09':'Live'}</small>
 <h2>{info?.heading||'Film Room'}</h2>
 <p>{info?.message}</p>
 {info?.detail&&<code>{info.detail}</code>}
 {connection&&<div className="network">{connection}</div>}
 <div className="actions">
 <button className="solid" disabled={stopped} onClick={()=>buttons.current.toggle()}>{paused?<Play/>:<Pause/>}{paused?'Play':'Pause'}</button>
 <button onClick={()=>buttons.current.restart()}><RotateCcw/>Restart</button>
 </div>
 </article></section>
 <section className="controls">
 <div className="line"><button className="modePick" onClick={()=>buttons.current.switcher()}>{mode==='Demo'?'Go live':'Run demo'} <ArrowRight/></button>
 <div className="meter">{names.map((n,i)=><div className={owner===i?'on':''} key={n}><span/>{n}</div>)}</div>
 <small>{stopped?'Stopped':paused?'Paused':score?'Scored':waiting&&mode==='Live'?'Waiting':roster[owner]}</small></div>
 <div className="stats"><span>{pad(mode==='Demo'?Math.min(9,step+1):step+1)} {mode==='Demo'?(step?'messages':'message'):(step?'events':'event')}</span><span>{pad(runs)} code run{runs===1?'':'s'}</span><span>{pad(fixes)} fix{fixes===1?'':'es'}</span><span>{score?'Review approved':stopped?'Run stopped':'Review pending'}</span></div>
 </section></div>
}

function App(){
 const [draft,save]=use({file:null,question:""}),[report,setReport]=use(null)
 const [page,P]=use('home'),[live,setLive]=use(false),[ok,A]=use(false),[regional,G]=use(false)
 const [reduced,setMotion]=use(matchMedia('(prefers-reduced-motion: reduce)').matches)
 const [hold,setHold]=use(false),[menu,open]=use(false),[entry,setEntry]=use({i:0})
 function go(to){if(to==='home'){setHold(false);setReport(null)};P(to);open(false);window.scrollTo(0,0)}
 function start(i=0){setReport(null);setEntry({i});go('play');A(false)}
 function watch(run){setReport(null);setEntry({live:true,run:run.id,filename:run.filename});go('play')}
 function sample(){setReport(null);go('report')}
 function followUp(){save(d=>({file:d.sent===report.run_id?d.file:null,question:report.suggested_question||'',parent:report.run_id?{id:report.run_id,filename:report.filename}:null}));go('workspace')}
 useEffect(()=>{
  const key=e=>{if(e.key==='Escape'){if(menu)open(false);else go('home')}}
  const vis=()=>setHold(document.hidden||!!document.querySelector('.home video')?.ended)
  window.addEventListener('keydown',key);document.addEventListener('visibilitychange',vis)
  return ()=>{window.removeEventListener('keydown',key);document.removeEventListener('visibilitychange',vis)}
 },[menu])
 useEffect(()=>{launch=()=>{setEntry({live:true});go('play')};if(backlog.length||location.search.includes('live=1'))launch()},[])
 const home=()=>go('home')
 const badge=<small><i/>Self-correcting data analyst</small>
 return <main className={page}>
 {page==='home'&&<Film type="hero" ended={()=>setHold(true)} playing={!hold} mutedMotion={reduced}/>}
 <header><Brand click={home}/>
 {page==='home'?<><nav className={menu?"expanded":""}><button onClick={()=>go('guide')}>How it works</button><button onClick={()=>go('report')}>Sample report</button><button onClick={()=>start(8)}>Watch finish</button></nav><button className="menu" aria-expanded={menu} onClick={()=>open(!menu)}>{menu?"Close":"Menu"}</button><button className="pill" onClick={()=>go('workspace')}>Open workspace <ArrowUpRight/></button></>:<><small className="file"><FileSpreadsheet/>{page==="workspace"?(draft.file?.name||draft.parent?.filename||"Workspace"):report?.filename||(page==="play"&&live?entry.filename||"Live analysis":"sales_2026.csv")}</small><button className="exit" onClick={home}>{page==='play'?'Exit demo':'Home'}<X/></button></>}
 </header>
 {page==='home'?<>
 <section className="lead">{badge}<h1>Sales data.<br/><em>In play.</em></h1><p>Four agents write, run and check the code behind your answer.</p>
 <button className="solid" onClick={()=>start()}><Play fill="currentColor"/> Run sample</button></section>
 <button className="motion" onClick={()=>{if(reduced){setMotion(false);setHold(false)}else setHold(!hold)}} aria-label={hold||reduced?"Play hero video":"Pause hero video"}>{hold||reduced?<Play/>:<Pause/>}</button><footer>{names.map((r,i)=><button key={i} onClick={()=>start([0,1,2,5][i])}><span>0{i+1}</span>{r}<ArrowUpRight/></button>)}</footer></>:
 page==='play'?<Room entry={entry} go={go} setReport={setReport} setLive={setLive}/>: 
 page==='report'&&report?<Results report={report} followUp={followUp}/>:page==='report'?<section className="report"><small><Check/> Reviewer approved　/　September 2026</small><h2>Electronics fell <em>28.8%.</em></h2>
 <p>Electronics had the largest revenue decline. The South accounted for ₹4.2 lakh of the ₹5.3 lakh drop, led by Earbuds X2 and Smartwatch Lite.</p>
 <div className="box"><div className="tabs">{['Monthly revenue','Regional decline'].map((l,i)=><button className={+regional===i?'selected':''} onClick={()=>G(i===1)} key={i}>{l}</button>)}</div>
 <small>{regional?'Decline by region':'Revenue by month'} · ₹ lakh</small>
 {(regional?[['South',4.2],['Other regions',1.1]]:[['August',18.4],['September',13.1]]).map(([l,v])=><div className="bar" key={l}>{l}<div><div style={{width:v/(regional?5:20)*100+'%'}}/></div>{v.toFixed(1)}</div>)}
 <code>{regional?'4.2 ÷ 5.3 × 100 ≈ 79%':'(13.1 − 18.4) ÷ 18.4 × 100 ≈ −28.8%'}</code></div>
 <div className="printOnly"><p>Monthly revenue (₹ lakh) — August 18.4 · September 13.1</p><p>Revenue decline (₹ lakh) — South 4.2 · Other regions 1.1</p><p>Sample analysis · 9 handoffs · 3 runs · 2 fixes · {ok?'Accepted by user':'Awaiting user acceptance'}</p></div><div className="actions"><button className="solid" onClick={()=>A(!ok)}><Check/>{ok?'Accepted by you':'Accept answer'}</button><button onClick={()=>start(8)}>View finish <ArrowUpRight/></button><button onClick={()=>window.print()}><Download/>Print / PDF</button><button onClick={()=>start()}>Replay case</button></div></section>:
 page==='guide'?<section className="report">{badge}<h2>Follow the ball.</h2><p>The ball lands on the agent receiving the message. A failed run sends it back to the Coder. The Reviewer checks the numbers and charts before you accept the answer.</p>
 {['Plan the comparison','Calculate revenue','Catch the missing column','Review the charts'].map((l,i)=><button className="role" key={i} onClick={()=>start([0,3,2,5][i])}><small>0{i+1}</small>{names[i]}<span>{l}</span><ArrowUpRight/></button>)}</section>:
 <Workspace {...{sample,start,watch,draft,save}}/>}
 </main>
}
createRoot(document.getElementById('root')).render(<App/>)


