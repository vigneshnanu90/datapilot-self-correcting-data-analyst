// Each action ends with possession at the next agent. Only holds can repeat.
const holds = ['point', 'handle', 'isolate', 'post']
const moves = ['pass', 'swing', 'inside', 'return']
const catches = {pass:2.53, swing:2.6, miss:4.16, inside:2.55, return:4.15}
const mediaPath = './assets/four/'
function createCourt(canvas, reduced, fail) {
 const ctx=canvas.getContext('2d',{alpha:false})
 const previous=document.createElement('canvas')
 previous.width=canvas.width
 previous.height=canvas.height
 const old=previous.getContext('2d',{alpha:false})
 const media=new Map(), posters=new Map()
 let current, last=-1, fade=0, drawn=false
 function load(clip){
  if(media.has(clip))return media.get(clip)
  const video=document.createElement('video')
  video.muted=true
  video.playsInline=true
  video.preload='auto'
  video.src=mediaPath+clip+'.mp4'
  media.set(clip,video)
  return video
 }
 function poster(name){
  if(!posters.has(name)){
   const image=new Image()
   image.src=mediaPath+name+'.jpg'
   posters.set(name,image)
  }
  const image=posters.get(name)
  if(!image.naturalWidth)return false
  ctx.drawImage(image,0,0,canvas.width,canvas.height)
  drawn=true
  return true
 }
 function pause(){current?.pause()}
 function resume(){
  const v=current
  if(v&&!reduced.matches)v.play().catch(err=>{
   if(current===v&&err.name!=='AbortError')fail('Playback interrupted. Restart the play.')
  })
 }
 function play(clip){
  pause()
  current=null
  canvas.dataset.play=clip
  if(reduced.matches)return null
  const v=current=load(clip)
  if(drawn)old.drawImage(canvas,0,0)
  fade=drawn?0.14:0
  last=-1
  if(v.currentTime!==0)v.currentTime=0
  v.playbackRate=clip==="return"?1.12:1
  resume()
  return v
 }
 function paint(clip){
  const v=current
  if(!v||v.seeking||v.readyState<2)return
  const t=v.currentTime
  if(t===last)return
  last=t
  const [scale,x,y]=camera(clip,t,v.duration,canvas.dataset.prev)
  const w=v.videoWidth/scale,h=v.videoHeight/scale
  ctx.drawImage(v,(v.videoWidth-w)*x,(v.videoHeight-h)*y,w,h,0,0,canvas.width,canvas.height)
  light(ctx,clip,t,scale,x,y)
  if(t<fade){
   ctx.globalAlpha=1-t/fade
   ctx.drawImage(previous,0,0)
   ctx.globalAlpha=1
  }
  drawn=true
 }
 function clear(){
  pause()
  current=null
  drawn=false
  canvas.dataset.play=''
  canvas.dataset.prev=''
  ctx.clearRect(0,0,canvas.width,canvas.height)
 }
 function dispose(){
  clear()
  for(const v of media.values()){v.removeAttribute('src');v.load()}
  media.clear()
 }
 return {load,poster,play,pause,resume,paint,clear,dispose}
}

// Normalized crop anchors keep the next ball handler in view through the cut.
function camera(clip,t,duration,previous){
 const fraction=Math.min(1,t/duration)
 const pulse=Math.sin(Math.PI*fraction)**2
 const ease=(start,end)=>{
  const k=Math.max(0,Math.min(1,(t-start)/(end-start)))
  return k*k*(3-2*k)
 }
 switch(clip){
  case 'point':return [1+.12*pulse,.5,.96]
  case 'pass':return [1+.12*pulse,.50+.48*ease(1.2,2.65),.90-.36*ease(1.2,2.65)]
  case 'reset':return [1+.5*pulse+(previous==='handle'?1.55*(1-ease(0,1.5)):0),.99,.61]
  case 'swing':{
   const right=previous==='handle'?1.55*(1-ease(0,1.58)):0
   const left=ease(1.9,3.24)
   return [1+right+.37*left,1-left,.56]
  }
  case 'isolate':return [1.37+.23*pulse,.08*pulse,.59]
  case 'inside':return [1.37+.13*ease(1,3.2),.39*ease(.6,3.2),.6-.16*ease(1.5,3.2)]
  case 'miss':return [1+.37*(1-ease(0,1.35))+.22*Math.sin(Math.PI*ease(3.1,6))**2,ease(1,3.9),.55]
  case 'post':return [1.50+.16*pulse,.39,.44]
  case 'return':return [1+.5*(1-ease(0,2.7)),.39*(1-ease(0,2.4)),.44]
  case 'slam':return [1+.5*(1-ease(0,1.65))+.34*ease(2.35,4.2),.39+.11*ease(2.3,4),.44-.21*ease(2.3,4)]
  case 'cheer':return [1+.34*(1-ease(0,2.1)),.5,.23]
  default:return [1,.5,.5]
 }
}

// Source plate centres, measured in percent of the uncropped take.
// A short light under the plate follows possession without doubling printed labels.
const tracks={
 point:[[0,50,95],[1,50,95],[2.25,44,94],[3,49,95],[4,50,95]],
 handle:[[0,88,73],[1,85,73],[2,82,77],[3,78,81],[4,72,85],[5,68,90],[6,64,94]],
 reset:[[0,88,73],[4,88,73]],
 isolate:[[0,9,81],[1,11,81],[2,30,82],[2.8,36,84],[3.5,22,83],[4.3,10,83],[6,9,81]],
 post:[[0,43,60],[1,43,60],[2,40,60],[3,41,60],[4,43,60]]
}
function light(ctx,clip,time,scale,x,y){
 const keys=tracks[clip]
 if(!keys)return
 const i=keys.findIndex(a=>a[0]>=time)
 const b=keys[i<0?keys.length-1:i],a=keys[Math.max(0,i-1)]
 const f=i<=0?1:(time-a[0])/(b[0]-a[0])
 const px=(a[1]+(b[1]-a[1])*f)*.01,py=(a[2]+(b[2]-a[2])*f)*.01
 ctx.save()
 ctx.translate((px*scale-x*(scale-1))*ctx.canvas.width,((py+.017)*scale-y*(scale-1))*ctx.canvas.height)
 const glow=ctx.createRadialGradient(0,0,0,0,0,1)
 glow.addColorStop(0,'rgba(255,124,14,.42)')
 glow.addColorStop(1,'rgba(255,124,14,0)')
 ctx.scale(120*scale,35*scale)
 ctx.globalCompositeOperation='screen'
 ctx.fillStyle=glow
 ctx.fillRect(-1,-1,2,2)
 ctx.restore()
}

export {createCourt, holds, moves, catches}
