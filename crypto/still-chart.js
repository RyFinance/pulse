const StillChart=(()=>{
 const DAY=86400;
 const families=[
  ['Cursor',['Crosshair','Pointer','Pan']],
  ['Trend lines',['Trend line','Ray','Horizontal','Vertical','Parallel channel']],
  ['Gann / Fibonacci',['Gann fan','Fib retracement','Fib extension']],
  ['Patterns',['ABCD','Triangle','Head and shoulders']],
  ['Forecast / positions',['Price projection','Long position','Short position']],
  ['Shapes',['Rectangle','Ellipse','Polyline']],
  ['Annotations',['Text note','Price label','Arrow']],
  ['Icons',['★','⚑','▲','▼']]
 ];
 const pointCount={'Horizontal':1,'Vertical':1,'Price label':1,'Text note':1,'★':1,'⚑':1,'▲':1,'▼':1,
  'Parallel channel':3,'Fib extension':3,Triangle:3,ABCD:4,'Head and shoulders':5,Polyline:3,
  'Long position':3,'Short position':3};
 const labels={Measure:'Measure the price and time between two points',Zoom:'Drag or pick two points to zoom',Magnet:'Snap to nearest candle OHLC',
  Stay:'Keep the selected drawing tool after completion',Lock:'Lock drawings against changes',Hide:'Hide drawings',Sync:'Share drawings across this ticker’s chart ranges',
  Remove:'Remove selected or last drawing. Shift-click clears this view.'};
 const controls=Object.keys(labels);
 const state={tool:'Crosshair',magnet:false,stay:false,lock:false,hide:false,sync:true,
  projection:true,volume:true,ema:false,log:false, pending:[],selected:null};
 let mounted;
 function getStore(key){
  try{return JSON.parse(localStorage.getItem(key)||'[]')}catch{return []}
 }
 function putStore(key,rows){try{localStorage.setItem(key,JSON.stringify(rows))}catch{}}
 const fmt=x=>Number(x).toLocaleString(undefined,{maximumSignificantDigits:6});
 const change=(a,b)=>((b/a-1)*100).toFixed(2)+'%';
 const date=(t,wide)=>new Date(t*1000).toLocaleString(undefined,wide?
  {month:'short',year:'2-digit'}:{month:'short',day:'numeric',hour:'numeric'});
 const clamp=(n,a,b)=>Math.min(b,Math.max(a,n));

 function forecast(hourly,posts){
  if(hourly.length<49)return null;
  const last=hourly.at(-1), deltas=[];
  for(let i=hourly.length-1;i>=24;i-=24){
   if(hourly[i][0]-hourly[i-24][0]===DAY)deltas.push(Math.log(hourly[i][4]/hourly[i-24][4]));
  }
  if(deltas.length<2)return null;
  const mean=deltas.reduce((sum,n)=>sum+n,0)/deltas.length;
  const vol=Math.min(.25,Math.max(.005,Math.sqrt(deltas.reduce((sum,n)=>sum+(n-mean)**2,0)/(deltas.length-1))));
  const authors=new Map();
  for(const post of [...posts].sort((a,b)=>b.posted-a.posted)){
   const age=(Date.now()/1000-post.posted)/3600;
   if(age<0||age>48||!['Bullish','Bearish'].includes(post.bias)||authors.has(post.author))continue;
   authors.set(post.author, (post.bias==='Bullish'?1:-1)*Math.pow(.5,age/18));
  }
  const weights=[...authors.values()];
  const sentiment=weights.reduce((a,b)=>a+b,0)/Math.max(3,weights.reduce((a,b)=>a+Math.abs(b),0));
  const rows=[],band=[];
  let close=last[4];
  const base=last[0]+3600;
  for(let day=1;day<=7;day++){
   const open=close;
   const t=base+day*DAY;
   close=open*Math.exp(vol*.32*sentiment*Math.pow(.82,day-1));
   rows.push([t,open,Math.max(open,close)*Math.exp(vol*.48),
    Math.min(open,close)*Math.exp(-vol*.48),close,0]);
   band.push([t,close*Math.exp(-vol*Math.sqrt(day)),close*Math.exp(vol*Math.sqrt(day))]);
  }
  return {rows,band,sentiment,count:authors.size,last};
 }

 function attach(box,toolbar,readout,legend,model){
  if(mounted)mounted.dispose();
  const canvas=document.createElement('canvas');
  canvas.className='stillCanvas';
  canvas.tabIndex=0;
  canvas.setAttribute('aria-label',model.coin+' candlestick chart with drawing tools');
  canvas.setAttribute('role','img');
  box.replaceChildren(canvas);
  const context=canvas.getContext('2d');
  const history=model.bars;
  let historical=history;
  const outlook=forecast(model.hourly,model.posts);
  if(!historical.length){box.textContent='Chart history unavailable.';return}
  const start=model.initialStart??historical[0][0], end=historical.at(-1)[0];
  let step=model.step;
  const identity=model.venue+' '+model.contract;
  const matching=mounted?.identity===identity&&mounted?.range===model.range;
  state.pending=[];
  state.selected=null;
  let viewport=matching?mounted.viewport:null;
  let vertical=matching?mounted.vertical:null;
  let width,height,axes,point,drag,dragged=false;
  let drawings=getStore(storeKey());
  function storeKey(){return 'still.drawings.'+identity+(state.sync?'':'.'+model.range)}
  function persist(){putStore(storeKey(),drawings)}
  const dropdowns=families.map(([name,options])=>'<select aria-label="'+name+'"><option value="">'+name+'</option>'+
   options.map(tool=>'<option>'+tool+'</option>').join('')+'</select>').join('');
  toolbar.innerHTML=dropdowns+controls.map(k=>'<button data-action="'+k+'" title="'+labels[k]+'">'+k+'</button>').join('')+
   '<button data-action="+" title="Zoom in">+</button><button data-action="−" title="Zoom out">−</button><button data-action="Fit" title="Reset zoom">Fit</button>'+
   ['Projection','Volume','EMA','Log','Export'].map(k=>'<button data-action="'+k+'"'+(k==='EMA'?' title="EMA 20 and 50"':'')+'>'+k+'</button>').join('');
  function settings(){
   toolbar.querySelectorAll('select').forEach(select=>{select.value=[...select.options].some(o=>o.value===state.tool)?state.tool:'';select.disabled=state.lock&&select.getAttribute('aria-label')!=='Cursor'});
   const toggles={Magnet:state.magnet,Stay:state.stay,Lock:state.lock,Hide:state.hide,Sync:state.sync,Projection:state.projection,Volume:state.volume,EMA:state.ema,Log:state.log,Measure:state.tool==='Measure',Zoom:state.tool==='Zoom'};
   toolbar.querySelectorAll('button').forEach(button=>{
    const key=button.dataset.action;
    if(key in toggles)button.setAttribute('aria-pressed',toggles[key]);
    if(key==='Remove')button.disabled=state.lock;
   });
   canvas.style.cursor=['Pan','Pointer'].includes(state.tool)?state.tool==='Pan'?'grab':'default':'crosshair';
  }
  toolbar.onchange=e=>{if(e.target.value){state.tool=e.target.value;state.pending=[];settings();paint()}};
  toolbar.onclick=e=>{
   const key=e.target.dataset.action;
   if(!key)return;
   if(key==='Measure'||key==='Zoom'){state.tool=key;state.pending=[]}
   else if(key==='Remove'&&!state.lock){
    if(e.shiftKey){if(window.confirm('Remove all drawings in this view?'))drawings=[]}
    else if(state.selected===null)drawings.pop();
    else drawings.splice(state.selected,1);
    state.selected=null;persist();
   }else if(key==='Sync'){state.sync=!state.sync;drawings=getStore(storeKey());state.selected=null}
   else if(key==='Fit'){viewport=null;vertical=null}
   else if(key==='+'||key==='−'){zoom(key==='+'?.72:1.4)}
   else if(key==='Export'){const bridge=window.webkit?.messageHandlers?.saveChart;if(bridge)bridge.postMessage({name:model.contract,data:canvas.toDataURL().split(',')[1]});else{const a=document.createElement('a');a.download=model.contract+'.png';a.href=canvas.toDataURL();a.click()}}
   else if(['Magnet','Stay','Lock','Hide','Projection','Volume','EMA','Log'].includes(key)){
    const prop=key.toLowerCase();state[prop]=!state[prop];state.pending=[];
    if(key==='Lock'&&state.lock)state.tool='Crosshair';
    if(key==='Log')vertical=null;
   }
   settings();paint();
  };
  function line(x1,y1,x2,y2,color='#629eff',dashes=[]){
   context.beginPath();context.setLineDash(dashes);context.strokeStyle=color;context.moveTo(x1,y1);context.lineTo(x2,y2);context.stroke();context.setLineDash([]);
  }
  function text(s,x,y,color='#b4b4ba'){context.fillStyle=color;context.fillText(s,x,y)}
  const green='#3fbf7f',red='#ef676b',gray='#a1a1aa';
  function zoom(factor,t){
   if(!axes)return;
   const middle=t??(axes.from+axes.to)/2;
   const span=clamp((axes.to-axes.from)*factor,model.step*6,1830*DAY);
   const ratio=clamp((middle-axes.from)/(axes.to-axes.from),0,1);
   viewport=[middle-span*ratio,middle+span*(1-ratio)];
  }
  function paint(){
   width=canvas.clientWidth;height=canvas.clientHeight;
   if(width<120||height<140)return;
   const ratio=window.devicePixelRatio||1;
   if(canvas.width!==Math.round(width*ratio)||canvas.height!==Math.round(height*ratio)){
    canvas.width=Math.round(width*ratio);canvas.height=Math.round(height*ratio);
   }
   context.setTransform(ratio,0,0,ratio,0,0);
   context.fillStyle='#1b1b1e';context.fillRect(0,0,width,height);
   context.font='11px Menlo, monospace';context.lineWidth=1;
   const projected=state.projection&&outlook;
   const future=projected?outlook.rows:[];
   const max=future.at(-1)?.[0]??end;
   const margin=model.step*.55;
   const [from,to]=viewport||[start-margin,max+(projected?DAY*.55:margin)];
   if(from<history[0][0]-model.step&&model.moreHistory)model.moreHistory();
   historical=model.daily?.length&&model.step===3600&&from<model.hourly[0][0]-3600
     ? [...model.daily.filter(b=>b[0]<model.hourly[0][0]-DAY),...model.hourly]
     : history;
   step=historical!==history?DAY:model.step;
   const left=9,right=width-74,top=18,bottom=height-(state.volume?68:30);
   const visible=historical.filter(b=>b[0]>=from&&b[0]<=to);
   const predicted=future.filter(b=>b[0]>=from&&b[0]<=to);
   const all=[...visible,...predicted], band=projected?outlook.band.filter(b=>b[0]>=from&&b[0]<=to):[];
   const prices=all.length?all:historical.slice(-10);
   let low=Math.min(...prices.map(b=>b[3]),...band.map(b=>b[1]));
   let high=Math.max(...prices.map(b=>b[2]),...band.map(b=>b[2]));
   const pad=(high-low||high*.05)*.065;low=Math.max(low*.5,low-pad);high+=pad;
   const scale=p=>state.log?Math.log(Math.max(p,Number.MIN_VALUE)):p;
   const inverse=p=>state.log?Math.exp(p):p;
   const [lo,hi]=vertical||[scale(low),scale(high)];
   const base=lo,span=hi-lo||1;
   const x=t=>left+(t-from)*(right-left)/(to-from);
   const y=p=>bottom-(scale(p)-base)*(bottom-top)/span;
   const timeAt=a=>from+(a-left)*(to-from)/(right-left);
   const priceAt=a=>inverse(base+(bottom-a)*span/(bottom-top));
   axes={x,y,from,to,max,timeAt,priceAt,left,right,top,bottom,lo,hi,height};
   for(let i=0;i<=5;i++){
    const level=inverse(base+span*i/5);line(left,y(level),right,y(level),'#333338');text(fmt(level),right+5,y(level)+4);
   }
   for(let i=0;i<4;i++){
    const pos=left+(right-left)*i/4;
    line(pos,top,pos,height-27,'#303035');
    text(date(timeAt(pos),step>=DAY&&to-from>120*DAY),pos,height-9);
   }
   context.save();context.beginPath();context.rect(left,0,right-left,height-23);context.clip();
   if(projected){
    const boundary=x(outlook.last[0]+3600);
    context.fillStyle='#92929b14';context.fillRect(boundary,top,right-boundary,height-44);
    if(boundary>=left&&boundary<right){line(boundary,top,boundary,height-28,gray,[4,4]);text('7D SENTIMENT MODEL',boundary+5,13,gray)}
    if(band.length){
     context.beginPath();
     band.forEach(([t,lo,hi],i)=>i?context.lineTo(x(t),y(hi)):context.moveTo(x(t),y(hi)));
     [...band].reverse().forEach(([t,lo])=>context.lineTo(x(t),y(lo)));
     context.closePath();context.fillStyle='#96969e21';context.fill();
    }
   }
   const maxVolume=Math.max(1,...visible.map(b=>b[5]));
   function candle(b,isFuture,step){
    const [t,o,h,l,c,v]=b, at=x(t),ink=isFuture?'#a0a0a9':c>=o?green:red;
    const barWidth=clamp(Math.abs(x(t+step)-at)*.67,1,isFuture?14:13);
    line(at,y(h),at,y(l),ink);
    context.fillStyle=ink;
    const hBody=Math.max(1,Math.abs(y(o)-y(c)));
    if(isFuture&&c<o){context.strokeStyle=ink;context.strokeRect(at-barWidth/2,Math.min(y(o),y(c)),barWidth,hBody)}
    else context.fillRect(at-barWidth/2,Math.min(y(o),y(c)),barWidth,hBody);
    if(state.volume&&!isFuture){context.globalAlpha=.40;const bar=v/maxVolume*31;context.fillRect(at-barWidth/2,height-30-bar,barWidth,bar);context.globalAlpha=1}
   }
   visible.forEach(b=>candle(b,false,step===DAY&&model.step===3600&&b[0]>=model.hourly[0][0]?3600:step));
   predicted.forEach(b=>candle(b,true,DAY));
   if(state.ema){
    for(const [period,ink] of [[20,'#78aaff'],[50,'#df9e5e']]){
     let avg=historical[0][4];
     context.beginPath();context.strokeStyle=ink;
     historical.forEach((b,i)=>{avg+=(b[4]-avg)*2/(period+1);if(i===0)context.moveTo(x(b[0]),y(avg));else context.lineTo(x(b[0]),y(avg))});
     context.stroke();
    }
   }
   if(Number.isFinite(model.event)){const at=x(model.event);line(at,top,at,height-27,'#d9ae55',[4,3]);text('POST',at+4,29,'#d9ae55')}
   if(!state.hide)drawings.forEach((d,i)=>drawObject(d,i===state.selected));
   if(state.pending.length&&point)drawObject({tool:state.tool,points:[...state.pending,point]},true);
   if(point&&state.tool!=='Pointer'&&state.tool!=='Pan'){
    line(x(point.t),top,x(point.t),height-26,'#70707b',[3,4]);line(left,y(point.p),right,y(point.p),'#70707b',[3,4]);
   }
   context.restore();
   const latest=all.at(-1);
   if(!point&&latest)readout.textContent='Historical candles · '+date(end,false)+'  |  Right-drag to pan · drag axes to scale · Fit resets';
   legend.textContent= projected?(outlook.count?'Gray 7-day model · '+outlook.count+' recent directional accounts · sentiment '+(outlook.sentiment*100).toFixed(0)+'/100 · modeled day-7 '+change(outlook.last[4],outlook.rows.at(-1)[4]):'Gray 7-day model · neutral drift, no recent directional reports')+' · shaded volatility range, uncalibrated':
    'Projection off'+(state.ema?' · EMA 20 blue / EMA 50 orange':'');
   if(model.note)legend.textContent+='  |  '+model.note;
   if(historical!==history)legend.textContent+=' · Daily history with recent hourly candles';
   if(from<historical[0][0]-step)legend.textContent+=model.loadingHistory?' · Loading older candles…':' · Earliest '+date(historical[0][0],true);
   if(!['Crosshair','Pointer','Pan'].includes(state.tool)){
    const remaining=(pointCount[state.tool]||2)-state.pending.length;
    legend.textContent+='  |  '+state.tool+' · '+remaining+' point'+(remaining===1?'':'s')+' left'+(['Long position','Short position'].includes(state.tool)?' · entry, target, stop':'');
   }
  }
  function drawObject(d,selected){
   const p=d.points, {x,y,right}=axes, a=p[0], b=p[1], c=p[2], ink=selected?'#f3cc76':'#73a6ff';
   const xy=q=>[x(q.t),y(q.p)];
   const segment=(u,v,col=ink,dashes=[])=>line(...xy(u),...xy(v),col,dashes);
   if(!a)return;
   const [ax,ay]=xy(a);
   if(d.tool==='Horizontal'||d.tool==='Price label'){
    line(axes.left,ay,right,ay,ink,[4,3]);text(fmt(a.p),Math.min(ax,right-55),ay-4,ink);return;
   }
   if(d.tool==='Vertical'){line(ax,axes.top,ax,axes.bottom,ink,[4,3]);return}
   if(d.tool==='Text note'||['★','⚑','▲','▼'].includes(d.tool)){text(d.note||d.tool,ax,ay,ink);return}
   if(!b)return;
   const [bx,by]=xy(b);
   if(d.tool==='Ray'){line(ax,ay,right,by+(right-bx)*(by-ay)/(bx-ax||1),ink);return}
   if(d.tool==='Rectangle'||d.tool==='Ellipse'){
    context.beginPath();context.strokeStyle=ink;context.fillStyle='#73a6ff20';
    if(d.tool==='Ellipse')context.ellipse((ax+bx)/2,(ay+by)/2,Math.abs(bx-ax)/2,Math.abs(by-ay)/2,0,0,2*Math.PI);
    else context.rect(ax,ay,bx-ax,by-ay);
    context.fill();context.stroke();return;
   }
   if(d.tool==='Fib retracement'||d.tool==='Fib extension'){
    const origin=c?.p??b.p;
    for(const ratio of d.tool==='Fib extension'?[0,.618,1,1.618,2.618]:[0,.236,.382,.5,.618,.786,1]){
     const level=d.tool==='Fib extension'?origin+(b.p-a.p)*ratio:origin+(a.p-b.p)*ratio;
     if(level<=0)continue;
     const py=y(level);line(Math.min(ax,bx),py,right,py,ink,[3,3]);text(ratio+' '+fmt(level),Math.min(ax,bx)+4,py-3,ink);
    }
    return;
   }
   if(d.tool==='Gann fan'){
    for(const factor of [.25,.5,1,2,4])line(ax,ay,right,ay+(right-ax)*(by-ay)*factor/(bx-ax||1),ink);
    return;
   }
   if(d.tool==='Parallel channel'&&c){
    const [cx,cy]=xy(c),offset=cy-ay-(by-ay)*(cx-ax)/(bx-ax||1);
    line(ax,ay+offset,bx,by+offset,ink);segment(a,b);return;
   }
   if((d.tool==='Long position'||d.tool==='Short position')&&c){
    const direction=d.tool==='Long position'?1:-1;
    const gain=b,loss=c;
    const endX=Math.max(bx,x(c.t));const fill=(q,color)=>{context.fillStyle=color;context.fillRect(ax,ay,endX-ax,y(q.p)-ay)};
    fill(gain,'#3fbf7f38');fill(loss,'#ef676b38');line(ax,ay,endX,ay,ink);
    const risk=(a.p-loss.p)*direction,reward=(gain.p-a.p)*direction;
    text(risk>0&&reward>0?'R:R '+(reward/risk).toFixed(2):'Target and stop must straddle entry',ax+5,ay-4,ink);return;
   }
   for(let i=1;i<p.length;i++)segment(p[i-1],p[i],ink,d.tool==='Price projection'?[5,3]:[]);
   if(d.tool==='Triangle'&&p.length===3)segment(p[2],a);
   if(['ABCD','Head and shoulders'].includes(d.tool))p.forEach((q,i)=>text((d.tool==='ABCD'?'ABCD'[i]:['','LS','H','RS',''][i])||'',x(q.t)+3,y(q.p)-5,ink));
   if(d.tool==='Arrow'){
    const angle=Math.atan2(by-ay,bx-ax);
    for(const d of [-.5,.5])line(bx,by,bx-12*Math.cos(angle+d),by-12*Math.sin(angle+d),ink);
   }
   if(['Measure','Price projection'].includes(d.tool))text(change(a.p,b.p)+' · '+(Math.abs(b.t-a.t)/3600).toFixed(1)+'h',bx+4,by-6,ink);
  }
  function snap(e){
   if(!axes)return;
   const rect=canvas.getBoundingClientRect(), cx=e.clientX-rect.left,cy=e.clientY-rect.top;
   const t=axes.timeAt(clamp(cx,axes.left,axes.right)), price=axes.priceAt(clamp(cy,axes.top,axes.bottom));
   const chartRows=state.projection&&outlook?[...historical,...outlook.rows]:historical;
   const near=chartRows.reduce((best,b)=>Math.abs(b[0]-t)<Math.abs(best[0]-t)?b:best,chartRows[0]);
   const nearestPrice=near.slice(1,5).reduce((best,p)=>Math.abs(axes.y(p)-cy)<Math.abs(axes.y(best)-cy)?p:best,near[4]);
   readout.textContent=(near[0]>end?'MODEL · ':'')+date(near[0],false)+'  O '+fmt(near[1])+'  H '+fmt(near[2])+'  L '+fmt(near[3])+'  C '+fmt(near[4]);
   return {t:state.magnet?near[0]:t,p:state.magnet?nearestPrice:price};
  }
  function region(e){
   const rect=canvas.getBoundingClientRect();
   const x=e.clientX-rect.left,y=e.clientY-rect.top;
   return y>=axes.height-26?'time':x>=axes.right?'price':'plot';
  }
  canvas.oncontextmenu=e=>e.preventDefault();
  canvas.onpointerdown=e=>{
   if(!axes)return;
   dragged=false;
   const area=region(e);
   const mode=e.button===2||(e.button===0&&e.ctrlKey)?'both':e.button===0?(area!=='plot'?area:state.tool==='Pan'?'both':null):null;
   if(!mode)return;
   e.preventDefault();
   drag={mode,x:e.clientX,y:e.clientY,axes};
   canvas.setPointerCapture(e.pointerId);
   canvas.style.cursor='grabbing';
  };
  canvas.onpointerup=canvas.onpointercancel=()=>{drag=null;settings()};
  canvas.ondblclick=e=>{
   if(!axes)return;
   const area=region(e);
   if(area==='price')vertical=null;
   else if(area==='time')viewport=null;
   else return;
   paint();
  };
  canvas.onpointermove=e=>{
   if(!axes)return;
   if(drag){
    const x=e.clientX-drag.x,y=e.clientY-drag.y;
    const start=drag.axes, w=start.right-start.left,h=start.bottom-start.top;
    const priceSpan=start.hi-start.lo,timeSpan=start.to-start.from;
    if(Math.abs(x)+Math.abs(y)>2)dragged=true;
    if(drag.mode==='both'){
     const timeOffset=x*timeSpan/w;
     viewport=[start.from-timeOffset,start.to-timeOffset];
     const offset=y*priceSpan/h;
     vertical=[start.lo+offset,start.hi+offset];
    }else if(drag.mode==='time'){
     const span=clamp(timeSpan*Math.exp(-x/w*2),model.step*4,1830*DAY);
     viewport=[start.to-span,start.to];
    }else{
     const center=(start.lo+start.hi)/2;
     const half=priceSpan*Math.exp(clamp(y/h*2,-4,4))/2;
     vertical=[center-half,center+half];
    }
   }else{
    const area=region(e);
    canvas.style.cursor=area==='price'?'ns-resize':area==='time'?'ew-resize':
     state.tool==='Pan'?'grab':state.tool==='Pointer'?'default':'crosshair';
   }
   point=region(e)==='plot'?snap(e):null;
   paint();
  };
  canvas.onpointerleave=()=>{point=null;paint()};
  canvas.onclick=e=>{
   canvas.focus({preventScroll:true});
   if(!axes||dragged||region(e)!=='plot')return;
   const anchor=snap(e);
   if(!anchor)return;
   if(state.tool==='Pointer'){
    const pos=e.clientX-canvas.getBoundingClientRect().left;
    const py=e.clientY-canvas.getBoundingClientRect().top;
    let closest=22;state.selected=null;
    if(!state.hide)drawings.forEach((d,i)=>d.points.forEach(q=>{
     const distance=Math.hypot(axes.x(q.t)-pos,axes.y(q.p)-py);
     if(distance<closest){closest=distance;state.selected=i}
    }));
   }else if(!['Crosshair','Pan'].includes(state.tool)&&(!state.lock||['Measure','Zoom'].includes(state.tool))){
    state.pending.push(anchor);
    if(state.pending.length===(pointCount[state.tool]||2)){
     if(state.tool==='Zoom'){
      const [a,b]=state.pending;if(Math.abs(a.t-b.t)>model.step)viewport=[Math.min(a.t,b.t),Math.max(a.t,b.t)];
     }else{
      const note=state.tool==='Text note'?window.prompt('Chart note'):'';
      if(note!==null){drawings.push({tool:state.tool,points:state.pending,note:note.slice(0,120)});persist()}
     }
     state.pending=[];if(!state.stay)state.tool='Crosshair';settings();
    }
   }
   paint();
  };
  canvas.addEventListener('wheel',e=>{e.preventDefault();const pos=snap(e);zoom(e.deltaY>0?1.18:.85,pos?.t);paint()},{passive:false});
  canvas.onkeydown=e=>{
   if(e.key==='Escape'){state.pending=[];state.tool='Crosshair';settings();paint()}
   if((e.key==='Backspace'||e.key==='Delete')&&state.selected!==null&&!state.lock){
    e.preventDefault();drawings.splice(state.selected,1);state.selected=null;persist();paint();
   }
  };
  function storage(e){if(e.key===storeKey()){drawings=getStore(storeKey());paint()}}
  window.addEventListener('storage',storage);
  const observer=new ResizeObserver(()=>paint());observer.observe(canvas);
  mounted={identity,range:model.range,get viewport(){return viewport},get vertical(){return vertical},dispose(){observer.disconnect();window.removeEventListener('storage',storage)}};
  settings();paint();
 }
 return {attach,forecast};
})();
