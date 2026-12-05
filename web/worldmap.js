// Карта мира: фигурка отряда переезжает анимацией, след дорисовывается; всплывашка «Отряд в пути».
// Карта — HTML мастера во вкладке (iframe #view), слушает сообщение 'dnd-party' (меняет D.party и перерисовывает).
// Подменяет mapPush из index.html: вместо прыжка шлём промежуточные точки.
(function(){
'use strict';
let shown=null,animT=0;
const send=m=>{const v=document.getElementById('view');try{v&&v.contentWindow&&v.contentWindow.postMessage({type:'dnd-party',map:m},'*')}catch(e){}};
const same=(a,b)=>a&&b&&a.x===b.x&&a.y===b.y&&(a.trail||[]).length===(b.trail||[]).length;
function mapTab(){return [...document.querySelectorAll('#tabs button')].find(b=>/карт/i.test(b.title||b.textContent||'')||b.textContent.includes('🗺'))}
function mapOpen(){const v=document.getElementById('view');const t=mapTab();return v&&v.style.display==='block'&&t&&t.classList.contains('act')}

function animate(from,to){
  cancelAnimationFrame(animT);
  const base=(from.trail||[]).slice(),add=(to.trail||[]).slice(base.length);
  const pts=[[from.x,from.y],...add];
  const last=pts[pts.length-1];if(!last||last[0]!==to.x||last[1]!==to.y)pts.push([to.x,to.y]);
  const seg=[];let L=0;for(let i=1;i<pts.length;i++){const d=Math.hypot(pts[i][0]-pts[i-1][0],pts[i][1]-pts[i-1][1]);seg.push(d);L+=d}
  if(!L){send(to);return}
  const dur=Math.min(4500,1200+L*6),t0=performance.now();
  (function step(tn){const k=Math.min(1,(tn-t0)/dur),q=k<.5?2*k*k:1-Math.pow(-2*k+2,2)/2;let need=q*L,i=0;
    while(i<seg.length-1&&need>seg[i]){need-=seg[i];i++}
    const f=seg[i]?Math.min(1,need/seg[i]):1,a=pts[i],b=pts[i+1],x=a[0]+(b[0]-a[0])*f,y=a[1]+(b[1]-a[1])*f;
    send(k<1?{...to,x,y,trail:[...base,...pts.slice(1,i+1),[x,y]]}:to);
    if(k<1)animT=requestAnimationFrame(step)})(t0)}

window.mapPush=function(p){p=p||(typeof lastParty!=='undefined'?lastParty:null);if(!p||!p.map)return;const m=p.map;
  if(shown&&!same(shown,m)&&mapOpen())animate(shown,m);else send(m);
  if(shown&&!same(shown,m)&&m.place&&shown.place!==m.place&&!mapOpen())notify(m);
  shown=JSON.parse(JSON.stringify(m))};

function notify(m){
  if(new URLSearchParams(location.search).get('board')==='1')return;
  const d=document.createElement('div');d.className='wmtoast';d.innerHTML='<b>🗺 Отряд в пути</b><span></span><i>открыть карту</i>';
  d.querySelector('span').textContent='→ '+m.place+(m.when?' · '+m.when:'');
  d.onclick=()=>{const t=mapTab();if(t){t.click();setTimeout(()=>{if(prev)animate(prev,m)},450)}d.remove()};
  const prev=shown?JSON.parse(JSON.stringify(shown)):null;
  document.body.appendChild(d);setTimeout(()=>d.classList.add('out'),7000);setTimeout(()=>d.remove(),7600)}

const st=document.createElement('style');st.textContent=`
.wmtoast{position:fixed;left:18px;bottom:90px;z-index:70;background:rgba(20,15,30,.96);border:1px solid rgba(217,166,50,.55);border-radius:12px;padding:10px 14px;display:flex;flex-direction:column;gap:2px;cursor:pointer;box-shadow:0 10px 30px rgba(0,0,0,.6);animation:wmin .4s ease-out;max-width:320px}
.wmtoast b{color:#f1e0b0;font-family:Georgia,serif}.wmtoast span{color:#e9e4f0}.wmtoast i{color:#d9a632;font-size:12px}
.wmtoast.out{transition:opacity .5s,transform .5s;opacity:0;transform:translateY(10px)}
@keyframes wmin{from{opacity:0;transform:translateY(14px)}}`;document.head.appendChild(st);
})();

