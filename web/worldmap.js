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
