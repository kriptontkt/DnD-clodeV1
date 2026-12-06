// Поле боя DnD Clode. Подключается к index.html: использует его api(), S, toast(), $().
// Сервер присылает событие board (вид для игроков). Клетка = 1,5 м.
(function(){
'use strict';
const CELL_M=1.5;
const TILE={g:['#4f7a3a','трава'],G:['#40692f','густая трава · труднопроходимо'],d:['#7a5c3a','земля'],m:['#5b4631','грязь · труднопроходимо'],
  s:['#6c6b72','камень'],S:['#7f7c80','щебень · труднопроходимо'],a:['#cdb37b','песок'],A:['#b99b5f','дюна · труднопроходимо'],
  n:['#dfe7ee','снег'],N:['#c6d3df','глубокий снег · труднопроходимо'],i:['#a8d3e6','лёд · труднопроходимо'],
  h:['#4a86a6','мелководье · труднопроходимо'],w:['#284f74','глубокая вода · не пройти'],f:['#8b6a43','доски'],r:['#8e7e67','дорога'],
  c:['#4b4140','мёртвая земля'],p:['#3d4a33','топь · труднопроходимо'],x:['#29272e','стена'],l:['#c2491d','лава'],k:['#3a332e','скала · не пройти']};
const PROP={tree:'дерево · ¾ укрытия, не пройти',pine:'ель · ¾ укрытия, не пройти',palm:'пальма · ½ укрытия',deadtree:'сухое дерево · ½ укрытия',
  bush:'кусты · ½ укрытия, труднопроходимо',reeds:'камыш · ½ укрытия, труднопроходимо',rock:'камень · ½ укрытия, труднопроходимо',
  boulder:'валун · ¾ укрытия, не пройти',cliff:'скала · полное укрытие',log:'бревно · ½ укрытия',stump:'пень · ½ укрытия',cactus:'кактус · ½ укрытия',
  crate:'ящик · ¾ укрытия',barrel:'бочка · ½ укрытия',pillar:'колонна · полное укрытие',statue:'статуя · ¾ укрытия',ruin:'руины · ¾ укрытия',
  grave:'надгробие · ½ укрытия',tent:'шатёр · полное укрытие',fire:'костёр · 1d10 огнём',well:'колодец · ¾ укрытия',table:'стол · ½ укрытия',
  mast:'мачта · ¾ укрытия',boat:'лодка · ½ укрытия',bones:'кости · труднопроходимо',icerock:'ледяная глыба · ¾ укрытия',
  stalag:'сталагмит · ¾ укрытия, не пройти',shroom:'светящиеся грибы · труднопроходимо',
  chest:'сундук · ½ укрытия',cabinet:'шкаф · ¾ укрытия',cart:'телега · ¾ укрытия, не пройти',sacks:'мешки · ½ укрытия, труднопроходимо',
  rack:'стойка с оружием · ½ укрытия',haybale:'стог сена · ¾ укрытия',signpost:'указатель',fence:'забор · ½ укрытия, труднопроходимо'};
const USE={chest:'lock',cabinet:'lock',cart:'search',sacks:'search',rack:'search',crate:'search'};
const LOCKN=['без замка','простой замок','хороший замок','мастерский замок'];
// во сколько клеток рисовать картинку (кадр рендера 1,3 м, модели разного размера)
const SPRITE_K={tree:2,pine:1.75,palm:1.9,deadtree:1.9,bush:1.9,boulder:1.7,icerock:1.7,tent:1.4,crate:1.55,barrel:1.75,pillar:1.55,statue:1.5,well:1.45,
  rock:1.6,stump:1.6,log:1.4,bones:1.5,reeds:1.4,grave:1.5,cliff:1.35,ruin:1.4,fire:1.5,table:1.45,mast:1.3,boat:1.5,cactus:1.6,stalag:1.6,shroom:1.5,
  chest:1.55,chest_open:1.55,cabinet:1.45,cabinet_open:1.45,cart:1.6,sacks:1.45,rack:1.4,haybale:1.45,signpost:1.4,fence:1.35};
const BLOCK=new Set(['tree','pine','palm','deadtree','boulder','cliff','cactus','crate','barrel','pillar','statue','tent','well','mast','icerock','stalag']);
const BIOMES=[['','по сцене'],['forest','лес'],['jungle','джунгли'],['plain','равнина'],['road','тракт (телеги)'],['mountains','горы'],['sea','море (палуба)'],['shore','берег'],
  ['desert','пустыня'],['frost','снега'],['cursed','проклятые земли'],['town','город'],['castle','замок'],['dungeon','подземелье'],
  ['cave','пещера'],['swamp','болото'],['crypt','склеп']];

let B=null, open=false, autoOpened=0, cv, cx, wrap, info, tip;
let view={s:40,ox:20,oy:20}, drag=null, hover=null, tool='move', markR=3, raf=0;
const sprites={}, spriteMiss=new Set();

function hash(x,y,k){let h=(x*374761393+y*668265263+(k||0)*1442695041)|0;h=(h^(h>>>13))*1274126177|0;return((h^(h>>>16))>>>0)/4294967296}
function shade(hex,f){const n=parseInt(hex.slice(1),16);let r=n>>16,g=(n>>8)&255,b=n&255;
  r=Math.max(0,Math.min(255,r*f|0));g=Math.max(0,Math.min(255,g*f|0));b=Math.max(0,Math.min(255,b*f|0));return`rgb(${r},${g},${b})`}
function colName(x){let s='';x++;while(x){const r=(x-1)%26;s=String.fromCharCode(65+r)+s;x=(x-1-r)/26}return s}
function cellName(x,y){return colName(x)+(y+1)}
function myKey(){if(!S||!B)return null;const me=(S.players||[]).find(p=>p.id===S.you);const c=((me&&me.char)||'').toLowerCase().trim();if(!c)return null;
  const h=B.ents.find(e=>e.hero&&(e.name.toLowerCase()===c||e.name.toLowerCase().startsWith(c)||c.startsWith(e.name.toLowerCase())||e.name.toLowerCase().split(' ')[0]===c.split(' ')[0]));return h?h.key:null}
function canMove(e){return !!(S&&(S.is_host||e.key===myKey()))}
function sprite(t){if(spriteMiss.has(t))return null;if(sprites[t])return sprites[t].complete&&sprites[t].naturalWidth?sprites[t]:null;
  const im=new Image();im.onload=()=>draw();im.onerror=()=>spriteMiss.add(t);im.src='/static/assets/props/'+t+'.png';sprites[t]=im;return null}

// ---------- разметка ----------
function build(){
  const css=document.createElement('style');css.textContent=`
#bboard{position:fixed;left:0;right:0;top:44px;bottom:0;z-index:40;background:#0e0c12;display:none;flex-direction:column}
#bboard.on{display:flex}
#bbar{display:flex;gap:8px;align-items:center;padding:6px 10px;background:#1c1924;border-bottom:1px solid var(--line);flex-wrap:wrap;font-size:13px}
#bbar .t{font:600 15px Georgia,serif;color:var(--gold);margin-right:6px}
#bbar button{padding:4px 10px;font-size:13px}#bbar button.act{background:var(--gold);color:#1b1608;border-color:var(--gold)}
#bbar select,#bbar input{width:auto;padding:3px 6px;font-size:13px}
#bbody{flex:1;display:flex;min-height:0}
#bwrap{flex:1;position:relative;overflow:hidden;cursor:grab}
#bwrap canvas{position:absolute;left:0;top:0}
#bside{width:250px;border-left:1px solid var(--line);background:#16131c;overflow-y:auto;padding:8px;display:flex;flex-direction:column;gap:6px;font-size:13px}
#bside .ent{display:flex;align-items:center;gap:7px;padding:5px 7px;border:1px solid var(--line);border-radius:8px;cursor:pointer;background:#1f1c27}
#bside .ent.now{border-color:var(--gold);box-shadow:0 0 0 1px var(--gold) inset}
#bside .ent.dead{opacity:.45;text-decoration:line-through}
#bside .ent .dot{width:12px;height:12px;border-radius:50%;flex:none}
#bside .ent .nm{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#bside .ent .st{color:var(--dim);font-size:12px;white-space:nowrap}
#bside h4{margin:6px 0 2px;font:600 12px sans-serif;color:var(--dim);text-transform:uppercase;letter-spacing:.06em}
#bhost{border-top:1px solid var(--line);padding-top:6px;display:flex;flex-direction:column;gap:5px}
#bhost .row{display:flex;gap:5px}#bhost input,#bhost select{padding:3px 6px;font-size:12px}
#btip{position:absolute;pointer-events:none;background:rgba(14,12,18,.92);border:1px solid var(--line);border-radius:7px;padding:5px 8px;font-size:12px;color:var(--text);display:none;max-width:260px;z-index:2;white-space:pre-line}
#bempty{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:var(--dim);text-align:center;padding:30px}
@media (max-width:700px){#bside{display:none}}
#boardbtn.has{background:#7a2b2b;border-color:#e07a7a}
body.boardon #hostp{position:fixed;top:44px;right:0;bottom:0;width:min(400px,100vw);max-width:none;z-index:46;box-shadow:-12px 0 40px #0009}
@media (max-width:879px){body.boardon main{z-index:auto}}
@media (max-width:1099px){body.boardon header{flex-wrap:nowrap}body.boardon #players{display:none}}
@media (min-width:1100px){body.boardon #bboard{right:400px;border-right:1px solid var(--line)}
 body.boardon main{position:fixed;top:44px;right:0;bottom:0;width:400px}
 body.boardon #party{display:none!important}
 body.boardon #col.side{display:flex!important;flex-direction:column}
 body.boardon #hostp{position:fixed;top:44px;right:0;bottom:0;width:400px;max-width:none;z-index:46;box-shadow:-12px 0 40px #0009}
 body.boardon #bside{width:210px}}
@media (min-width:880px) and (max-width:1099px){body.boardon #bboard{right:340px;border-right:1px solid var(--line)}
 body.boardon main{position:fixed;top:44px;right:0;bottom:0;width:340px}
 body.boardon #party{display:none!important}
 body.boardon #col.side{display:flex!important;flex-direction:column}
 body.boardon #bside{width:180px}
 body.boardon #hostp{width:340px}}`;
  document.head.appendChild(css);
  const el=document.createElement('div');el.id='bboard';el.innerHTML=`
<div id="bbar"><span class="t" id="btitle">Поле боя</span>
 <button data-tool="move" class="act" title="Двигать свою фишку">✋ Ход</button>
 <button data-tool="ruler" title="Измерить расстояние">📏 Линейка</button>
 <button data-tool="circle" title="Наметить площадь (видят все и мастер)">◎ Площадь</button>
 <span id="brw">радиус <input id="br" type="number" min="1" max="18" step="1.5" value="4.5" style="width:56px"> м</span>
 <button data-tool="point" title="Наметить цель">🎯 Цель</button>
 <button id="bclear" title="Убрать свою метку">✕ метка</button>
 <span style="flex:1"></span><span id="bround" style="color:var(--dim)"></span>
 <button id="bwin" title="Поле отдельным окном — например, на второй монитор">⧉ Окно</button>
 <button id="bfit" title="Вписать поле в окно">⤢</button><button id="bclose" title="Закрыть (поле останется)">Закрыть</button></div>
<div id="bbody"><div id="bwrap"><canvas id="bcv"></canvas><div id="btip"></div><div id="bempty"></div></div><div id="bside"></div></div>`;
  document.body.appendChild(el);
  wrap=$('bwrap');cv=$('bcv');cx=cv.getContext('2d');tip=$('btip');info=$('bside');
  el.querySelectorAll('[data-tool]').forEach(b=>b.onclick=()=>{tool=b.dataset.tool;el.querySelectorAll('[data-tool]').forEach(x=>x.classList.toggle('act',x===b));draw()});
  $('br').oninput=()=>{markR=Math.max(1,Math.round((+$('br').value||1.5)/CELL_M))};markR=3;
  $('bclear').onclick=()=>api('mark',{clear:true}).catch(()=>{});
  $('bclose').onclick=()=>toggle(false);$('bfit').onclick=()=>{fit();draw()};
  $('bwin').onclick=()=>{if(window.openBoardWindow)openBoardWindow()};
  if(new URLSearchParams(location.search).get('board')==='1')$('bwin').style.display='none';
  new ResizeObserver(()=>{resize();draw()}).observe(wrap);
  wrap.addEventListener('mousedown',down);window.addEventListener('mousemove',move);window.addEventListener('mouseup',up);
  wrap.addEventListener('wheel',e=>{e.preventDefault();const r=wrap.getBoundingClientRect(),mx=e.clientX-r.left,my=e.clientY-r.top;
    const k=e.deltaY<0?1.15:1/1.15,ns=Math.max(14,Math.min(110,view.s*k));view.ox=mx-(mx-view.ox)*ns/view.s;view.oy=my-(my-view.oy)*ns/view.s;view.s=ns;draw()},{passive:false});
  wrap.addEventListener('contextmenu',e=>e.preventDefault());
  wrap.addEventListener('mouseleave',()=>{hover=null;tip.style.display='none';draw()});
  // кнопка в шапке
  const hb=document.createElement('button');hb.id='boardbtn';hb.className='hb';hb.textContent='⚔';hb.title='Поле боя';hb.onclick=()=>toggle();
  const ht=$('hosttoggle');ht.parentNode.insertBefore(hb,ht);
}
window.boardToggle=v=>toggle(v);
function toggle(v){open=v===undefined?!open:v;$('bboard').classList.toggle('on',open);document.body.classList.toggle('boardon',open);if(open){resize();if(!view.fitted)fit();draw();side()}}
function resize(){const r=wrap.getBoundingClientRect(),d=window.devicePixelRatio||1;cv.width=r.width*d;cv.height=r.height*d;cv.style.width=r.width+'px';cv.style.height=r.height+'px';cx.setTransform(d,0,0,d,0,0)}
function fit(){if(!B||!B.w)return;const r=wrap.getBoundingClientRect();view.s=Math.max(14,Math.min(80,Math.min((r.width-50)/B.w,(r.height-50)/B.h)));
  view.ox=(r.width-B.w*view.s)/2;view.oy=(r.height-B.h*view.s)/2;view.fitted=true}

// ---------- отрисовка ----------
function draw(){if(!open||!cx)return;cancelAnimationFrame(raf);raf=requestAnimationFrame(paint)}
function paint(){
  const r=wrap.getBoundingClientRect();cx.clearRect(0,0,r.width,r.height);
  $('bempty').textContent=B&&B.on&&B.w?'':(S&&S.is_host?'Поля боя нет. Хост может создать его справа: местность и размер → «Создать поле». Мастер тоже может: board forest.':'Поля боя сейчас нет — мастер развернёт его, когда начнётся бой.');
  if(!B||!B.on||!B.w)return;
  const s=view.s,ox=view.ox,oy=view.oy,t=performance.now()/1000;let anim=false;
  for(let y=0;y<B.h;y++)for(let x=0;x<B.w;x++){const c=B.tiles[y*B.w+x];const px=ox+x*s,py=oy+y*s;if(px>r.width||py>r.height||px<-s||py<-s)continue;
    if(tileDraw(c,x,y,px,py,s,t))anim=true}
  // сетка и подписи
  cx.strokeStyle='rgba(0,0,0,.18)';cx.lineWidth=1;cx.beginPath();
  for(let x=0;x<=B.w;x++){cx.moveTo(ox+x*s+.5,oy);cx.lineTo(ox+x*s+.5,oy+B.h*s)}for(let y=0;y<=B.h;y++){cx.moveTo(ox,oy+y*s+.5);cx.lineTo(ox+B.w*s,oy+y*s+.5)}cx.stroke();
  // декорации (сортировка по y — нижние поверх)
  for(const p of B.props){if(propDraw(p,ox+p.x*s,oy+p.y*s,s,t))anim=true}   // сервер отдаёт по строкам сверху вниз
  // метки игроков
  for(const [who,m] of Object.entries(B.marks||{}))markDraw(m,who);
  // туман войны: мягкие края — маска 1 пиксель на клетку, растянутая со сглаживанием
  if(B.fog&&B.vis)fogDraw(ox,oy,s);
  if(s>=20){cx.fillStyle='rgba(233,228,240,.6)';cx.font=`${Math.min(12,s*.3)|0}px sans-serif`;cx.textAlign='center';cx.textBaseline='middle';   // координаты — поверх тумана
    for(let x=0;x<B.w;x++)cx.fillText(colName(x),ox+x*s+s/2,oy-9);cx.textAlign='right';for(let y=0;y<B.h;y++)cx.fillText(String(y+1),ox-5,oy+y*s+s/2)}
  // планы хода («призраки»): путь, метры, ⚔ где враг ударит вдогонку
  const now=B.now,tn=performance.now();
  for(const [k,pl] of Object.entries(B.plans||{})){if(drag&&drag.key===k)continue;const e=B.ents.find(x=>x.key===k);if(e&&planDraw(e,pl,ox,oy,s,tn))anim=true}
  // фишки (с плавным переездом и вздрагиванием от урона)
  for(const e of B.ents){if(!e.pos)continue;if(drag&&drag.kind==='tok'&&drag.key===e.key)continue;
    const p=animPos(e,tn);let jx=0;const hit=HIT[e.key];
    if(hit&&tn-hit<380){jx=Math.sin((tn-hit)/22)*s*.06*(1-(tn-hit)/380);anim=true}
    if(p.moving)anim=true;
    tokDraw(e,ox+p.x*s+jx,oy+p.y*s,s,e.key===now,1);
    if(hit&&tn-hit<380){cx.strokeStyle=`rgba(255,70,60,${.8*(1-(tn-hit)/380)})`;cx.lineWidth=s*.08;cx.beginPath();cx.arc(ox+p.x*s+s/2+jx,oy+p.y*s+s/2,s*.48,0,7);cx.stroke()}}
  if(skinAnim){anim=true;skinAnim=false}
  if(floaters.length){floatDraw(ox,oy,s,tn);anim=true}
  if(B.weather&&B.weather!=='none'&&PREF_FX()){weatherDraw(r,ox,oy,s,t);anim=true}
  if(drag&&drag.kind==='tok'){const e=B.ents.find(x=>x.key===drag.key);if(e){const st=e.from||e.pos;
      pathDraw(st,[drag.cx,drag.cy],e);tokDraw(e,ox+drag.cx*s,oy+drag.cy*s,s,e.key===now,.85)}}
  if(drag&&drag.kind==='plan'){const e=B.ents.find(x=>x.key===drag.key);if(e){
      pathDraw(e.pos,[drag.cx,drag.cy],{speed:e.speed*2});tokDraw(e,ox+drag.cx*s,oy+drag.cy*s,s,false,.5)}}
  if(drag&&drag.kind==='ruler')pathDraw([drag.sx,drag.sy],[drag.cx,drag.cy],null);
  if(hover&&(tool==='circle'||tool==='point')&&!drag)markDraw({kind:tool,x:hover[0],y:hover[1],r:markR},'',true);
  if(hover){cx.strokeStyle='rgba(217,178,95,.85)';cx.lineWidth=2;cx.strokeRect(ox+hover[0]*s+1,oy+hover[1]*s+1,s-2,s-2)}
  if(anim)raf=requestAnimationFrame(paint);
}
// ---------- планы хода ----------
function inCombat(){return !!(B&&B.on&&B.order&&B.order.length)}
function planDraw(e,pl,ox,oy,s,tn){const P=pl.path||[];if(P.length<2)return;cx.save();
  const col=pl.oa&&pl.oa.length?'#ff8a6a':pl.dash?'#f3c44c':'#8fd0ff';
  cx.strokeStyle=col;cx.lineWidth=Math.max(2,s*.08);cx.setLineDash([s*.18,s*.14]);cx.lineDashOffset=-(tn/40)%100;cx.lineJoin='round';
  cx.beginPath();P.forEach((c,i)=>{const x=ox+c[0]*s+s/2,y=oy+c[1]*s+s/2;i?cx.lineTo(x,y):cx.moveTo(x,y)});cx.stroke();cx.setLineDash([]);
  const end=P[P.length-1],ex=ox+end[0]*s+s/2,ey=oy+end[1]*s+s/2;
  cx.restore();
  tokDraw(e,ox+pl.x*s,oy+pl.y*s,s,false,.45);
  const lbl=`${String(pl.m).replace('.0','')} м`+(pl.dash?' · рывок':'')+(pl.dis?' · отход':'');cx.save();cx.font=`700 ${Math.max(10,Math.min(13,s*.32))|0}px sans-serif`;
  const w=cx.measureText(lbl).width+10;cx.fillStyle='rgba(14,12,18,.88)';cx.fillRect(ex-w/2,ey-s*.5-18,w,17);cx.fillStyle=col;cx.textAlign='center';cx.textBaseline='middle';cx.fillText(lbl,ex,ey-s*.5-9.5);
  for(const o of pl.oa||[]){const x=ox+o.at[0]*s+s/2,y=oy+o.at[1]*s+s/2,pulse=.6+.4*Math.sin(tn/160);cx.globalAlpha=pulse;cx.fillStyle='rgba(200,40,30,.85)';
    cx.beginPath();cx.arc(x,y,s*.26,0,7);cx.fill();cx.globalAlpha=1;cx.font=`${Math.max(10,s*.3)|0}px sans-serif`;cx.fillStyle='#fff';cx.fillText('⚔',x,y+1)}
  cx.restore();return true}

// ---------- интерактивные предметы ----------
function usable(p){return USE[p.t]&&!(p.st==='open'||p.st==='broken'||p.st==='searched')}
function nearMe(p){const k=myKey();const e=k&&B.ents.find(x=>x.key===k);return e&&e.pos&&Math.max(Math.abs(e.pos[0]-p.x),Math.abs(e.pos[1]-p.y))<=1}
function useBadge(p,px,py,s,t){if(!usable(p)||s<14)return false;let glow=false;if(p.t==='crate'&&!nearMe(p))return false;   // ящиков много — значок только вблизи
  if(nearMe(p)){const a=.45+.35*Math.sin(t*4);cx.strokeStyle=`rgba(255,205,90,${a})`;cx.lineWidth=Math.max(2,s*.07);cx.beginPath();cx.arc(px+s/2,py+s/2,s*.62,0,7);cx.stroke();glow=true}
  const ic=USE[p.t]==='search'?'🔎':p.st==='jammed'?'⛓':p.lock?'🔒':'✋';
  cx.font=`${Math.max(10,s*.32)|0}px sans-serif`;cx.textAlign='center';cx.textBaseline='middle';cx.fillStyle='rgba(10,8,16,.7)';
  cx.beginPath();cx.arc(px+s*.86,py+s*.14,s*.2,0,7);cx.fill();cx.fillText(ic,px+s*.86,py+s*.15);return glow}
let usePop=null;
window.boardCell=(x,y)=>{const r=wrap.getBoundingClientRect();return[r.left+view.ox+(x+.5)*view.s,r.top+view.oy+(y+.5)*view.s]};   // для автотестов
function closeUse(){if(usePop){usePop.remove();usePop=null}}
function openUse(p,ev){closeUse();const r=wrap.getBoundingClientRect();const d=document.createElement('div');d.id='usepop';usePop=d;
  const name=(PROP[p.t]||p.t).split(' · ')[0],lk=USE[p.t]==='lock'?' · '+LOCKN[p.lock||0]:'';
  const st={jammed:'замок заклинило',open:'открыт',broken:'взломан',searched:'обыскан'}[p.st]||'';
  d.innerHTML=`<b></b><div class="us"></div><div class="ub"></div>`;d.querySelector('b').textContent=name[0].toUpperCase()+name.slice(1)+lk;d.querySelector('.us').textContent=st;
  const bt=(txt,fn,dis)=>{const b=document.createElement('button');b.textContent=txt;b.disabled=!!dis;b.onclick=()=>{closeUse();fn()};d.querySelector('.ub').appendChild(b)};
  const mine=myKey(),busy=S&&S.phase!=='collect';
  if(!mine)d.querySelector('.us').textContent='Ваш герой не на поле';
  else if(!usable(p)){}
  else if(!nearMe(p))d.querySelector('.us').textContent='Подойдите вплотную — на соседнюю клетку';
  else if(busy)d.querySelector('.us').textContent='Мастер отвечает — подождите';
  else if(USE[p.t]==='search')bt('🔎 Обыскать',()=>doUse(p,'search'));
  else if(p.st==='jammed')bt('💪 Выломать (мастер бросит СИЛ)',()=>doUse(p,'force'));
  else if(!p.lock)bt('📦 Открыть',()=>doUse(p,'open'));
  else if(p.try)d.querySelector('.us').textContent=`Замок пробует ${p.try} — ждём мастера`;
  else{bt('🗝 Отмычки: мини-игра → преимущество',()=>lockpick(p));bt('🎲 Вскрыть без мини-игры',()=>doUse(p,'pick',{skip:1}));bt('💪 Выломать (мастер бросит СИЛ)',()=>doUse(p,'force'))}
  const x=Math.min(r.width-250,ev.clientX-r.left+10),y=Math.min(r.height-140,ev.clientY-r.top+10);d.style.left=x+'px';d.style.top=y+'px';wrap.appendChild(d)}
function doUse(p,act,res){return api('use',{x:p.x,y:p.y,act,res}).then(j=>{try{toast('В ход ушло: '+j.text)}catch(e){}}).catch(()=>{})}

// мини-игра «отмычки»: кольца замка, в каждом прорезь; кнопка/пробел, когда отмычка над прорезью
function lockpick(p){
  const lock=p.lock||1,total=lock+1;let pin=0,picks=3,broke=0,started=false,done=false,ang=0,dir=1,last=performance.now(),shake=0,flashOk=0;
  const zones=[];for(let i=0;i<total;i++)zones.push({a:Math.random()*6.283,w:[0,.8,.6,.42][lock]*(1-i*.08)});
  const speed=i=>[0,1.7,2.3,2.9][lock]*(1+i*.12);
  const ov=document.createElement('div');ov.id='lockpick';ov.innerHTML=`<div class="lpbox"><div class="lph"><b>🗝 Отмычки</b><span></span><button class="lpx">✕</button></div>
    <canvas width="320" height="320"></canvas><div class="lpt">Пробел или клик — когда отмычка над светлой прорезью. Удача даст преимущество к броску мастера</div><div class="lpp"></div></div>`;
  document.body.appendChild(ov);const c=ov.querySelector('canvas'),g=c.getContext('2d');ov.querySelector('.lph span').textContent=LOCKN[lock]+' · штифтов: '+total;
  const picksEl=ov.querySelector('.lpp');const showPicks=()=>{picksEl.textContent='Отмычки: '+'🗝'.repeat(picks)+'✖'.repeat(3-picks)};showPicks();
  function finish(ok){if(done)return;done=true;window.removeEventListener('keydown',key,true);
    ov.querySelector('.lpt').textContent=ok?'🔓 Щёлк! Руки нашли все штифты — бросок с ПРЕИМУЩЕСТВОМ':'🔒 Отмычки сломаны — бросок с ПОМЕХОЙ';ov.classList.add(ok?'ok':'bad');
    try{ok?(tone(660,.08,'square',.05),tone(990,.25,'triangle',.06,.09)):tone(120,.4,'sawtooth',.06)}catch(e){}
    doUse(p,'pick',{ok,pins:pin,broke});setTimeout(()=>ov.remove(),1600)}
  function tryPin(){if(done)return;started=true;const z=zones[pin];let d=Math.abs(((ang-z.a)%6.283+6.283+3.1416)%6.283-3.1416);
    if(d<=z.w/2){pin++;flashOk=performance.now();try{tone(520+pin*120,.06,'square',.05)}catch(e){}dir=-dir;if(pin>=total)finish(true)}
    else{picks--;broke++;shake=performance.now();try{tone(180,.12,'sawtooth',.06)}catch(e){}showPicks();if(picks<=0)finish(false)}}
  function key(e){if(e.code==='Space'||e.code==='Enter'){e.preventDefault();e.stopPropagation();tryPin()}else if(e.code==='Escape'){e.preventDefault();cancel()}}
  function cancel(){if(done)return;if(started)finish(false);else{done=true;window.removeEventListener('keydown',key,true);ov.remove()}}
  window.addEventListener('keydown',key,true);c.onclick=tryPin;ov.querySelector('.lpx').onclick=cancel;
  (function frame(tn){if(!ov.isConnected)return;const dt=Math.min(.05,(tn-last)/1000);last=tn;if(!done&&pin<total)ang+=dir*speed(pin)*dt;
    g.clearRect(0,0,320,320);g.save();const sh=tn-shake<250?Math.sin((tn-shake)/18)*6*(1-(tn-shake)/250):0;g.translate(160+sh,160);
    g.fillStyle='#1a1424';g.beginPath();g.arc(0,0,150,0,7);g.fill();g.strokeStyle='#6e5a32';g.lineWidth=6;g.stroke();
    for(let i=0;i<total;i++){const R=130-i*(90/total),z=zones[i];
      g.lineWidth=12;g.strokeStyle=i<pin?'#d9a632':i===pin?'#4b4060':'#2c2538';g.beginPath();g.arc(0,0,R,0,7);g.stroke();
      if(i>=pin){g.strokeStyle=i===pin?`rgba(255,240,190,${.75+.25*Math.sin(tn/120)})`:'rgba(255,240,190,.25)';g.beginPath();g.arc(0,0,R,z.a-z.w/2,z.a+z.w/2);g.stroke()}}
    if(pin<total){const R=130-pin*(90/total);g.save();g.rotate(ang);g.strokeStyle='#cfd6e0';g.lineWidth=4;g.beginPath();g.moveTo(0,0);g.lineTo(R+10,0);g.stroke();
      g.fillStyle='#e8edf3';g.beginPath();g.moveTo(R+16,0);g.lineTo(R+4,-6);g.lineTo(R+4,6);g.fill();g.restore()}
    g.fillStyle=done&&pin>=total?'#d9a632':'#3a3048';g.beginPath();g.arc(0,0,22,0,7);g.fill();g.fillStyle='#0d0a12';g.fillRect(-4,-10,8,20);
    if(tn-flashOk<200){g.fillStyle=`rgba(255,220,120,${.35*(1-(tn-flashOk)/200)})`;g.beginPath();g.arc(0,0,150,0,7);g.fill()}
    g.restore();requestAnimationFrame(frame)})(performance.now())}

// ---------- туман ----------
let fogCv=null,fogKey='';
function fogDraw(ox,oy,s){
  const key=B.id+':'+B.vis+':'+B.seen;
  if(key!==fogKey){fogKey=key;fogCv=document.createElement('canvas');fogCv.width=B.w;fogCv.height=B.h;const f=fogCv.getContext('2d');
    const im=f.createImageData(B.w,B.h);
    for(let i=0;i<B.w*B.h;i++){const v=B.vis[i]==='1',sn=B.seen&&B.seen[i]==='1';im.data[i*4]=6;im.data[i*4+1]=5;im.data[i*4+2]=12;im.data[i*4+3]=v?0:sn?140:250}
    f.putImageData(im,0,0)}
  cx.save();cx.imageSmoothingEnabled=true;cx.imageSmoothingQuality='high';
  // маска на полклетки шире краёв — сглаживание даёт мягкий переход света в тьму
  cx.drawImage(fogCv,ox-s/2,oy-s/2,B.w*s+s,B.h*s+s);cx.restore();
  cx.save();cx.globalAlpha=.6;cx.drawImage(fogCv,ox,oy,B.w*s,B.h*s);cx.restore()}

// ---------- анимации ----------
const MOVE_MS=420,prevE={},anims={},HIT={},floaters=[];
function animPos(e,tn){const a=anims[e.key];if(!a)return{x:e.pos[0],y:e.pos[1]};
  const k=Math.min(1,(tn-a.t0)/MOVE_MS),q=1-Math.pow(1-k,3);if(k>=1){delete anims[e.key];return{x:e.pos[0],y:e.pos[1]}}
  return{x:a.fx+(e.pos[0]-a.fx)*q,y:a.fy+(e.pos[1]-a.fy)*q,moving:true}}
function diffBoard(nb){const tn=performance.now();
  for(const e of nb.ents||[]){const o=prevE[e.key];
    if(o&&o.pos&&e.pos&&(o.pos[0]!==e.pos[0]||o.pos[1]!==e.pos[1])&&!(drag&&drag.key===e.key)){
      const cur=anims[e.key]?animPos({...e,pos:o.pos},tn):{x:o.pos[0],y:o.pos[1]};anims[e.key]={fx:cur.x,fy:cur.y,t0:tn}}
    if(o&&e.max&&o.hp!=null&&e.hp!=null&&o.hp!==e.hp){const d=e.hp-o.hp;floaters.push({key:e.key,text:(d>0?'+':'')+d,col:d<0?'#ff5a4f':'#6fe38f',t0:tn});if(d<0)HIT[e.key]=tn}
    if(o&&!e.max&&o.state!==e.state&&e.state){floaters.push({key:e.key,text:e.state==='повержен'?'☠ повержен':e.state,col:'#ffb35a',t0:tn});HIT[e.key]=tn}
    prevE[e.key]={pos:e.pos&&[...e.pos],hp:e.hp,state:e.state}}
  for(const k in prevE)if(!(nb.ents||[]).some(e=>e.key===k))delete prevE[k]}
function floatDraw(ox,oy,s,tn){
  for(let i=floaters.length-1;i>=0;i--){const f=floaters[i],age=(tn-f.t0)/1400;if(age>=1){floaters.splice(i,1);continue}
    const e=B.ents.find(x=>x.key===f.key);if(!e||!e.pos)continue;const p=animPos(e,tn);
    cx.save();cx.globalAlpha=1-age*age;cx.font=`900 ${Math.max(14,s*.5)|0}px Georgia,serif`;cx.textAlign='center';cx.textBaseline='middle';
    const x=ox+p.x*s+s/2,y=oy+p.y*s-age*s*.9;cx.lineWidth=4;cx.strokeStyle='rgba(0,0,0,.85)';cx.strokeText(f.text,x,y);cx.fillStyle=f.col;cx.fillText(f.text,x,y);cx.restore()}}

// ---------- погода ----------
const parts=[];let partKind='';
function PREF_FX(){try{return typeof PREF==='undefined'||PREF.fx!==false}catch(e){return true}}
function weatherDraw(r,ox,oy,s,t){
  const W=Math.min(r.width,ox+B.w*s)-Math.max(0,ox),H=Math.min(r.height,oy+B.h*s)-Math.max(0,oy),X0=Math.max(0,ox),Y0=Math.max(0,oy);
  if(W<=0||H<=0)return;const kind=B.weather;
  const want={rain:220,snow:140,fog:14,ash:90,embers:60}[kind]||0;
  if(partKind!==kind){parts.length=0;partKind=kind}
  while(parts.length<want)parts.push({x:Math.random(),y:Math.random(),v:.5+Math.random(),z:Math.random(),ph:Math.random()*6.3});
  const dt=1/60;cx.save();cx.beginPath();cx.rect(X0,Y0,W,H);cx.clip();
  for(const p of parts){
    if(kind==='rain'){p.y+=dt*1.6*p.v;p.x+=dt*.25*p.v;if(p.y>1){p.y=0;p.x=Math.random()}if(p.x>1)p.x-=1;
      const x=X0+p.x*W,y=Y0+p.y*H;cx.strokeStyle=`rgba(170,200,255,${.25+p.z*.3})`;cx.lineWidth=1;cx.beginPath();cx.moveTo(x,y);cx.lineTo(x-4,y-14-p.z*8);cx.stroke()}
    else if(kind==='snow'){p.y+=dt*.08*p.v;p.x+=Math.sin(t*1.3+p.ph)*.0006;if(p.y>1){p.y=0;p.x=Math.random()}
      cx.fillStyle=`rgba(255,255,255,${.5+p.z*.4})`;cx.beginPath();cx.arc(X0+p.x*W,Y0+p.y*H,1+p.z*2.2,0,7);cx.fill()}
    else if(kind==='ash'){p.y+=dt*.04*p.v;p.x+=Math.sin(t*.7+p.ph)*.0005+dt*.01;if(p.y>1){p.y=0;p.x=Math.random()}if(p.x>1)p.x-=1;
      cx.fillStyle=`rgba(${120+p.z*60|0},${115+p.z*50|0},${110+p.z*40|0},${.35+p.z*.35})`;cx.fillRect(X0+p.x*W,Y0+p.y*H,1.5+p.z*2,1.5+p.z*2)}
    else if(kind==='embers'){p.y-=dt*.05*p.v;p.x+=Math.sin(t*2+p.ph)*.0008;if(p.y<0){p.y=1;p.x=Math.random()}
      const a=.4+.4*Math.sin(t*6+p.ph);cx.fillStyle=`rgba(255,${140+p.z*80|0},60,${a})`;cx.beginPath();cx.arc(X0+p.x*W,Y0+p.y*H,1+p.z*1.8,0,7);cx.fill()}
    else if(kind==='fog'){p.x+=dt*.006*p.v;if(p.x>1.3)p.x=-.3;const x=X0+p.x*W,y=Y0+p.y*H,rad=(.15+p.z*.2)*Math.max(W,H);
      const g=cx.createRadialGradient(x,y,0,x,y,rad);g.addColorStop(0,'rgba(200,205,215,.16)');g.addColorStop(1,'rgba(200,205,215,0)');cx.fillStyle=g;cx.fillRect(x-rad,y-rad,rad*2,rad*2)}
  }
  cx.restore()}

function tileDraw(c,x,y,px,py,s,t){
  const base=(TILE[c]||TILE.g)[0],v=hash(x,y);cx.fillStyle=shade(base,.92+v*.16);cx.fillRect(px,py,s+.5,s+.5);
  if(c==='g'||c==='G'){cx.strokeStyle=shade(base,c==='G'?1.35:1.25);cx.lineWidth=1;cx.beginPath();const n=c==='G'?7:4;
    for(let i=0;i<n;i++){const a=px+hash(x,y,i)*s,b=py+hash(x,y,i+9)*s;cx.moveTo(a,b);cx.lineTo(a+(hash(x,y,i+3)-.5)*s*.12,b-s*.13)}cx.stroke()}
  else if(c==='f'){cx.strokeStyle='rgba(40,25,10,.45)';cx.lineWidth=1;cx.beginPath();for(let i=1;i<3;i++){cx.moveTo(px,py+i*s/3);cx.lineTo(px+s,py+i*s/3)}
    const k=(hash(x,y,2)*s)|0;cx.moveTo(px+k,py);cx.lineTo(px+k,py+s/3);cx.stroke()}
  else if(c==='k'){cx.fillStyle='rgba(255,255,255,.06)';cx.beginPath();cx.moveTo(px+s*hash(x,y,1),py);cx.lineTo(px+s,py+s*hash(x,y,2));cx.lineTo(px+s*hash(x,y,3)*.6,py+s*.7);cx.fill();
    cx.fillStyle='rgba(0,0,0,.25)';cx.fillRect(px,py+s*.8,s,s*.2)}
  else if(c==='s'||c==='x'){cx.strokeStyle='rgba(0,0,0,.25)';cx.strokeRect(px+2,py+2,s-4,s-4);
    if(c==='x'){cx.fillStyle='rgba(255,255,255,.05)';cx.fillRect(px,py,s,s*.25);cx.fillStyle='rgba(0,0,0,.25)';cx.fillRect(px,py+s*.82,s,s*.18)}}
  else if(c==='w'||c==='h'){cx.strokeStyle=`rgba(255,255,255,${c==='w'?.12:.2})`;cx.lineWidth=1.2;cx.beginPath();
    for(let i=0;i<2;i++){const yy=py+s*(.3+i*.4)+Math.sin(t*1.4+x*.9+y*1.7+i)*s*.06;cx.moveTo(px+s*.15,yy);cx.quadraticCurveTo(px+s*.5,yy-s*.08,px+s*.85,yy)}cx.stroke();return true}
  else if(c==='n'||c==='N'){if(hash(x,y,5)>.6){cx.fillStyle='rgba(255,255,255,.8)';cx.fillRect(px+hash(x,y,6)*s,py+hash(x,y,7)*s,2,2)}}
  else if(c==='i'){cx.strokeStyle='rgba(255,255,255,.45)';cx.beginPath();cx.moveTo(px+s*.2,py+s*.7);cx.lineTo(px+s*.6,py+s*.25);cx.stroke()}
  else if(c==='a'||c==='A'){if(c==='A'){cx.strokeStyle='rgba(90,60,20,.3)';cx.beginPath();cx.moveTo(px,py+s*.6);cx.quadraticCurveTo(px+s/2,py+s*.3,px+s,py+s*.6);cx.stroke()}}
  else if(c==='m'||c==='p'){cx.fillStyle='rgba(20,15,5,.25)';cx.beginPath();cx.ellipse(px+s*hash(x,y,1),py+s*hash(x,y,2),s*.18,s*.1,0,0,7);cx.fill()}
  else if(c==='r'){cx.fillStyle='rgba(0,0,0,.12)';cx.beginPath();cx.arc(px+s*hash(x,y,4),py+s*hash(x,y,8),s*.06,0,7);cx.fill()}
  return false}
function blob(px,py,s,rr,col,hi,n,seed){cx.fillStyle='rgba(0,0,0,.3)';cx.beginPath();cx.ellipse(px+s*.58,py+s*.62,s*rr,s*rr*.8,0,0,7);cx.fill();
  cx.fillStyle=col;cx.beginPath();for(let i=0;i<n;i++){const a=i/n*6.283,rx=s*rr*(.75+.35*hash(seed,i));cx.moveTo(px+s/2,py+s/2);cx.arc(px+s/2+Math.cos(a)*s*.12,py+s/2+Math.sin(a)*s*.12,rx*.75,0,7)}cx.fill();
  cx.fillStyle=hi;cx.beginPath();cx.arc(px+s*.42,py+s*.4,s*rr*.45,0,7);cx.fill()}
function propKind(p){return (p.t==='chest'||p.t==='cabinet')&&(p.st==='open'||p.st==='broken')?p.t+'_open':p.t}
function propDraw(p,px,py,s,t){
  const pk=propKind(p);const im=sprite(pk);if(im){const k=SPRITE_K[pk]||1.5;
    if(p.st==='searched')cx.globalAlpha=.72;cx.drawImage(im,px+s/2-s*k/2,py+s/2-s*k/2,s*k,s*k);cx.globalAlpha=1;   // кадр рендера = 1,3 клетки
    const ub=USE[p.t]?useBadge(p,px,py,s,t):false;
    if(p.t==='fire'){const f=.6+.4*Math.sin(t*9+p.x*7);cx.fillStyle=`rgba(255,150,50,${.18*f})`;cx.beginPath();cx.arc(px+s/2,py+s/2,s*.7,0,7);cx.fill();return true}return ub}
  const sd=p.x*31+p.y;cx.lineWidth=Math.max(1,s*.05);
  switch(p.t){
  case 'tree':blob(px,py,s,.46,'#2f5a24','#4c8236',7,sd);break;
  case 'palm':{cx.strokeStyle='#4f8a2d';cx.lineWidth=s*.09;for(let i=0;i<6;i++){const a=i/6*6.283+hash(sd,i);cx.beginPath();cx.moveTo(px+s/2,py+s/2);cx.quadraticCurveTo(px+s/2+Math.cos(a)*s*.3,py+s/2+Math.sin(a)*s*.3-s*.1,px+s/2+Math.cos(a)*s*.5,py+s/2+Math.sin(a)*s*.5)}cx.stroke();cx.fillStyle='#6b4a2a';cx.beginPath();cx.arc(px+s/2,py+s/2,s*.09,0,7);cx.fill();break}
  case 'pine':{cx.fillStyle='rgba(0,0,0,.3)';cx.beginPath();cx.ellipse(px+s*.58,py+s*.62,s*.4,s*.32,0,0,7);cx.fill();
    for(let k=0;k<3;k++){const rr=s*(.46-k*.13);cx.fillStyle=['#1f4a2c','#2a5d37','#3a7446'][k];cx.beginPath();for(let i=0;i<8;i++){const a=i/8*6.283+k*.3,rad=i%2?rr*.6:rr;cx.lineTo(px+s/2+Math.cos(a)*rad,py+s/2+Math.sin(a)*rad)}cx.fill()}
    if(TILE.n&&B.biome==='frost'){cx.fillStyle='rgba(255,255,255,.55)';cx.beginPath();cx.arc(px+s*.45,py+s*.42,s*.1,0,7);cx.fill()}break}
  case 'deadtree':{cx.strokeStyle='#5a4a3e';cx.lineWidth=s*.07;cx.beginPath();for(let i=0;i<5;i++){const a=i/5*6.283+hash(sd,i);cx.moveTo(px+s/2,py+s/2);cx.lineTo(px+s/2+Math.cos(a)*s*.42,py+s/2+Math.sin(a)*s*.42)}cx.stroke();cx.fillStyle='#3a2f28';cx.beginPath();cx.arc(px+s/2,py+s/2,s*.1,0,7);cx.fill();break}
  case 'bush':for(let i=0;i<4;i++){cx.fillStyle=i%2?'#3d6b2c':'#4d7f37';cx.beginPath();cx.arc(px+s*(.3+hash(sd,i)*.4),py+s*(.3+hash(sd,i+5)*.4),s*.17,0,7);cx.fill()}break;
  case 'reeds':cx.strokeStyle='#7f8f43';cx.lineWidth=1.3;cx.beginPath();for(let i=0;i<9;i++){const a=px+s*(.15+hash(sd,i)*.7),b=py+s*(.85);cx.moveTo(a,b);cx.lineTo(a+(hash(sd,i+3)-.5)*s*.2,py+s*(.15+hash(sd,i+7)*.3))}cx.stroke();break;
  case 'rock':case 'boulder':case 'icerock':case 'cliff':{const big=p.t==='rock'?.24:p.t==='cliff'?.52:.4,col=p.t==='icerock'?'#9fd0e6':p.t==='cliff'?'#4e4b52':'#77757c';
    cx.fillStyle='rgba(0,0,0,.3)';cx.beginPath();cx.ellipse(px+s*.56,py+s*.6,s*big,s*big*.75,0,0,7);cx.fill();cx.fillStyle=col;cx.beginPath();
    for(let i=0;i<7;i++){const a=i/7*6.283,rad=s*big*(.75+.35*hash(sd,i));cx.lineTo(px+s/2+Math.cos(a)*rad,py+s/2+Math.sin(a)*rad)}cx.closePath();cx.fill();
    cx.fillStyle='rgba(255,255,255,.18)';cx.beginPath();cx.arc(px+s*.42,py+s*.42,s*big*.35,0,7);cx.fill();break}
  case 'log':cx.fillStyle='#6b4a2a';cx.save();cx.translate(px+s/2,py+s/2);cx.rotate(hash(sd,1)*3);cx.fillRect(-s*.42,-s*.12,s*.84,s*.24);cx.fillStyle='#a07a4a';cx.beginPath();cx.ellipse(s*.42,0,s*.06,s*.12,0,0,7);cx.fill();cx.restore();break;
  case 'stump':cx.fillStyle='#6b4a2a';cx.beginPath();cx.arc(px+s/2,py+s/2,s*.2,0,7);cx.fill();cx.strokeStyle='#a07a4a';cx.beginPath();cx.arc(px+s/2,py+s/2,s*.12,0,7);cx.stroke();break;
  case 'cactus':cx.fillStyle='#4d8a3c';cx.beginPath();cx.arc(px+s/2,py+s/2,s*.16,0,7);cx.fill();cx.fillRect(px+s*.22,py+s*.45,s*.56,s*.1);cx.fillStyle='#6aab52';cx.beginPath();cx.arc(px+s*.47,py+s*.47,s*.06,0,7);cx.fill();break;
  case 'crate':cx.fillStyle='rgba(0,0,0,.3)';cx.fillRect(px+s*.2,py+s*.22,s*.7,s*.7);cx.fillStyle='#9a7341';cx.fillRect(px+s*.15,py+s*.15,s*.7,s*.7);cx.strokeStyle='#5c3f1f';cx.strokeRect(px+s*.15,py+s*.15,s*.7,s*.7);cx.beginPath();cx.moveTo(px+s*.15,py+s*.15);cx.lineTo(px+s*.85,py+s*.85);cx.moveTo(px+s*.85,py+s*.15);cx.lineTo(px+s*.15,py+s*.85);cx.stroke();break;
  case 'barrel':cx.fillStyle='#7a5530';cx.beginPath();cx.arc(px+s/2,py+s/2,s*.3,0,7);cx.fill();cx.strokeStyle='#3c2a18';cx.beginPath();cx.arc(px+s/2,py+s/2,s*.3,0,7);cx.stroke();cx.beginPath();cx.arc(px+s/2,py+s/2,s*.18,0,7);cx.stroke();break;
  case 'pillar':cx.fillStyle='rgba(0,0,0,.35)';cx.beginPath();cx.arc(px+s*.58,py+s*.58,s*.36,0,7);cx.fill();cx.fillStyle='#8a8890';cx.beginPath();cx.arc(px+s/2,py+s/2,s*.36,0,7);cx.fill();cx.fillStyle='#a9a7ae';cx.beginPath();cx.arc(px+s*.44,py+s*.44,s*.2,0,7);cx.fill();break;
  case 'statue':cx.fillStyle='#55535a';cx.fillRect(px+s*.15,py+s*.15,s*.7,s*.7);cx.fillStyle='#9b98a0';cx.beginPath();cx.arc(px+s/2,py+s*.45,s*.2,0,7);cx.fill();break;
  case 'ruin':cx.fillStyle='#6f6a62';cx.fillRect(px+s*.1,py+s*.1,s*.8,s*.2);cx.fillRect(px+s*.1,py+s*.1,s*.2,s*.6);cx.fillStyle='#8a847a';cx.fillRect(px+s*.55,py+s*.6,s*.18,s*.15);break;
  case 'grave':cx.fillStyle='#7d7a80';cx.beginPath();cx.roundRect(px+s*.3,py+s*.2,s*.4,s*.55,[s*.18,s*.18,2,2]);cx.fill();cx.fillStyle='#3a3540';cx.fillRect(px+s*.47,py+s*.32,s*.06,s*.22);cx.fillRect(px+s*.4,py+s*.38,s*.2,s*.05);break;
  case 'tent':cx.fillStyle='#8a3d2e';cx.beginPath();cx.moveTo(px+s/2,py+s*.08);cx.lineTo(px+s*.92,py+s/2);cx.lineTo(px+s/2,py+s*.92);cx.lineTo(px+s*.08,py+s/2);cx.fill();cx.strokeStyle='#5a241a';cx.beginPath();cx.moveTo(px+s/2,py+s*.08);cx.lineTo(px+s/2,py+s*.92);cx.stroke();break;
  case 'fire':{const f=.8+.2*Math.sin(t*9+sd);cx.fillStyle='rgba(255,140,40,.25)';cx.beginPath();cx.arc(px+s/2,py+s/2,s*.45*f,0,7);cx.fill();cx.fillStyle='#e8762a';cx.beginPath();cx.arc(px+s/2,py+s/2,s*.2*f,0,7);cx.fill();cx.fillStyle='#ffd35a';cx.beginPath();cx.arc(px+s/2,py+s/2,s*.1*f,0,7);cx.fill();return true}
  case 'well':cx.fillStyle='#6f6c74';cx.beginPath();cx.arc(px+s/2,py+s/2,s*.38,0,7);cx.fill();cx.fillStyle='#244a6a';cx.beginPath();cx.arc(px+s/2,py+s/2,s*.24,0,7);cx.fill();break;
  case 'table':cx.fillStyle='#7a5530';cx.fillRect(px+s*.15,py+s*.25,s*.7,s*.5);break;
  case 'mast':cx.fillStyle='#5c3f1f';cx.beginPath();cx.arc(px+s/2,py+s/2,s*.18,0,7);cx.fill();cx.fillRect(px+s*.05,py+s*.45,s*.9,s*.1);break;
  case 'boat':cx.fillStyle='#6b4a2a';cx.beginPath();cx.ellipse(px+s/2,py+s/2,s*.45,s*.24,hash(sd,2),0,7);cx.fill();cx.fillStyle='#8b6a43';cx.beginPath();cx.ellipse(px+s/2,py+s/2,s*.34,s*.15,hash(sd,2),0,7);cx.fill();break;
  case 'stalag':{cx.fillStyle='rgba(0,0,0,.3)';cx.beginPath();cx.ellipse(px+s*.56,py+s*.6,s*.3,s*.24,0,0,7);cx.fill();for(let k=0;k<3;k++){cx.fillStyle=['#5e554c','#776d62','#948a7e'][k];cx.beginPath();cx.arc(px+s/2-k*s*.03,py+s/2-k*s*.03,s*(.3-k*.09),0,7);cx.fill()}break}
  case 'shroom':for(let i=0;i<5;i++){const a=px+s*(.25+hash(sd,i)*.5),b=py+s*(.25+hash(sd,i+4)*.5);cx.fillStyle='rgba(120,230,210,.25)';cx.beginPath();cx.arc(a,b,s*.12,0,7);cx.fill();cx.fillStyle='#7fe0cf';cx.beginPath();cx.arc(a,b,s*.06,0,7);cx.fill()}break;
  case 'bones':cx.strokeStyle='#e6dfcf';cx.lineWidth=s*.06;cx.beginPath();cx.moveTo(px+s*.25,py+s*.3);cx.lineTo(px+s*.7,py+s*.65);cx.moveTo(px+s*.65,py+s*.25);cx.lineTo(px+s*.35,py+s*.7);cx.stroke();break;
  }return false}
// фигурки из Blender (web/assets/tokens): icon=knight и т.п.
const TOKENS=new Set(['knight','soldier','skeleton','zombie','mage','priest','ogre','dragon','wolf','beast','goblin','archer','cultist','ghost']);
const tokImgs={};
function tokImg(n){if(!TOKENS.has(n))return null;let im=tokImgs[n];if(!im){im=new Image();im.onload=()=>draw();im.src='/static/assets/tokens/'+n+'.png';tokImgs[n]=im}
  return im.complete&&im.naturalWidth?im:null}
function sideColor(e){return e.color||(e.side==='us'?'#3f7fbf':e.side==='npc'?'#b08a2e':'#b23a3a')}
// ---------- облик фишки героя (цвет, рамка, аура, лицо, эмблема — открываются уровнем и ачивками) ----------
const SKIN_COL={blue:'#3f7fbf',red:'#b23a3a',green:'#3f9a5a',violet:'#7a4fc0',teal:'#2f9a9a',orange:'#c8752c',silver:'#9aa6b3',gold:'#c9952a',blood:'#7a0f1c'};
let skinAnim=false;
function skinFill(sk,cxp,cyp,R,t){
  if(sk.color==='prism'){const g=cx.createConicGradient?cx.createConicGradient(t*1.5,cxp,cyp):null;if(g){for(let i=0;i<=6;i++)g.addColorStop(i/6,`hsl(${i*60},70%,52%)`);skinAnim=true;return g}return '#7a4fc0'}
  if(sk.color==='void'){const g=cx.createRadialGradient(cxp,cyp,R*.1,cxp,cyp,R);g.addColorStop(0,'#000');g.addColorStop(.7+.1*Math.sin(t*2),'#2a0a4a');g.addColorStop(1,'#8a3cff');skinAnim=true;return g}
  if(sk.color==='gold'||sk.color==='silver'){const g=cx.createLinearGradient(cxp-R,cyp-R,cxp+R,cyp+R);const c=SKIN_COL[sk.color];g.addColorStop(0,'#fff6d8');g.addColorStop(.35,c);g.addColorStop(1,'#2a2418');return g}
  return SKIN_COL[sk.color]||'#3f7fbf'}
function skinAura(sk,cxp,cyp,R,t,col){const a=sk.aura;if(!a||a==='none')return;skinAnim=true;cx.save();
  if(a==='glow'){const g=cx.createRadialGradient(cxp,cyp,R*.8,cxp,cyp,R*1.7);g.addColorStop(0,'rgba(255,230,150,'+(.35+.15*Math.sin(t*3))+')');g.addColorStop(1,'rgba(255,230,150,0)');cx.fillStyle=g;cx.beginPath();cx.arc(cxp,cyp,R*1.7,0,7);cx.fill()}
  else if(a==='sparks'){for(let i=0;i<7;i++){const an=t*1.6+i*0.9,r=R*(1.15+.18*Math.sin(t*3+i)),x=cxp+Math.cos(an)*r,y=cyp+Math.sin(an)*r;cx.fillStyle=`rgba(255,${190+i*8},90,${.5+.5*Math.sin(t*5+i)})`;cx.beginPath();cx.arc(x,y,Math.max(1,R*.07),0,7);cx.fill()}}
  else if(a==='smoke'){for(let i=0;i<5;i++){const k=((t*.35+i/5)%1),x=cxp+Math.sin(i*2.1+t)*R*.6,y=cyp+R*.6-k*R*2.1;cx.fillStyle=`rgba(120,115,130,${.28*(1-k)})`;cx.beginPath();cx.arc(x,y,R*(.35+k*.4),0,7);cx.fill()}}
  else if(a==='storm'){if(Math.sin(t*9)>.2){cx.strokeStyle='rgba(170,200,255,.85)';cx.lineWidth=Math.max(1,R*.06);for(let i=0;i<2;i++){const an=(Math.floor(t*6)+i*3)*1.7;cx.beginPath();let x=cxp+Math.cos(an)*R*1.05,y=cyp+Math.sin(an)*R*1.05;cx.moveTo(x,y);for(let j=0;j<3;j++){x+=Math.cos(an)*R*.18+(Math.random()-.5)*R*.25;y+=Math.sin(an)*R*.18+(Math.random()-.5)*R*.25;cx.lineTo(x,y)}cx.stroke()}}
    const g=cx.createRadialGradient(cxp,cyp,R,cxp,cyp,R*1.5);g.addColorStop(0,'rgba(120,160,255,.25)');g.addColorStop(1,'rgba(120,160,255,0)');cx.fillStyle=g;cx.beginPath();cx.arc(cxp,cyp,R*1.5,0,7);cx.fill()}
  else if(a==='halo'){cx.strokeStyle=`rgba(255,225,140,${.7+.3*Math.sin(t*2)})`;cx.lineWidth=Math.max(1.5,R*.09);cx.beginPath();cx.ellipse(cxp,cyp-R*1.15,R*.6,R*.18,0,0,7);cx.stroke()}
  cx.restore()}
function skinFrame(sk,cxp,cyp,R,t,col){const f=sk.frame||'plain',lw=Math.max(2,R*.16);cx.save();
  if(f==='double'){cx.strokeStyle='#e9e4f0';cx.lineWidth=lw*.5;cx.beginPath();cx.arc(cxp,cyp,R*1.12,0,7);cx.stroke()}
  else if(f==='thorns'){cx.fillStyle='#3a2a2a';for(let i=0;i<10;i++){const a=i/10*6.283;cx.beginPath();cx.moveTo(cxp+Math.cos(a-.17)*R,cyp+Math.sin(a-.17)*R);cx.lineTo(cxp+Math.cos(a)*R*1.3,cyp+Math.sin(a)*R*1.3);cx.lineTo(cxp+Math.cos(a+.17)*R,cyp+Math.sin(a+.17)*R);cx.fill()}}
  else if(f==='runes'){skinAnim=true;cx.fillStyle='rgba(150,220,255,.9)';cx.font=`${Math.max(7,R*.32)|0}px serif`;cx.textAlign='center';cx.textBaseline='middle';const r='ᚠᚢᚦᚨᚱᚲᚷᚹᚺᚾ';
    for(let i=0;i<10;i++){const a=i/10*6.283+t*.5;cx.save();cx.translate(cxp+Math.cos(a)*R*1.2,cyp+Math.sin(a)*R*1.2);cx.rotate(a+1.57);cx.fillText(r[i],0,0);cx.restore()}}
  else if(f==='crown'){cx.fillStyle='#e0b040';cx.strokeStyle='#6a4a10';cx.lineWidth=1;cx.beginPath();const y0=cyp-R*.82,w=R*.9;cx.moveTo(cxp-w/2,y0);
    for(let i=0;i<=4;i++){const x=cxp-w/2+i*w/4;cx.lineTo(x,y0-(i%2?R*.18:R*.42))}cx.lineTo(cxp+w/2,y0);cx.closePath();cx.fill();cx.stroke()}
  else if(f==='flame'){skinAnim=true;for(let i=0;i<14;i++){const a=i/14*6.283,h=R*(.22+.14*Math.sin(t*8+i*1.7));cx.fillStyle=i%2?'rgba(255,150,40,.85)':'rgba(255,220,90,.85)';
    cx.beginPath();cx.moveTo(cxp+Math.cos(a-.2)*R,cyp+Math.sin(a-.2)*R);cx.quadraticCurveTo(cxp+Math.cos(a)*(R+h*1.4),cyp+Math.sin(a)*(R+h*1.4),cxp+Math.cos(a+.2)*R,cyp+Math.sin(a+.2)*R);cx.fill()}}
  cx.restore()}
function tokDraw(e,px,py,s,now,alpha){
  cx.save();cx.globalAlpha=alpha;const cxp=px+s/2,cyp=py+s/2,R=s*.42,down=e.state==='повержен'||(e.hp!==undefined&&e.hp!==null&&e.hp<=0);
  const sk=e.skin,t=performance.now()/1000;
  if(sk&&!down)skinAura(sk,cxp,cyp,R,t);
  if(now){cx.fillStyle='rgba(217,178,95,.35)';cx.beginPath();cx.arc(cxp,cyp,R*1.35,0,7);cx.fill()}
  cx.fillStyle='rgba(0,0,0,.45)';cx.beginPath();cx.arc(cxp+s*.05,cyp+s*.07,R,0,7);cx.fill();
  cx.fillStyle=down?'#444':sk?skinFill(sk,cxp,cyp,R,t):sideColor(e);cx.beginPath();cx.arc(cxp,cyp,R,0,7);cx.fill();
  cx.lineWidth=Math.max(2,s*.07);cx.strokeStyle=now?'#f3d68c':e.key===myKey()?'#e9e4f0':'rgba(0,0,0,.6)';cx.stroke();
  if(sk&&!down)skinFrame(sk,cxp,cyp,R,t);
  cx.fillStyle='#fff';cx.textAlign='center';cx.textBaseline='middle';
  const face=sk&&sk.face&&sk.face!=='initials'?sk.face:e.icon;
  const fig=face&&tokImg(String(face).toLowerCase());
  if(fig){cx.save();cx.beginPath();cx.arc(cxp,cyp,R*.92,0,7);cx.fillStyle='rgba(15,12,20,.55)';cx.fill();cx.clip();
    const k=R*2.55;cx.drawImage(fig,cxp-k/2,cyp-k*.56,k,k);cx.restore()}
  else if(e.icon&&!(sk&&sk.face==='initials')){cx.font=`${R*1.05|0}px "Segoe UI Emoji",sans-serif`;cx.fillText(e.icon,cxp,cyp+1)}
  else{const ini=e.name.split(/\s+/).map(w=>w[0]).join('').slice(0,2)+(/\d+$/.test(e.name)?e.name.match(/\d+$/)[0]:'');cx.font=`700 ${R*(ini.length>2?.62:.8)|0}px sans-serif`;cx.fillText(ini,cxp,cyp+1)}
  if(down){cx.strokeStyle='#e07a7a';cx.lineWidth=s*.08;cx.beginPath();cx.moveTo(cxp-R*.6,cyp-R*.6);cx.lineTo(cxp+R*.6,cyp+R*.6);cx.moveTo(cxp+R*.6,cyp-R*.6);cx.lineTo(cxp-R*.6,cyp+R*.6);cx.stroke()}
  if(e.max){const w=s*.8,f=Math.max(0,Math.min(1,e.hp/e.max));cx.fillStyle='rgba(0,0,0,.7)';cx.fillRect(px+s*.1,py+s*.9,w,s*.09);cx.fillStyle=f>.5?'#6fc38a':f>.25?'#d9b25f':'#e07a7a';cx.fillRect(px+s*.1,py+s*.9,w*f,s*.09)}
  else if(e.state&&e.state!=='невредим'&&!down){cx.fillStyle={'задет':'#d9b25f','ранен':'#e0a060','тяжело ранен':'#e07a7a','еле стоит':'#c03030'}[e.state]||'#999';cx.beginPath();cx.arc(px+s*.85,py+s*.15,s*.1,0,7);cx.fill()}
  const cs=Object.keys(e.cond||{});if(cs.length){cx.fillStyle='#b9a8ff';cs.slice(0,3).forEach((c,i)=>{cx.beginPath();cx.arc(px+s*(.15+i*.14),py+s*.12,s*.06,0,7);cx.fill()})}
  if(sk&&sk.emblem&&s>=18){cx.fillStyle='rgba(14,10,20,.85)';cx.beginPath();cx.arc(cxp+R*.78,cyp+R*.62,R*.34,0,7);cx.fill();cx.strokeStyle='#d9a632';cx.lineWidth=1;cx.stroke();
    cx.font=`${R*.42|0}px "Segoe UI Emoji",sans-serif`;cx.fillStyle='#fff';cx.textAlign='center';cx.textBaseline='middle';cx.fillText(sk.emblem,cxp+R*.78,cyp+R*.64)}
  cx.restore()}
// превью для окна «Моя фишка» (рисует той же функцией на чужом холсте)
window.skinPreview=function(canvas,e){const old=cx;cx=canvas.getContext('2d');cx.clearRect(0,0,canvas.width,canvas.height);
  try{tokDraw({...e,key:'preview'},canvas.width*.15,canvas.height*.15,canvas.width*.7,false,1)}finally{cx=old}};
function cost(a,b){return Math.max(Math.abs(a[0]-b[0]),Math.abs(a[1]-b[1]))}
function pathDraw(a,b,e){const s=view.s,ox=view.ox,oy=view.oy,d=cost(a,b)*CELL_M,over=e&&d>e.speed;
  cx.strokeStyle=over?'#e07a7a':'#f3d68c';cx.lineWidth=3;cx.setLineDash([6,5]);cx.beginPath();cx.moveTo(ox+a[0]*s+s/2,oy+a[1]*s+s/2);cx.lineTo(ox+b[0]*s+s/2,oy+b[1]*s+s/2);cx.stroke();cx.setLineDash([]);
  const label=`${d.toFixed(1).replace('.0','')} м`+(e?` из ${e.speed}`:'');cx.font='700 13px sans-serif';const w=cx.measureText(label).width+10,lx=ox+b[0]*s+s/2,ly=oy+b[1]*s-8;
  cx.fillStyle='rgba(14,12,18,.9)';cx.fillRect(lx-w/2,ly-11,w,20);cx.fillStyle=over?'#e07a7a':'#f3d68c';cx.textAlign='center';cx.textBaseline='middle';cx.fillText(label,lx,ly)}
function markDraw(m,who,ghost){const s=view.s,ox=view.ox,oy=view.oy,cxp=ox+m.x*s+s/2,cyp=oy+m.y*s+s/2;cx.save();
  cx.strokeStyle=ghost?'rgba(243,214,140,.7)':'#f3a14c';cx.fillStyle=ghost?'rgba(243,214,140,.12)':'rgba(243,161,76,.18)';cx.lineWidth=2;
  if(m.kind==='circle'){cx.beginPath();cx.arc(cxp,cyp,(m.r+.5)*s,0,7);cx.fill();cx.stroke()}
  else{cx.beginPath();cx.arc(cxp,cyp,s*.48,0,7);cx.stroke();cx.beginPath();cx.moveTo(cxp-s*.6,cyp);cx.lineTo(cxp+s*.6,cyp);cx.moveTo(cxp,cyp-s*.6);cx.lineTo(cxp,cyp+s*.6);cx.stroke()}
  if(who&&!ghost){cx.font='600 11px sans-serif';cx.fillStyle='#f3a14c';cx.textAlign='center';cx.fillText(who.split(' (')[0],cxp,cyp-(m.kind==='circle'?(m.r+.5)*s:s*.6)-6)}cx.restore()}

// ---------- мышь ----------
function cellAt(ev){const r=wrap.getBoundingClientRect();const x=Math.floor((ev.clientX-r.left-view.ox)/view.s),y=Math.floor((ev.clientY-r.top-view.oy)/view.s);
  return B&&x>=0&&y>=0&&x<B.w&&y<B.h?[x,y]:null}
function entAt(c){return c&&B.ents.find(e=>e.pos&&e.pos[0]===c[0]&&e.pos[1]===c[1]&&e.state!=='повержен')||c&&B.ents.find(e=>e.pos&&e.pos[0]===c[0]&&e.pos[1]===c[1])}
function down(ev){if(!B||!B.on)return;if(ev.target.closest&&ev.target.closest('#usepop'))return;const c=cellAt(ev);
  if(ev.button!==0||!c){drag={kind:'pan',mx:ev.clientX,my:ev.clientY,ox:view.ox,oy:view.oy};wrap.style.cursor='grabbing';return}
  if(tool==='ruler'){drag={kind:'ruler',sx:c[0],sy:c[1],cx:c[0],cy:c[1]};return}
  if(tool==='circle'||tool==='point'){api('mark',{kind:tool,x:c[0],y:c[1],r:tool==='circle'?markR:0}).catch(()=>{});return}
  const e=entAt(c);if(e){closeUse();select(e.key);
    if(e.key===myKey()&&inCombat()&&S&&S.phase==='collect'){drag={kind:'plan',key:e.key,cx:c[0],cy:c[1]};return}
    if(canMove(e)){drag={kind:'tok',key:e.key,cx:c[0],cy:c[1]};return}}
  const gk=Object.keys(B.plans||{}).find(k=>{const p=B.plans[k];return p.x===c[0]&&p.y===c[1]&&k===myKey()});   // взять «призрака» и перетащить
  if(gk&&S&&S.phase==='collect'){drag={kind:'plan',key:gk,cx:c[0],cy:c[1]};return}
  const pr=!e&&B.props.find(q=>q.x===c[0]&&q.y===c[1]&&USE[q.t]);
  if(pr&&!(B.fog&&B.vis&&B.vis[c[1]*B.w+c[0]]!=='1')){openUse(pr,ev);return}
  closeUse();
  drag={kind:'pan',mx:ev.clientX,my:ev.clientY,ox:view.ox,oy:view.oy};wrap.style.cursor='grabbing'}
function move(ev){if(!open)return;
  if(drag&&drag.kind==='pan'){view.ox=drag.ox+ev.clientX-drag.mx;view.oy=drag.oy+ev.clientY-drag.my;draw();return}
  const c=cellAt(ev);if(drag&&c){drag.cx=c[0];drag.cy=c[1]}
  if(ev.target===cv||drag){const changed=!hover||!c||hover[0]!==c[0]||hover[1]!==c[1];hover=c;if(changed)showTip(ev,c);else moveTip(ev);draw()}}
function up(ev){if(!drag)return;const d=drag;drag=null;wrap.style.cursor='grab';
  if(d.kind==='plan'){const e=B.ents.find(x=>x.key===d.key);const back=e&&e.pos&&e.pos[0]===d.cx&&e.pos[1]===d.cy;
    api('plan',back?{key:d.key,clear:1}:{key:d.key,x:d.cx,y:d.cy,dis:ev.shiftKey?1:0}).then(j=>{if(j.plan&&j.plan.oa&&j.plan.oa.length)toast('⚠ Уходите из ближнего боя — '+j.plan.oa.map(o=>o.n).join(', ')+' ударит вдогонку. Shift при отпускании — «Отход» (тратит действие)')}).catch(()=>{});draw();return}
  if(d.kind==='tok'){const e=B.ents.find(x=>x.key===d.key);if(e&&(e.pos[0]!==d.cx||e.pos[1]!==d.cy)){const old=e.pos;e.pos=[d.cx,d.cy];draw();
      api('tok',{key:d.key,x:d.cx,y:d.cy}).catch(()=>{e.pos=old;draw()})}}
  draw()}
function showTip(ev,c){if(!c){tip.style.display='none';return}
  if(B.fog&&B.vis&&B.vis[c[1]*B.w+c[0]]!=='1'&&!(B.seen&&B.seen[c[1]*B.w+c[0]]==='1')){tip.textContent=cellName(c[0],c[1])+' · не разведано';tip.style.display='block';moveTip(ev);return}
  const t=B.tiles[c[1]*B.w+c[0]],p=B.props.find(q=>q.x===c[0]&&q.y===c[1]),e=entAt(c);
  let s=cellName(c[0],c[1])+' · '+((TILE[t]||['', '?'])[1]);if(p)s+='\n'+PROP[p.t];
  if(p&&USE[p.t])s+=(USE[p.t]==='lock'?' · '+LOCKN[p.lock||0]:'')+({jammed:' · замок заклинило',open:' · открыт',broken:' · взломан',searched:' · обыскан'}[p.st]||' · кликните, стоя рядом');
  if(e){s+='\n'+e.name+(e.max?` · HP ${e.hp}/${e.max} · КД ${e.ac}`:e.state?' · '+e.state:'')+` · скорость ${e.speed} м`;const cs=Object.entries(e.cond||{});if(cs.length)s+='\n'+cs.map(([k,v])=>k+(v?` (${v})`:'')).join(', ')}
  tip.textContent=s;tip.style.display='block';moveTip(ev)}
function moveTip(ev){const r=wrap.getBoundingClientRect();tip.style.left=Math.min(r.width-270,ev.clientX-r.left+16)+'px';tip.style.top=(ev.clientY-r.top+16)+'px'}

// ---------- боковая панель ----------
let selected=null;
function select(k){selected=k;side();draw()}
function side(){if(!info||!B)return;info.innerHTML='';
  const ents=[...B.ents];const ord=B.order||[];ents.sort((a,b)=>(ord.indexOf(a.key)+1||99)-(ord.indexOf(b.key)+1||99));
  const add=(title,list)=>{if(!list.length)return;const h=document.createElement('h4');h.textContent=title;info.appendChild(h);
    list.forEach(e=>{const d=document.createElement('div');const down=e.state==='повержен'||(e.max&&e.hp<=0);d.className='ent'+(e.key===B.now?' now':'')+(down?' dead':'');
      d.innerHTML='<span class="dot"></span><span class="nm"></span><span class="st"></span>';d.querySelector('.dot').style.background=sideColor(e);
      const isFig=e.icon&&TOKENS.has(String(e.icon).toLowerCase());
      d.querySelector('.nm').textContent=(e.icon&&!isFig?e.icon+' ':'')+e.name;
      if(isFig){const im=document.createElement('img');im.src='/static/assets/tokens/'+String(e.icon).toLowerCase()+'.png';im.style.cssText='width:22px;height:22px;margin:-4px -2px -4px -4px;flex:none';d.insertBefore(im,d.querySelector('.nm'))}d.querySelector('.st').textContent=e.max?`${e.hp}/${e.max}`:(e.state||'');
      d.title=Object.keys(e.cond||{}).join(', ');d.onclick=()=>{select(e.key);if(e.pos){const r=wrap.getBoundingClientRect();view.ox=r.width/2-(e.pos[0]+.5)*view.s;view.oy=r.height/2-(e.pos[1]+.5)*view.s;draw()}};info.appendChild(d)})};
  if(ord.length)add('Очередь хода',ents.filter(e=>ord.includes(e.key)));
  add('Отряд',ents.filter(e=>!ord.includes(e.key)&&e.side==='us'));add('Противники',ents.filter(e=>!ord.includes(e.key)&&e.side!=='us'));
  if(S&&S.is_host)hostTools()}
function hostTools(){const h=document.createElement('div');h.id='bhost';h.innerHTML=`<h4>Хост</h4>
 <div class="row"><select id="bbio">${BIOMES.map(b=>`<option value="${b[0]}">${b[1]}</option>`).join('')}</select>
 <select id="bsize"><option value="20x12">малое</option><option value="24x16" selected>среднее</option><option value="32x20">большое</option></select></div>
 <div class="row"><button id="bnew" style="flex:1">${B&&B.on?'Новое поле':'Создать поле'}</button>${B&&B.on?'<button id="bclr" title="Убрать врагов и временных союзников, поле оставить">🧹 Фишки</button><button id="boff">Убрать</button>':''}</div>
 ${B&&B.on?`<div class="row"><button id="binit" style="flex:1">🎲 Инициатива</button><button id="bnext" style="flex:1">След. ▶</button></div>`:''}
 <div class="muted" style="font-size:11px;color:var(--dim)">Врагов, их HP и КД ставит мастер — хосту, как игроку, их цифры не показываются.</div>`;
  info.appendChild(h);
  const run=cmd=>api('engine',{cmd}).then(r=>{if(r.out&&r.out.length)toast(r.out.join(' · ').slice(0,200))}).catch(()=>{});
  $('bnew').onclick=()=>{const b=$('bbio').value;if(B&&B.on&&!confirm('Создать новое поле? Фишки встанут в зоны заново.'))return;run(`board ${b||''} ${$('bsize').value}`.replace('board  ','board '))};
  if($('bclr'))$('bclr').onclick=()=>{if(confirm('Убрать с поля всех, кроме героев отряда?'))run('board clear')};
  if($('boff'))$('boff').onclick=()=>{if(confirm('Убрать поле боя?'))run('board off')};
  if($('binit')){$('binit').onclick=()=>run('init');$('bnext').onclick=()=>run('next')}}

// ---------- вход ----------
function hostBattle(){const hb=$('hostbattle');if(hb)hb.style.display=(B&&B.on&&S&&S.is_host)?'flex':'none'}
window.boardIn=function(b){const prev=B;if(b&&b.on&&prev&&prev.id===b.id)diffBoard(b);else{for(const k in prevE)delete prevE[k];if(b&&b.ents)diffBoard(b)}B=b||{on:false};if(prev&&prev.id!==B.id){hover=null;if(tip)tip.style.display='none'}
  const btn=$('boardbtn');if(btn){btn.style.display=(B.on||(S&&S.is_host))?'':'none';btn.classList.toggle('has',!!B.on)}
  if(B.on&&(!prev||!prev.on||prev.id!==B.id)){view.fitted=false;if(autoOpened!==B.id){autoOpened=B.id;toggle(true)}}
  if(B.on&&B.round)$('bround').textContent='раунд '+B.round;else $('bround').textContent='';
  $('btitle').textContent=B.on?'Поле боя · '+((BIOMES.find(x=>x[0]===B.biome)||['',B.biome||''])[1])+(B.fog?' · 🌑 туман войны':''):'Поле боя';
  hostBattle();if(open){if(!view.fitted)fit();side();draw()}};
build();
$('hbopen').onclick=()=>toggle(true);
$('hbend').onclick=()=>{if(confirm('Закончить бой и убрать поле у всех?'))api('engine',{cmd:'board off'}).then(()=>toast('Бой закончен')).catch(()=>{})};
window.addEventListener('keydown',e=>{if(e.key==='Escape'&&open&&!document.activeElement.matches('input,textarea'))toggle(false)});
})();
(function(){const st=document.createElement('style');st.textContent=`
#usepop{position:absolute;z-index:20;min-width:210px;max-width:250px;background:rgba(20,15,30,.96);border:1px solid rgba(217,166,50,.5);border-radius:10px;padding:9px 10px;box-shadow:0 10px 30px rgba(0,0,0,.6);display:flex;flex-direction:column;gap:6px;font-size:13px}
#usepop b{color:#f1e0b0;font-family:Georgia,serif}#usepop .us{color:#b9adc9;font-size:12px}#usepop .us:empty{display:none}
#usepop .ub{display:flex;flex-direction:column;gap:5px}#usepop button{text-align:left;padding:7px 9px;border-radius:7px;border:1px solid rgba(255,255,255,.12);background:#2b2140;color:#eee;cursor:pointer}
#usepop button:hover{background:#3a2c58;border-color:rgba(217,166,50,.6)}
#lockpick{position:fixed;inset:0;z-index:9000;background:rgba(5,3,10,.72);display:flex;align-items:center;justify-content:center;backdrop-filter:blur(2px)}
#lockpick .lpbox{background:#140f1e;border:1px solid rgba(217,166,50,.5);border-radius:14px;padding:12px 16px 14px;display:flex;flex-direction:column;align-items:center;gap:8px;box-shadow:0 20px 60px rgba(0,0,0,.7)}
#lockpick .lph{display:flex;gap:10px;align-items:center;width:100%;color:#f1e0b0;font-family:Georgia,serif}#lockpick .lph span{color:#a99cbc;font-size:12px;flex:1}
#lockpick .lpx{background:none;border:none;color:#aaa;font-size:16px;cursor:pointer}#lockpick canvas{cursor:pointer}
#lockpick .lpt{color:#d8cfe6;font-size:13px}#lockpick .lpp{color:#d9a632;font-size:15px;letter-spacing:2px}
#lockpick.ok .lpt{color:#ffd76a;font-weight:700}#lockpick.bad .lpt{color:#ff6b5e;font-weight:700}`;document.head.appendChild(st)})();