// Shared canvas viewer for procedural maps, served as a same-origin iframe.
(function(){
'use strict';
const canvas=document.getElementById('world');
if(!canvas){
  const legacy=window.mapPush;
  window.mapPush=function(p){
    if(typeof tab!=='undefined'&&tab==='#worldmap'){
      document.getElementById('view')?.contentWindow?.postMessage({type:'dnd-world-update'},location.origin);
      return;
    }
    if(legacy)legacy(p);
  };
  return;
}
const ctx=canvas.getContext('2d'),detail=document.getElementById('detail');
let showingHint=true;
function dismissHint(){
  if(!showingHint)return;
  showingHint=false;detail.hidden=true;
  try{localStorage.setItem('dnd_world_hint_seen','1')}catch{}
}
try{if(localStorage.getItem('dnd_world_hint_seen')==='1'){showingHint=false;detail.hidden=true}}catch{}
if(showingHint){
  const close=document.createElement('button');
  close.type='button';close.textContent='×';close.setAttribute('aria-label','Закрыть подсказку');
  close.style.cssText='float:right;padding:0 5px';
  close.onclick=dismissHint;detail.prepend(close);
}
const terrain={
  sea:{name:'Море',color:'#3c7081'},lake:{name:'Озеро',color:'#538c99'},
  forest:{name:'Лес',color:'#487648'},steppe:{name:'Степь',color:'#b6ad74'},
  desert:{name:'Пустыня',color:'#d6ad72'},tundra:{name:'Тундра',color:'#91a6aa'},
  swamp:{name:'Болото',color:'#59664a'},jungle:{name:'Джунгли',color:'#215746'},
  snow:{name:'Снег',color:'#e9e9dd'},plains:{name:'Равнина',color:'#a4ad7b'},
};
const icons={
  capital:['Столица','M0 -6 1.8 -2 6 -1.8 2.9 1.2 3.8 5.6 0 3.3 -3.8 5.6 -2.9 1.2 -6 -1.8 -1.8 -2Z'],
  city:['Город','M-5 -1 0 -5 5 -1 4 -1 4 4 -4 4 -4 -1Z'],
  'деревня':['Деревня','M-1.7 0a1.7 1.7 0 1 0 3.4 0a1.7 1.7 0 1 0-3.4 0'],
  'руины':['Руины','M-4 4v-7h2v3h2v-5h3v9Z'],
  'подземелье':['Подземелье','M-4 4v-3a4 4 0 0 1 8 0v3Z M0-1v5'],
  'башня':['Башня','M-2 4v-5l-2-1v-3h2l2 2 2-2h2v3l-2 1v5Z'],
  'святилище':['Святилище','M0-5 4 0 0 5-4 0Z M0-2v4M-2 0h4'],
  'логово':['Логово','M-5 4 -3-1 0-4 3-1 5 4Z M-1.5 4v-2L0 0l1.5 2v2'],
};
for(const [kind,[name,shape]] of Object.entries(icons))icons[kind]={name,path:new Path2D(shape)};
const risk=['','#e0d5a9','#ccba7c','#d4a45e','#cb7758','#c85e55'];
let world=null,countries=new Map(),places=[],scale=1,x0=0,y0=0,width=0,height=0,dpr=1,serial=0,cardId=null;
let drag=null,measure=false,ends=[],art=null,artKey='',revision=0,frame=0;
const lerp=(a,b,t)=>a+(b-a)*t;

function fit(){
  if(!world)return;
  scale=Math.max(1,Math.min((width-24)/world.width,(height-24)/world.height));
  x0=(width-world.width*scale)/2;y0=(height-world.height*scale)/2;
  draw();
}
function resize(){
  width=canvas.clientWidth;height=canvas.clientHeight;dpr=devicePixelRatio||1;
  canvas.width=Math.round(width*dpr);canvas.height=Math.round(height*dpr);
  if(world)fit();
}
function requestDraw(){
  if(frame)return;
  frame=requestAnimationFrame(()=>{frame=0;draw()});
}

// Follow oriented exposed edges. A right turn keeps diagonally touching islands separate.
function contour(w,h,inside){
  const edges=new Map(),stride=w+1;
  function add(x,y,dir){
    const v=y*stride+x;
    if(!edges.has(v))edges.set(v,new Set());
    edges.get(v).add(dir);
  }
  for(let y=0;y<h;y++)for(let x=0;x<w;x++){
    if(!inside(x,y))continue;
    if(!inside(x,y-1))add(x,y,0);
    if(!inside(x+1,y))add(x+1,y,1);
    if(!inside(x,y+1))add(x+1,y+1,2);
    if(!inside(x-1,y))add(x,y+1,3);
  }
  const path=new Path2D(),offset=[1,stride,-1,-stride];
  const point=i=>[i%stride,Math.floor(i/stride)];
  while(edges.size){
    const start=edges.keys().next().value;
    let at=start,dir=edges.get(at).values().next().value;
    let loop=[];
    do{
      loop.push(point(at));
      const from=edges.get(at);from.delete(dir);
      if(!from.size)edges.delete(at);
      at+=offset[dir];
      const to=edges.get(at);
      if(at===start)break;
      dir=[1,0,3,2].map(d=>(dir+d)%4).find(d=>to?.has(d));
    }while(dir!==undefined);
    if(loop.length<3||at!==start)continue;
    // Average along the shoreline before rounding each corner. Tiny islands keep their area.
    if(loop.length>=8){
      for(let pass=0;pass<2;pass++)loop=loop.map(([x,y],i)=>{
        const a=loop[(i+loop.length-1)%loop.length],b=loop[(i+1)%loop.length];
        return [x*.54+(a[0]+b[0])*.23,y*.54+(a[1]+b[1])*.23];
      });
    }
    function toward(a,b){return [lerp(a[0],b[0],.42),lerp(a[1],b[1],.42)]}
    for(let i=0;i<loop.length;i++){
      const here=loop[i],previous=loop[(i+loop.length-1)%loop.length],next=loop[(i+1)%loop.length];
      const entry=toward(here,previous),exit=toward(here,next);
      if(i===0)path.moveTo(...entry);else path.lineTo(...entry);
      path.quadraticCurveTo(...here,...exit);
    }
    path.closePath();
  }
  return path;
}
function strokeRoute(g,points,color,weight,dash=[]){
  if(points.length<2)return;
  g.beginPath();g.moveTo(points[0][0]+.5,points[0][1]+.5);
  for(let i=1;i<points.length-1;i++){
    const a=points[i],b=points[i+1];
    g.quadraticCurveTo(a[0]+.5,a[1]+.5,(a[0]+b[0])/2+.5,(a[1]+b[1])/2+.5);
  }
  const last=points[points.length-1];g.lineTo(last[0]+.5,last[1]+.5);
  g.strokeStyle=color;g.lineWidth=weight;g.setLineDash(dash);g.stroke();g.setLineDash([]);
}
function bake(data){
  const w=data.width,h=data.height,ppc=22;
  const layer=typeof OffscreenCanvas==='function'?new OffscreenCanvas(w*ppc,h*ppc):document.createElement('canvas');
  layer.width=w*ppc;layer.height=h*ppc;
  const g=layer.getContext('2d',{alpha:false});
  g.scale(ppc,ppc);g.lineJoin='round';g.lineCap='round';
  const cell=(x,y)=>x<0||y<0||x>=w||y>=h?null:data.cells[y*w+x];
  const mask=predicate=>contour(w,h,(x,y)=>{
    const c=cell(x,y);return !!c&&predicate(c);
  });
  const known=mask(()=>true),land=mask(c=>c[1]!=='sea');
  const fog=g.createLinearGradient(0,0,w,h);
  fog.addColorStop(0,'#504b44');fog.addColorStop(.5,'#6f6352');fog.addColorStop(1,'#4c4841');
  g.fillStyle=fog;g.fillRect(0,0,w,h);
  // Fixed grain in map coordinates, also under the fog edge.
  g.fillStyle='#f7d99f13';
  for(let i=0;i<w*h*3;i++){
    const n=Math.imul(i+1,1664525)>>>0;
    g.fillRect((n%4093)/4093*w,((n>>>12)%4091)/4091*h,.13,.035);
  }
  g.save();g.clip(known,'evenodd');
  const water=g.createLinearGradient(0,0,0,h);
  water.addColorStop(0,'#416f7c');water.addColorStop(.65,'#2e5869');water.addColorStop(1,'#254657');
  g.fillStyle=water;g.fillRect(0,0,w,h);
  g.strokeStyle='#78adac50';g.lineWidth=1.5;g.stroke(land);
  g.strokeStyle='#9bc7bc59';g.lineWidth=.65;g.stroke(land);
  g.fillStyle=terrain.plains.color;g.fill(land,'evenodd');
  g.save();g.clip(land,'evenodd');
  for(const [key,{color}] of Object.entries(terrain)){
    if(key==='sea')continue;
    const region=mask(c=>c[1]===key);
    g.fillStyle=color;g.fill(region,'evenodd');
  }
  g.restore();
  g.strokeStyle='#373b32a0';g.lineWidth=.12;g.stroke(land);

  for(const country of data.countries){
    const region=mask(c=>c[3]===country.id);
    g.save();g.clip(region,'evenodd');
    g.strokeStyle='#302a2149';g.lineWidth=.42;g.stroke(region);
    g.globalAlpha=.8;g.strokeStyle=country.color;g.lineWidth=.21;g.stroke(region);
    g.restore();
  }
  data.roads.forEach(path=>strokeRoute(g,path,'#634a35b8',.12,[.29,.18]));
  data.rivers.forEach(({path})=>{
    for(let i=1;i<path.length;i++){
      strokeRoute(g,[path[i-1],path[i]],'#387d9c',lerp(.065,.23,i/(path.length-1)));
    }
  });
  data.cells.forEach((c,i)=>{
    if(!c)return;
    const grain=Math.imul(i+1,2654435761)>>>0;
    const x=i%w+.5+((grain&255)/255-.5)*.23;
    const y=Math.floor(i/w)+.52+(((grain>>>8)&255)/255-.5)*.28;
    if(c[2]==='mountain'){
      const peak=(c[0]>115?.47:.33)+((grain>>>16)&127)/1600;
      g.beginPath();g.moveTo(x-.38,y+.26);g.lineTo(x+.04,y-peak);g.lineTo(x+.39,y+.26);g.closePath();
      g.fillStyle='#66625a';g.fill();g.strokeStyle='#343d37a5';g.lineWidth=.055;g.stroke();
      g.beginPath();g.moveTo(x-.08,y-peak+.18);g.lineTo(x+.04,y-peak);g.lineTo(x+.16,y-peak+.18);
      g.lineTo(x+.06,y-peak+.13);g.closePath();g.fillStyle='#e2ded0';g.fill();
    }else if(c[2]==='hill'){
      g.beginPath();g.moveTo(x-.30,y+.16);g.quadraticCurveTo(x,y-.28,x+.30,y+.16);
      g.strokeStyle='#514e3b8a';g.lineWidth=.07;g.stroke();
    }
  });
  if(data.cells.includes(null)){
    for(const [line,opacity] of [[1.25,0.055],[.88,.09],[.5,.14],[.23,.18]]){
      g.strokeStyle='rgba(79,68,54,'+opacity+')';g.lineWidth=line;g.stroke(known);
    }
  }
  g.restore();
  return layer;
}

const screen=(x,y)=>[x0+(x+.5)*scale,y0+(y+.5)*scale];
const inView=(x,y,padding=20)=>x>-padding&&x<width+padding&&y>-padding&&y<height+padding;
function symbol(item,x,y){
  const icon=icons[item.kind];
  if(!icon)return;
  ctx.save();ctx.translate(x,y);ctx.scale(item.kind==='capital'?1.15:item.kind==='city'?1:.75,item.kind==='capital'?1.15:item.kind==='city'?1:.75);
  ctx.fillStyle=item.kind==='capital'?'#ffdc82':item.kind==='city'?'#f2dbad':'#343b35';
  ctx.strokeStyle=item.danger?risk[item.danger]:'#253631';ctx.lineWidth=1.45;
  ctx.fill(icon.path);ctx.stroke(icon.path);ctx.restore();
}
function labels(occupied){
  function label(text,x,y,font,color,align='left',spacing='0px'){
    if(!text||!inView(x,y,0))return false;
    ctx.font=font;ctx.letterSpacing=spacing;
    const m=ctx.measureText(text),h=(m.actualBoundingBoxAscent+m.actualBoundingBoxDescent)||14;
    const left=align==='center'?x-m.width/2:x;
    const box=[left-4,y-h/2-4,left+m.width+4,y+h/2+4];
    if(box[0]<0||box[2]>width||box[1]<0||box[3]>height||occupied.some(b=>
      box[0]<b[2]&&box[2]>b[0]&&box[1]<b[3]&&box[3]>b[1]))return false;
    occupied.push(box);
    ctx.textAlign=align;ctx.textBaseline='middle';ctx.lineWidth=3;ctx.lineJoin='round';
    ctx.strokeStyle='#263a36d9';ctx.strokeText(text,x,y);
    ctx.fillStyle=color;ctx.fillText(text,x,y);
    return true;
  }
  for(const c of world.countries){
    const center=c.labelCenter||[c.capital.x,c.capital.y];
    const [x,y]=screen(...center);
    for(const offset of [0,-17,17,-29,29])
      if(label(c.name.toUpperCase(),x,y+offset,'600 15px Georgia','#fff2c9','center','1.6px'))break;
  }
  const focus=places.filter(p=>p.kind==='capital'||(scale>=13&&p.kind==='city')||(scale>=25&&p.danger));
  for(const p of focus){
    const [x,y]=screen(p.x,p.y);
    for(const [dx,dy] of [[13,1],[13,-15],[13,17]])
      if(label(p.name,x+dx,y+dy,p.kind==='capital'?'bold 13px Georgia':'12px Georgia','#fff0cc'))break;
  }
  for(const sea of world.seas){
    const [x,y]=screen(sea.x,sea.y);
    label(sea.name,x,y,'italic 14px Georgia','#a9d2d2','center','1px');
  }
  ctx.letterSpacing='0px';
}
function draw(){
  ctx.setTransform(dpr,0,0,dpr,0,0);
  ctx.fillStyle='#20292d';ctx.fillRect(0,0,width,height);
  if(!world||!art)return;
  ctx.imageSmoothingEnabled=true;
  ctx.drawImage(art,x0,y0,world.width*scale,world.height*scale);
  const small=scale<13;
  const occupied=[];
  const reserve=(x,y,r)=>occupied.push([x-r,y-r,x+r,y+r]);
  for(const p of places){
    if(small&&p.kind!=='capital')continue;
    const [x,y]=screen(p.x,p.y);
    if(inView(x,y)&&icons[p.kind]){
      symbol(p,x,y);
      reserve(x,y,p.kind==='capital'?8:p.kind==='city'?6:5);
    }
  }
  const party=world.party;
  if(party)reserve(...screen(party.x,party.y),12);
  for(const point of ends)reserve(...screen(...point),5);
  labels(occupied);
  if(party){
    strokeRoute(ctx,(party.trail||[]).map(([x,y])=>{const [sx,sy]=screen(x,y);return [sx-.5,sy-.5]}),'#ffe699',2.5,[5,3]);
    const [x,y]=screen(party.x,party.y);
    ctx.beginPath();ctx.arc(x,y,9,0,Math.PI*2);ctx.strokeStyle='#233734';ctx.lineWidth=4;ctx.stroke();
    ctx.strokeStyle='#fff2a1';ctx.lineWidth=2;ctx.stroke();
  }
  if(ends.length){
    const line=ends.map(([x,y])=>{const [sx,sy]=screen(x,y);return [sx-.5,sy-.5]});
    strokeRoute(ctx,line,'#fff1cb',2);
    for(const [x,y] of line){ctx.beginPath();ctx.arc(x+.5,y+.5,3,0,Math.PI*2);ctx.fillStyle='#fff1cb';ctx.fill()}
  }
  document.getElementById('scale').textContent=ends.length===2
    ?'≈ '+Math.round(Math.hypot(ends[1][0]-ends[0][0],ends[1][1]-ends[0][1])*world.km)+' км'
    :world.km+' км / клетка';
}
function prepare(data){
  const key=JSON.stringify([data.width,data.height,data.cells,data.countries,data.roads,data.rivers,data.pois,data.seas]);
  if(key!==artKey){
    art=bake(data);artKey=key;
    const sums=new Map();
    data.cells.forEach((c,i)=>{
      if(c?.[3]==null)return;
      const sum=sums.get(c[3])||[0,0,0];
      sum[0]+=i%data.width;sum[1]+=Math.floor(i/data.width);sum[2]++;
      sums.set(c[3],sum);
    });
    for(const c of data.countries){
      const sum=sums.get(c.id);
      if(sum)c.labelCenter=[sum[0]/sum[2],sum[1]/sum[2]];
    }
    canvas.dataset.artRevision=String(++revision);
  }else{
    for(const c of data.countries)c.labelCenter=countries.get(c.id)?.labelCenter;
  }
}
function addLegend(){
  const details=document.createElement('details');
  details.className='map-legend';
  const title=document.createElement('summary');title.textContent='Легенда';details.append(title);
  const content=document.createElement('div');
  function item(name,color,path=null){
    const row=document.createElement('span'),mark=document.createElement('canvas');
    mark.width=18;mark.height=16;
    const g=mark.getContext('2d');
    if(path){g.translate(9,8);g.fillStyle=color;g.strokeStyle='#efd8a9';g.fill(path);g.stroke(path)}
    else{g.fillStyle=color;g.fillRect(3,3,12,10)}
    row.append(mark,name);content.append(row);
  }
  for(const {name,color} of Object.values(terrain))item(name,color);
  for(const {name,path} of Object.values(icons))item(name,'#4c584c',path);
  item('Река','#387d9c');item('Дорога','#ad8b65');item('Туман','#6f6352');
  details.append(content);
  const style=document.createElement('style');
  style.textContent='.map-legend{position:absolute;left:12px;bottom:12px;max-width:min(370px,90vw);max-height:50%;overflow:auto;padding:8px 12px;background:#20282af5;border:1px solid #73634d;box-shadow:0 3px 18px #0005}.map-legend summary{cursor:pointer;color:#efd7ac}.map-legend>div{display:grid;grid-template-columns:repeat(2,minmax(80px,1fr));gap:3px 12px;margin-top:7px}.map-legend span{display:flex;align-items:center;gap:5px;font-size:13px}.map-legend canvas{width:18px;height:16px;cursor:default;flex:none}';
  document.head.append(style);document.body.append(details);
}
function zoom(factor,x=width/2,y=height/2){
  dismissHint();
  const next=Math.max(1,Math.min(80,scale*factor)),k=next/scale;
  x0=x-(x-x0)*k;y0=y-(y-y0)*k;scale=next;draw();
}
function at(e){return [(e.offsetX-x0)/scale-.5,(e.offsetY-y0)/scale-.5]}
function card(p){
  cardId=p?.world_id||null;
  showingHint=false;detail.hidden=false;
  const title=document.createElement('h2'),meta=document.createElement('small'),body=document.createElement('p');
  title.textContent=p?.name||'Неизведанная земля';
  const country=countries.get(p?.country);
  const hasSecret=!!p?.world_id&&world?.secret_ids?.includes(p.world_id);
  meta.textContent=[country?.name,p?.government,p?.ruler,p?.danger?'Опасность '+p.danger+'/5':'',
    hasSecret?'есть тайна мастера':''].filter(Boolean).join(' · ');
  body.textContent=[p?.desc,p?.character,p?.resources?(Array.isArray(p.resources)?p.resources.join(', '):p.resources):'']
    .filter(Boolean).join('\n\n');
  detail.replaceChildren(title,meta,body);
  // У поселений и точек интереса есть план местности (генерируется по сиду мира).
  if(p?.world_id&&['capital','city','деревня','подземелье','руины','башня','святилище','логово'].includes(p.kind)){
    const plan=document.createElement('a');plan.href='/map/loc?id='+encodeURIComponent(p.world_id);
    plan.textContent='🏘 Открыть план';plan.style.cssText='display:inline-block;margin-top:6px;color:#f4d79d';
    detail.append(plan);
  }
}
canvas.addEventListener('wheel',e=>{e.preventDefault();zoom(Math.exp(-e.deltaY*.001),e.offsetX,e.offsetY)},{passive:false});
canvas.addEventListener('pointerdown',e=>{
  if(e.button!==0)return;
  drag={x:e.clientX,y:e.clientY,x0,y0,moved:false};canvas.setPointerCapture(e.pointerId);
});
canvas.addEventListener('pointermove',e=>{
  if(!drag)return;
  const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
  if(Math.hypot(dx,dy)>3)drag.moved=true;
  if(drag.moved){dismissHint();x0=drag.x0+dx;y0=drag.y0+dy;requestDraw()}
});
canvas.addEventListener('pointerup',e=>{
  const click=drag&&!drag.moved;drag=null;
  if(!click||!world)return;
  const [x,y]=at(e);
  if(measure){if(ends.length===2)ends=[];ends.push([x,y]);draw();return}
  const items=places.map(p=>[p,Math.hypot(p.x-x,p.y-y)]).sort((a,b)=>a[1]-b[1]);
  if(items[0]?.[1]<Math.max(.45,9/scale)){card(items[0][0]);return}
  const xx=Math.round(x),yy=Math.round(y);
  if(xx>=0&&xx<world.width&&yy>=0&&yy<world.height)card(countries.get(world.cells[yy*world.width+xx]?.[3]));
});
canvas.addEventListener('pointercancel',()=>drag=null);
document.getElementById('minus').onclick=()=>zoom(.8);
document.getElementById('plus').onclick=()=>zoom(1.25);
document.getElementById('fit').onclick=fit;
document.getElementById('ruler').onclick=e=>{
  measure=!measure;ends=[];e.currentTarget.setAttribute('aria-pressed',measure);draw();
};
async function load(){
  const request=++serial;
  try{
    const res=await fetch('/map/data',{headers:{'X-DnD-Token':localStorage.getItem('dnd_token')||''},cache:'no-store'});
    if(!res.ok)return;
    const next=await res.json();
    if(request!==serial)return;
    const refit=!world||world.width!==next.width||world.height!==next.height;
    prepare(next);
    world=next;countries=new Map(world.countries.map(c=>[c.id,c]));
    if(next.seed!=null){   // сид видит только хост (игрокам сервер его не отдаёт)
      let s=document.getElementById('seedv');
      if(!s){s=document.createElement('small');s.id='seedv';s.style.userSelect='all';document.querySelector('nav').append(s)}
      s.textContent='сид: '+next.seed;
    }
    places=[...world.countries.flatMap(c=>[c.capital,...c.cities]),...world.pois,...world.mountains,...world.lakes,...world.seas];
    canvas.dataset.discovered=String(world.discovered.length);
    canvas.dataset.party=world.party?[world.party.x,world.party.y].join(','):'';
    if(cardId){
      const selected=places.find(p=>p.world_id===cardId)||world.countries.find(c=>c.world_id===cardId);
      if(selected)card(selected);
      else{cardId=null;detail.hidden=true}
    }
    if(refit)fit();else draw();
  }catch(e){if(!world)detail.textContent='Карта пока недоступна.'}
}
addEventListener('message',e=>{
  if(e.origin===location.origin&&e.source===parent&&e.data?.type==='dnd-world-update')load();
});
addEventListener('resize',resize);
addLegend();resize();load();
})();
