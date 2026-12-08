// «🎨 Моя фишка»: облик фишки героя. Открывается уровнем и ачивками (каталог — dndapp/skins.py).
// Рисует превью функцией skinPreview из board.js. Использует api(), toast(), S из index.html.
(function(){
'use strict';
const CAT=[['color','Цвет'],['frame','Рамка'],['aura','Аура'],['face','Лицо'],['emblem','Эмблема за ачивку']];
const css=document.createElement('style');css.textContent=`
#skinbtn{position:relative}#skinbtn.new::after{content:'';position:absolute;top:4px;right:4px;width:9px;height:9px;border-radius:50%;background:#ff5a4f;box-shadow:0 0 6px #ff5a4f}
#skinm{position:fixed;inset:0;z-index:8000;background:rgba(5,3,10,.7);display:flex;align-items:center;justify-content:center}
#skinm .box{width:min(860px,94vw);max-height:90vh;overflow:auto;background:#140f1e;border:1px solid rgba(217,166,50,.5);border-radius:14px;padding:14px 18px;display:grid;grid-template-columns:220px 1fr;gap:16px;color:#e9e4f0}
#skinm .left{display:flex;flex-direction:column;align-items:center;gap:8px;position:sticky;top:0}
#skinm h3{margin:0;font-family:Georgia,serif;color:#f1e0b0}#skinm .lv{color:#b9adc9;font-size:13px;text-align:center}
#skinm .cat{margin-bottom:10px}#skinm .cat b{display:block;color:#d9a632;font-size:13px;margin:4px 0 6px;letter-spacing:.5px}
#skinm .tiles{display:flex;flex-wrap:wrap;gap:7px}
#skinm .t{width:74px;border:1px solid rgba(255,255,255,.12);border-radius:9px;background:#21182f;padding:5px 3px 4px;display:flex;flex-direction:column;align-items:center;gap:2px;cursor:pointer;font-size:11px;text-align:center;line-height:1.15}
#skinm .t canvas{width:54px;height:54px}#skinm .t.on{border-color:#d9a632;box-shadow:0 0 0 1px #d9a632 inset;background:#2e2240}
#skinm .t.lock{opacity:.45;cursor:not-allowed;filter:grayscale(.8)}#skinm .t .rq{color:#ff9a8a;font-size:10px}
#skinm .t .emo{font-size:30px;height:54px;display:flex;align-items:center}
#skinm .act{display:flex;gap:8px}#skinm button.pr{background:#d9a632;color:#1a1208;border:none;border-radius:8px;padding:8px 14px;font-weight:700;cursor:pointer}
#skinm button.sc{background:#2b2140;color:#eee;border:1px solid rgba(255,255,255,.15);border-radius:8px;padding:8px 12px;cursor:pointer}`;
document.head.appendChild(css);

let data=null,pick=null,raf=0,tiles=[],fr=0;
const reqText=r=>!r?'':r.lvl?`🔒 ур. ${r.lvl}`:r.ach?`🔒 ачивок: ${r.ach}`:'🔒';
function ent(sk){return {name:data.hero,side:'us',hero:true,skin:sk,cond:{}}}
function mini(c,sk){if(window.skinPreview)skinPreview(c,ent(sk))}

function render(){
  const m=document.getElementById('skinm');const right=m.querySelector('.right');right.innerHTML='';tiles=[];
  m.querySelector('.lv').textContent=`${data.hero} · уровень ${data.level} · ачивок: ${data.ach}`;
  for(const [cat,title] of CAT){const box=document.createElement('div');box.className='cat';const b=document.createElement('b');b.textContent=title;box.appendChild(b);
    const tl=document.createElement('div');tl.className='tiles';
    for(const o of data.cats[cat]||[]){const t=document.createElement('div');t.className='t'+(pick[cat]===o.id?' on':'')+(o.open?'':' lock');
      if(cat==='emblem'){const d=document.createElement('div');d.className='emo';d.textContent=o.id||'—';t.appendChild(d)}
      else{const c=document.createElement('canvas');c.width=c.height=108;t.appendChild(c);
        const sk={...pick,[cat]:o.id};if(cat!=='aura')sk.aura='none';mini(c,sk);tiles.push([c,sk])}
      const n=document.createElement('div');n.textContent=o.n;t.appendChild(n);
      if(!o.open){const r=document.createElement('div');r.className='rq';r.textContent=reqText(o.req);t.appendChild(r);t.title='Откроется: '+reqText(o.req).replace('🔒 ','')}
      else t.onclick=()=>{pick[cat]=o.id;render()};
      tl.appendChild(t)}
    box.appendChild(tl);right.appendChild(box)}
  if(data.cats.emblem.length<2){const p=document.createElement('div');p.style.cssText='color:#8f849e;font-size:12px;margin-top:-6px';p.textContent='Эмблемы — значки ваших ачивок. Мастер выдаёт их за смешное и эпичное.';right.appendChild(p)}}

function loop(){const c=document.querySelector('#skinm .big');if(!c){raf=0;return}mini(c,pick);
  if(++fr%4===0)tiles.forEach(([cv,sk])=>mini(cv,sk));   // анимация рамок/аур и догрузка картинок лиц
  raf=requestAnimationFrame(loop)}

async function open(){
  try{data=await api('skin')}catch(e){return}
  if(!data.hero){toast('Твоего героя ещё нет на листе отряда — мастер добавит его по анкете');return}
  pick={...data.skin};
  const m=document.createElement('div');m.id='skinm';m.innerHTML=`<div class="box"><div class="left"><h3>🎨 Моя фишка</h3>
    <canvas class="big" width="200" height="200"></canvas><div class="lv"></div>
    <div class="lv" style="font-size:12px">Новое открывается с уровнем и за ачивки мастера</div>
    <div class="act"><button class="pr">Сохранить</button><button class="sc">Закрыть</button></div></div><div class="right"></div></div>`;
  document.body.appendChild(m);m.onclick=e=>{if(e.target===m)close()};
  m.querySelector('.sc').onclick=close;
  m.querySelector('.pr').onclick=async()=>{try{const j=await api('skin',{set:pick});data.skin=j.skin;toast('Фишка обновлена — её видят все');close()}catch(e){}};
  render();if(!raf)raf=requestAnimationFrame(loop);
  markSeen()}
function close(){const m=document.getElementById('skinm');if(m)m.remove()}

// кнопка в шапке, рядом с анкетой
const hb=document.createElement('button');hb.id='skinbtn';hb.className='hb';hb.textContent='🎨';hb.title='Моя фишка: цвет, рамка, аура';hb.onclick=open;
const anchor=document.getElementById('anketabtn')||document.getElementById('hosttoggle');if(anchor)anchor.parentNode.insertBefore(hb,anchor);

// новое открылось — красная точка и всплывашка
const unlocked=d=>Object.entries(d.cats).flatMap(([c,l])=>l.filter(o=>o.open&&o.id&&(o.req||c==='emblem')).map(o=>c+':'+o.id));
const seenKey=()=>'dnd_skinseen_'+((window.S&&S.campaign)||'')+'_'+(data&&data.hero||'');
function markSeen(){if(!data)return;try{localStorage.setItem(seenKey(),JSON.stringify(unlocked(data)))}catch(e){}hb.classList.remove('new')}
async function check(){
  if(new URLSearchParams(location.search).get('board')==='1')return;
  let d;try{d=await api('skin')}catch(e){return}data=d;
  const now=unlocked(d);let seen=null;try{seen=JSON.parse(localStorage.getItem(seenKey())||'null')}catch(e){}
  if(!Array.isArray(seen)){try{localStorage.setItem(seenKey(),JSON.stringify(now))}catch(e){}return}
  const fresh=now.filter(x=>!seen.includes(x));if(!fresh.length)return;
  hb.classList.add('new');
  const names=fresh.map(x=>{const [c,id]=x.split(':');const o=(d.cats[c]||[]).find(o=>o.id===id);return o?o.n:id});
  try{toast('🎨 Открыто для фишки: '+names.slice(0,4).join(', ')+(names.length>4?'…':'')+' — нажми 🎨')}catch(e){}
  try{tone(660,.12,'triangle',.05);tone(990,.2,'triangle',.05,.12)}catch(e){}}
setTimeout(check,5000);
const orig=window.msgFx;
if(typeof orig==='function')window.msgFx=function(){setTimeout(check,4000);return orig.apply(this,arguments)};
})();
