// 📖 Справка по книгам: вопрос → локальная нейросеть отвечает по отрывкам из data/книги (со ссылками на страницы).
// Ответ видит только тот, кто спросил. Использует api(), toast() из index.html.
(function(){
'use strict';
if(new URLSearchParams(location.search).get('board')==='1')return;
const css=document.createElement('style');css.textContent=`
#bkpan{position:fixed;top:52px;right:12px;width:min(440px,calc(100vw - 24px));max-height:calc(100vh - 70px);z-index:55;background:#140f1e;border:1px solid rgba(217,166,50,.5);border-radius:12px;box-shadow:0 14px 40px rgba(0,0,0,.6);display:none;flex-direction:column;overflow:hidden}
#bkpan.open{display:flex}
#bkpan .hd{display:flex;align-items:center;gap:8px;padding:10px 12px;border-bottom:1px solid rgba(255,255,255,.08)}
#bkpan .hd b{color:#f1e0b0;font-family:Georgia,serif;flex:1}#bkpan .hd button{background:none;border:none;color:#aaa;font-size:16px;cursor:pointer}
#bkpan .st{font-size:12px;color:#a99cbc;padding:6px 12px}
#bkpan .st.bad{color:#ff9a8a}
#bkpan form{display:flex;gap:6px;padding:8px 12px}
#bkpan input{flex:1;background:#21182f;border:1px solid rgba(255,255,255,.14);border-radius:8px;color:#eee;padding:8px 10px;font-size:14px}
#bkpan form button{background:#d9a632;color:#1a1208;border:none;border-radius:8px;padding:0 12px;font-weight:700;cursor:pointer}
#bkpan form button:disabled{opacity:.5;cursor:wait}
#bkpan .log{overflow:auto;padding:4px 12px 12px;display:flex;flex-direction:column;gap:10px}
#bkpan .qa{background:#1c1529;border-radius:10px;padding:9px 11px;font-size:14px;line-height:1.45;color:#e9e4f0}
#bkpan .qa .q{color:#d9a632;font-weight:600;margin-bottom:4px}
#bkpan .qa .a{white-space:pre-wrap}#bkpan .qa .ref{color:#8fd0ff}
#bkpan .qa .src{margin-top:6px;font-size:11px;color:#8f849e}
#bkpan .qa.wait .a::after{content:' ⏳';animation:bkp 1s infinite}@keyframes bkp{50%{opacity:.3}}
#bkpan .mode{display:flex;gap:6px;padding:8px 12px 0}
#bkpan .mode button{flex:1;background:#21182f;border:1px solid rgba(255,255,255,.14);border-radius:8px;color:#ccc;padding:6px;font-size:13px;cursor:pointer}
#bkpan .mode button.on{border-color:#d9a632;color:#f1e0b0;background:#2a1f12}
#bkpan .hint{font-size:12px;color:#8f849e;padding:0 12px 10px}`;
document.head.appendChild(css);

const pan=document.createElement('div');pan.id='bkpan';
pan.innerHTML=`<div class="hd"><b>📖 Справка</b><button title="Закрыть">✕</button></div><div class="st">…</div>
<div class="mode"><button data-m="rules" class="on">📖 Правила</button><button data-m="lore">📜 Сюжет — что мы знаем</button></div>
<form><input maxlength="500" placeholder="Например: как работает захват?"><button>Спросить</button></form>
<div class="hint">Отвечает локальная нейросеть только по вашим книгам и правилам, со страницами. Ответ видите только вы.</div><div class="log"></div>`;
document.body.appendChild(pan);
const $q=pan.querySelector('input'),$b=pan.querySelector('form button'),$st=pan.querySelector('.st'),$log=pan.querySelector('.log');
pan.querySelector('.hd button').onclick=()=>pan.classList.remove('open');
let mode='rules';const HINT={rules:['Например: как работает захват?','Отвечает локальная нейросеть только по вашим книгам и правилам, со страницами. Ответ видите только вы.'],
  lore:['Например: где мы оставили мать?','Отвечает по тому, что мастер уже рассказал в чате, и по летописи — с номерами ходов. Тайн мастера она не знает. Ответ видите только вы.']};
pan.querySelectorAll('.mode button').forEach(b=>b.onclick=()=>{mode=b.dataset.m;pan.querySelectorAll('.mode button').forEach(x=>x.classList.toggle('on',x===b));
  $q.placeholder=HINT[mode][0];pan.querySelector('.hint').textContent=HINT[mode][1];$q.focus()});
const esc=t=>String(t).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));

async function status(){try{const s=await api('books');
  const nb=s.books.length,pages=s.books.reduce((a,b)=>a+b.pages,0),scans=s.books.filter(b=>b.scan||b.err);
  let t=s.server?`🟢 ${s.model||'модель'}`:'🔴 нейросеть не запущена (LM Studio → Developer → Start Server)';
  t+=` · книг: ${nb}, стр.: ${pages}`;if(s.indexing)t+=` · читаю книги ${s.done}/${s.total}…`;
  if(scans.length)t+=` · ⚠ без текста (скан?): ${scans.map(b=>b.name).join(', ')}`;
  if(!nb)t+=' · положите книги в data\\книги\\игрокам';
  $st.textContent=t;$st.classList.toggle('bad',!s.server||!nb);
  if(s.indexing)setTimeout(status,2000)}catch(e){$st.textContent='справка недоступна';$st.classList.add('bad')}}

pan.querySelector('form').onsubmit=async ev=>{ev.preventDefault();const q=$q.value.trim();if(q.length<3||$b.disabled)return;
  $b.disabled=true;const box=document.createElement('div');box.className='qa wait';box.innerHTML=`<div class="q"></div><div class="a">думаю</div>`;
  box.querySelector('.q').textContent=q;$log.prepend(box);$q.value='';
  try{const r=await api('ask',{q,mode});box.classList.remove('wait');
    box.querySelector('.a').innerHTML=esc(r.answer).replace(/\[([^\]]{2,100}?,[^\]]{1,90}|(?:Ход|Летопись|Ранее|Сейчас|NPC)[^\]]{0,90})\]/g,'<span class="ref">[$1]</span>');
    if(r.sources.length){const s=document.createElement('div');s.className='src';
      s.textContent='Отрывки: '+r.sources.map(x=>x.page===''?x.book:`${x.book}, ${typeof x.page==='number'?'с. '+x.page:'«'+x.page+'»'}`).join(' · ')+(r.ms?` · ${(r.ms/1000).toFixed(1)} с`:'');box.appendChild(s)}}
  catch(e){box.classList.remove('wait');box.querySelector('.a').textContent='⚠ '+(e&&e.message||'не получилось');status()}
  finally{$b.disabled=false;$q.focus()}};

const hb=document.createElement('button');hb.id='bookbtn';hb.className='hb';hb.textContent='📖';hb.title='Справка: правила и «что мы знаем» по сюжету (локальная нейросеть)';
hb.onclick=()=>{pan.classList.toggle('open');if(pan.classList.contains('open')){status();$q.focus()}};
const anchor=document.getElementById('skinbtn')||document.getElementById('anketabtn');if(anchor)anchor.parentNode.insertBefore(hb,anchor);
})();
