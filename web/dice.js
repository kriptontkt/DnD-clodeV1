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
body.boardon #d20fx{left:calc((100% - var(--chatw,400px)) / 2)}
#d20fx.ask{pointer-events:auto;top:40%;background:radial-gradient(circle,rgba(14,10,22,.92) 40%,rgba(14,10,22,0) 72%);padding:40px 60px}
#d20fx.ask .title{font:700 18px Georgia,serif;color:#f1e6cc;text-shadow:0 2px 8px #000;text-align:center;max-width:70vw}
#d20fx.ask .die{cursor:pointer;animation:d20pulse 1.2s ease-in-out infinite}
#d20fx.ask .die:hover{filter:drop-shadow(0 0 22px rgba(217,166,50,.9))}
#d20fx .go{font:700 16px Georgia,serif;padding:8px 22px;border-radius:12px;border:1px solid #d9a632;background:linear-gradient(#d9a632,#a8791d);color:#1a1206;cursor:pointer}
#d20fx .hint{font-size:12px;color:#bfb39a}
@keyframes d20pulse{0%,100%{transform:scale(1);filter:drop-shadow(0 0 6px rgba(217,166,50,.4))}50%{transform:scale(1.07);filter:drop-shadow(0 0 20px rgba(217,166,50,.95))}}
body.rollwait #log .msg:last-child .dice,#log .dice.pending{filter:blur(7px);user-select:none}`;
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

const queue=[];let busy=false;let current=null;
function next(){if(busy||!queue.length)return;busy=true;const it=queue.shift();current=it;
  let box=document.getElementById('d20fx');if(box)box.remove();
  box=document.createElement('div');box.id='d20fx';box.innerHTML=SVG+'<div class="lbl"></div>';document.body.appendChild(box);
  paint(box,'norm');const tx=box.querySelector('text'),die=box.querySelector('.die');box.querySelector('.lbl').textContent=it.label;
  if(it.mine){ask(box,die,it,()=>{try{api('roll_show',{k:it.key}).catch(()=>{})}catch(e){}spin(box,tx,die,it)});return}
  spin(box,tx,die,it)}

// Броски других героев: строка размыта и кубик не крутится, пока тот игрок не нажмёт «Бросить»
// (сервер шлёт rollshow). Если игрок не в сети — через минуту открывается само; хост может открыть кликом.
const waiting={};
function shownKeys(){try{return S.rolls_shown||[]}catch(e){return []}}
function wait(it){waiting[it.key]=it;it.timer=setTimeout(()=>release(it.key),60000)}
function release(key){const it=waiting[key];if(!it)return;delete waiting[key];clearTimeout(it.timer);queue.push(it);next()}
window.rollShown=k=>{try{(S.rolls_shown=S.rolls_shown||[]).push(k)}catch(e){}release(k)};
document.addEventListener('click',e=>{const d=e.target.closest&&e.target.closest('#log .dice.pending');if(!d)return;
  try{if(!S||!S.is_host)return}catch(_){return}
  const k=norm(d.textContent).slice(0,200);const key=Object.keys(waiting).find(x=>k.startsWith(x.slice(0,40))||x===k);
  if(key&&confirm('Открыть бросок за игрока?'))api('roll_show',{k:key}).catch(()=>{})});

// Пока игрок не бросил, строка с числом в чате размыта (даже если кубик ждёт в очереди за чужими).
const norm=t=>String(t).toLowerCase().replace(/[^0-9a-zа-яё]+/g,'');
function mark(it){if(it.shown)return;const all=[...document.querySelectorAll('#log .dice')];
  all.forEach((e,i)=>{if(e.dataset.rolled||norm(e.textContent)!==norm(it.line))return;e.classList.add('pending');e.dataset.dep=it.key;
    // всё, что идёт после броска (урон, итог), тоже прячем до броска
    all.slice(i+1).forEach(x=>{if(!x.dataset.rolled&&!x.dataset.dep){x.classList.add('pending');x.dataset.dep=it.key}})})}
function unmark(it){it.shown=true;document.querySelectorAll('#log .dice.pending').forEach(e=>{
  if(e.dataset.dep===it.key||norm(e.textContent)===norm(it.line)){e.classList.remove('pending');e.dataset.rolled='1'}})}
// строки кубиков, пришедшие ПОСЛЕ ещё не брошенного d20 героя (следующие абзацы), — ждут его же
function hideAfterPending(){const keys=Object.keys(waiting).concat(current&&current.hero&&!current.shown?[current.key]:[]);
  if(!keys.length)return;const k=keys[0];
  document.querySelectorAll('#log .dice').forEach(x=>{if(!x.dataset.rolled&&!x.dataset.dep){
    const h=[...document.querySelectorAll('#log .dice')].some(p=>p.dataset.dep===k);if(h){x.classList.add('pending');x.dataset.dep=k}}})}

// Свой бросок: мастер уже бросил на сервере, но число прячем — игрок сам «кидает» кубик кнопкой.
function ask(box,die,it,go){
  box.classList.add('ask');document.body.classList.add('rollwait');
  const t=document.createElement('div');t.className='title';t.textContent='🎲 Твой бросок: '+it.label;box.insertBefore(t,die);
  const b=document.createElement('button');b.className='go';b.textContent='Бросить d20';box.appendChild(b);
  const h=document.createElement('div');h.className='hint';h.textContent='клик по кубику · Enter · пробел';box.appendChild(h);
  try{tone(440,.12,'triangle',.05)}catch(e){}
  let done=false;const fire=()=>{if(done)return;done=true;removeEventListener('keydown',key,true);t.remove();b.remove();h.remove();box.classList.remove('ask');go()};
  const key=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();e.stopPropagation();fire()}};
  addEventListener('keydown',key,true);die.onclick=fire;b.onclick=fire}

