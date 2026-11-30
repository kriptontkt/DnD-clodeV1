// Катящийся d20: когда в чате открывается строка 🎲 с d20, у всех на экране крутится кубик
// и выпадает число из броска мастера. 20 — золото, 1 — кровь. Использует diceCh(), msgFx(), tone(), PREF из index.html.
(function(){
'use strict';
const css=document.createElement('style');css.textContent=`
#d20fx{position:fixed;left:50%;top:26%;transform:translate(-50%,-50%);z-index:9999;pointer-events:none;display:flex;flex-direction:column;align-items:center;gap:6px}
#d20fx .die{width:118px;height:118px;filter:drop-shadow(0 10px 22px rgba(0,0,0,.7))}
#d20fx .lbl{font:600 15px Georgia,serif;color:#f1e6cc;background:rgba(14,10,22,.88);border:1px solid rgba(217,166,50,.45);border-radius:10px;padding:5px 12px;text-shadow:0 2px 6px #000;max-width:70vw;text-align:center;opacity:0;transition:opacity .25s}
#d20fx.show .lbl{opacity:1}
#d20fx .die polygon{transition:fill .25s}
@keyframes d20spin{0%{transform:rotate(0) scale(.3)}60%{transform:rotate(620deg) scale(1.08)}80%{transform:rotate(700deg) scale(.96)}100%{transform:rotate(720deg) scale(1)}}
@keyframes d20out{to{opacity:0;transform:translateY(-14px) scale(.9)}}
#d20fx .die.spin{animation:d20spin .9s cubic-bezier(.2,.7,.2,1)}
#d20fx.out{animation:d20out .5s forwards}
body.boardon #d20fx{left:calc((100% - var(--chatw,400px)) / 2)}`;
document.head.appendChild(css);

// икосаэдр в проекции: шестиугольник с треугольными гранями
const SVG=`<svg class="die" viewBox="0 0 100 100"><g>
<polygon class="f0" points="50,4 91,27 91,73 50,96 9,73 9,27"/>
<polygon class="f1" points="50,22 76,64 24,64" />
<polygon class="f2" points="50,4 91,27 50,22"/><polygon class="f2" points="50,4 9,27 50,22"/>
<polygon class="f3" points="91,27 91,73 76,64"/><polygon class="f3" points="9,27 9,73 24,64"/>
<polygon class="f2" points="50,96 76,64 91,73"/><polygon class="f2" points="50,96 24,64 9,73"/>
<polygon class="f3" points="50,22 91,27 76,64"/><polygon class="f3" points="50,22 9,27 24,64"/>
<polygon class="f3" points="24,64 76,64 50,96"/>
<text x="50" y="53" text-anchor="middle" dominant-baseline="middle" font-family="Georgia,serif" font-weight="900" font-size="22">?</text></g></svg>`;
const PAL={norm:['#3b2f55','#5b4a86','#46396a','#33284c','#f3e9ff'],crit:['#6b4a10','#d9a632','#a8791d','#7c5714','#fff7d6'],fum:['#4a0d12','#8e1c24','#6d151c','#4d0f15','#ffd9d9']};
function paint(box,kind){const p=PAL[kind];box.querySelectorAll('.f0').forEach(x=>x.setAttribute('fill',p[0]));box.querySelectorAll('.f1').forEach(x=>x.setAttribute('fill',p[1]));
  box.querySelectorAll('.f2').forEach(x=>x.setAttribute('fill',p[2]));box.querySelectorAll('.f3').forEach(x=>x.setAttribute('fill',p[3]));
  box.querySelectorAll('polygon').forEach(x=>{x.setAttribute('stroke','rgba(0,0,0,.35)');x.setAttribute('stroke-width','1')});box.querySelector('text').setAttribute('fill',p[4])}

const queue=[];let busy=false;
function next(){if(busy||!queue.length)return;busy=true;const it=queue.shift();
  let box=document.getElementById('d20fx');if(box)box.remove();
  box=document.createElement('div');box.id='d20fx';box.innerHTML=SVG+'<div class="lbl"></div>';document.body.appendChild(box);
  paint(box,'norm');const tx=box.querySelector('text'),die=box.querySelector('.die');box.querySelector('.lbl').textContent=it.label;
  die.classList.add('spin');let k=0;
  const roll=setInterval(()=>{tx.textContent=String(1+Math.floor(Math.random()*20));if(++k%3===0)try{tone(300+Math.random()*300,.03,'square',.02)}catch(e){}},70);
  setTimeout(()=>{clearInterval(roll);tx.textContent=String(it.n);paint(box,it.n===20?'crit':it.n===1?'fum':'norm');box.classList.add('show');
    try{if(it.n===20){tone(880,.2,'triangle',.08);tone(1320,.35,'triangle',.07,.1)}else if(it.n===1)tone(150,.4,'sawtooth',.06);else tone(520,.08,'sine',.05)}catch(e){}},900);
  setTimeout(()=>box.classList.add('out'),it.n===20||it.n===1?2300:1700);
  setTimeout(()=>{box.remove();busy=false;next()},it.n===20||it.n===1?2800:2200)}

function rollText(t){
  try{if(typeof PREF!=='undefined'&&PREF.fx===false)return}catch(e){}
  if(new URLSearchParams(location.search).get('board')==='1')return;
  const lines=String(t||'').split('\n').filter(l=>/🎲/.test(l)&&/d20:/.test(l)).slice(0,4);
  const heroes=(()=>{try{return (lastParty&&lastParty.members||[]).map(m=>String(m.name||'').split(' ')[0].toLowerCase()).filter(Boolean)}catch(e){return []}})();
  for(const l of lines){const n=diceCh(l);if(!n||n<1||n>20)continue;
    if(typeof PREF!=='undefined'&&PREF.dice===false)continue;
    const actor=l.replace(/^[^🎲]*🎲\s*/,'').split(/[→,:]/)[0].trim().toLowerCase();
    if(n!==20&&n!==1&&heroes.length&&!heroes.some(h=>actor.startsWith(h)))continue;   // броски врагов — строкой, без анимации
    let label=l.replace(/^[^🎲]*🎲\s*/,'').split(/:\s*d20/)[0].trim();if(label.length>60)label=label.slice(0,58)+'…';
    queue.push({n,label})}
  if(queue.length>6)queue.splice(0,queue.length-6);next()}
window.d20Roll=rollText;

// подключение: всё, что идёт через эффекты сообщений (обычный ответ, абзацы режима чтеца, отложенные итоги)
const orig=window.msgFx;
if(typeof orig==='function')window.msgFx=function(t){rollText(t);return orig.apply(this,arguments)};
})();