function spin(box,tx,die,it){
  die.classList.add('spin');let k=0;
  const roll=setInterval(()=>{tx.textContent=String(1+Math.floor(Math.random()*20));if(++k%3===0)try{tone(300+Math.random()*300,.03,'square',.02)}catch(e){}},70);
  setTimeout(()=>{clearInterval(roll);tx.textContent=String(it.n);paint(box,it.n===20?'crit':it.n===1?'fum':'norm');box.classList.add('show');
    document.body.classList.remove('rollwait');if(it.hero)unmark(it);
    if(it.hero&&(it.n===20||it.n===1))try{if(typeof PREF==='undefined'||PREF.fx!==false){
      if(it.n===20){flash('rgba(255,210,100,.6)');banner('crit','НАТУРАЛЬНАЯ 20!','кубик решил')}
      else{flash('rgba(160,20,30,.55)');banner('fum','ЕДИНИЦА…','кубик против')}}}catch(e){}
    try{if(it.n===20){tone(880,.2,'triangle',.08);tone(1320,.35,'triangle',.07,.1)}else if(it.n===1)tone(150,.4,'sawtooth',.06);else tone(520,.08,'sine',.05)}catch(e){}},900);
  setTimeout(()=>box.classList.add('out'),it.n===20||it.n===1?2300:1700);
  setTimeout(()=>{box.remove();busy=false;next()},it.n===20||it.n===1?2800:2200)}

function rollText(t){
  setTimeout(hideAfterPending,0);setTimeout(hideAfterPending,160);
  try{if(typeof PREF!=='undefined'&&PREF.fx===false)return}catch(e){}
  if(new URLSearchParams(location.search).get('board')==='1')return;
  const lines=String(t||'').split('\n').filter(l=>/🎲/.test(l)&&/\bd20\b|\dd20/.test(l)).slice(0,4);
  const myHero=(()=>{try{const me=S.players.find(p=>p.id===S.you);return String(me&&me.char||'').split(' ')[0].toLowerCase()}catch(e){return ''}})();
  const heroes=(()=>{try{return (lastParty&&lastParty.members||[]).map(m=>String(m.name||'').split(' ')[0].toLowerCase()).filter(Boolean)}catch(e){return []}})();
  for(const l of lines){const n=diceCh(l);if(!n||n<1||n>20)continue;
    if(typeof PREF!=='undefined'&&PREF.dice===false)continue;
    const actor=l.replace(/^[^🎲]*🎲\s*/,'').split(/[→,:]/)[0].trim().toLowerCase();
    if(n!==20&&n!==1&&heroes.length&&!heroes.some(h=>actor.startsWith(h)))continue;   // броски врагов — строкой, без анимации
    let label=l.replace(/^[^🎲]*🎲\s*/,'').split(/:\s*\d*d20/)[0].trim();if(label.length>60)label=label.slice(0,58)+'…';
    const line=l.replace(/^[^🎲]*/,'').trim();
    const hero=heroes.some(h=>actor.startsWith(h));
    const it={n,label,line,key:norm(line).slice(0,200),hero,mine:!!myHero&&actor.startsWith(myHero)};
    if(it.hero&&!it.mine&&shownKeys().includes(it.key)){queue.push(it);continue}   // уже бросил
    if(it.hero){mark(it);setTimeout(()=>mark(it),0);setTimeout(()=>mark(it),150)}
    if(it.hero&&!it.mine){wait(it);continue}       // чужой бросок героя — ждём, пока он сам кинет
    queue.push(it)}
  if(queue.length>6)queue.splice(0,queue.length-6);next()}
window.d20Roll=rollText;
// После F5/переподключения: d20 героев из последнего ответа, которые ещё не брошены, снова ждут броска
// (свой — снова кнопка, чужой — размыт до броска). Уже брошенные и броски врагов не трогаем.
window.d20Restore=t=>{const shown=shownKeys();
  const onScreen=[...document.querySelectorAll('#log .dice')].map(e=>norm(e.textContent));
  const keep=String(t||'').split('\n').filter(l=>{if(!/🎲/.test(l)||!window.d20Hero(l))return false;
    const k=norm(l.replace(/^[^🎲]*/,'').trim());
    return !shown.includes(k.slice(0,200))&&onScreen.includes(k)});   // только уже открытые абзацы
  if(keep.length)rollText(keep.join('\n'))};
// строка d20 героя? (её крит/провал покажется только после броска, не сразу)
window.d20Hero=l=>{try{if(!/\bd20\b|\dd20/.test(l))return false;const actor=String(l).replace(/^[^🎲]*🎲\s*/,'').split(/[→,:]/)[0].trim().toLowerCase();
  return (lastParty&&lastParty.members||[]).some(m=>{const h=String(m.name||'').split(' ')[0].toLowerCase();return h&&actor.startsWith(h)})}catch(e){return false}};

// подключение: всё, что идёт через эффекты сообщений (обычный ответ, абзацы режима чтеца, отложенные итоги)
const orig=window.msgFx;
if(typeof orig==='function')window.msgFx=function(t){rollText(t);return orig.apply(this,arguments)};
})();
