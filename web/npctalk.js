// 💬 Болтовня со второстепенными NPC между ходами. Отвечает локальная нейросеть строго по карточке мастера
// (npc Имя card="…"); реплика и ответ видны всем в чате и уходят мастеру в turn.md.
// Открыть: кнопка 💬 в шапке (видна, когда есть с кем поговорить) или клик по цветному имени NPC в тексте.
(function(){
'use strict';
if(new URLSearchParams(location.search).get('board')==='1')return;
const css=document.createElement('style');css.textContent=`
#npcpan{position:fixed;top:52px;right:12px;width:min(400px,calc(100vw - 24px));z-index:55;background:#140f1e;border:1px solid rgba(143,208,255,.45);border-radius:12px;box-shadow:0 14px 40px rgba(0,0,0,.6);display:none;flex-direction:column}
#npcpan.open{display:flex}
#npcpan .hd{display:flex;align-items:center;gap:8px;padding:10px 12px;border-bottom:1px solid rgba(255,255,255,.08)}
#npcpan .hd b{color:#cfe9ff;font-family:Georgia,serif;flex:1}#npcpan .hd button{background:none;border:none;color:#aaa;font-size:16px;cursor:pointer}
#npcpan .who{display:flex;flex-wrap:wrap;gap:6px;padding:8px 12px}
#npcpan .who button{background:#21182f;border:1px solid rgba(255,255,255,.14);border-radius:16px;color:#eee;padding:4px 10px;font-size:13px;cursor:pointer}
#npcpan .who button.on{border-color:var(--c,#8fd0ff);box-shadow:0 0 0 1px var(--c,#8fd0ff) inset;color:#fff}
#npcpan form{display:flex;gap:6px;padding:4px 12px 8px}
#npcpan input{flex:1;min-width:0;background:#21182f;border:1px solid rgba(255,255,255,.14);border-radius:8px;color:#eee;padding:8px 10px;font-size:14px}
#npcpan form button{background:#5fb3d9;color:#0d1520;border:none;border-radius:8px;padding:0 12px;font-weight:700;cursor:pointer}
#npcpan form button:disabled{opacity:.5;cursor:wait}
#npcpan .st{font-size:12px;color:#a99cbc;padding:0 12px 10px}#npcpan .st.bad{color:#ff9a8a}
#npcbtn[hidden]{display:none}
.msg .npc.talk{cursor:pointer;text-decoration:underline dotted}`;
document.head.appendChild(css);

const pan=document.createElement('div');pan.id='npcpan';
pan.innerHTML=`<div class="hd"><b>💬 Поговорить с NPC</b><button title="Закрыть">✕</button></div><div class="who"></div>
<form><input maxlength="400" placeholder="Что скажете?"><button>Сказать</button></form>
<div class="st">Отвечает нейросеть по карточке от мастера. Слышат все; мастер увидит разговор и может поправить.</div>`;
document.body.appendChild(pan);
const $who=pan.querySelector('.who'),$q=pan.querySelector('input'),$b=pan.querySelector('form button'),$st=pan.querySelector('.st');
let list=[],cur='';
pan.querySelector('.hd button').onclick=()=>pan.classList.remove('open');

function draw(){$who.innerHTML='';
  if(!list.length){$who.textContent='Мастер пока не дал NPC, с которыми можно поболтать.';return}
  for(const n of list){const b=document.createElement('button');b.textContent=(n.icon||'👤')+' '+n.n;if(n.c)b.style.setProperty('--c',n.c);
    b.classList.toggle('on',n.n===cur);b.onclick=()=>{cur=n.n;draw();$q.focus()};$who.appendChild(b)}}

async function refresh(){try{const r=await api('npcs');list=r.npcs||[];
  if(!list.some(n=>n.n===cur))cur=list.length===1?list[0].n:'';draw();
  if(!r.enabled){$st.textContent='Хост выключил помощь нейросети.';$st.classList.add('bad')}
  else if(!r.server){$st.textContent='🔴 Нейросеть на ПК хоста не запущена (LM Studio → Developer → Start Server).';$st.classList.add('bad')}
  else{$st.textContent='🟢 '+(r.model||'нейросеть')+' · отвечает по карточке мастера. Слышат все, мастер может поправить.';$st.classList.remove('bad')}}
  catch(e){$st.textContent=/Неизвестная/.test(e.message||'')?'Заработает после перезапуска сервера':'Не получилось: '+(e.message||'');$st.classList.add('bad')}}

function open(name){if(name)cur=name;pan.classList.add('open');document.getElementById('bkpan')?.classList.remove('open');refresh();$q.focus()}
window.npcTalk=open;

pan.querySelector('form').onsubmit=async ev=>{ev.preventDefault();const t=$q.value.trim();
  if(!cur){toast('Выберите, с кем говорить');return}if(t.length<2||$b.disabled)return;
  $b.disabled=true;$b.textContent='…';
  try{await api('npc_talk',{npc:cur,text:t});$q.value=''}
  catch(e){toast('⚠ '+(e&&e.message||'не получилось'))}
  finally{$b.disabled=false;$b.textContent='Сказать';$q.focus()}};

const hb=document.createElement('button');hb.id='npcbtn';hb.className='hb';hb.textContent='💬';hb.title='Поговорить с NPC (между ходами)';hb.hidden=true;
hb.onclick=()=>pan.classList.contains('open')?pan.classList.remove('open'):open();
const anchor=document.getElementById('bookbtn')||document.getElementById('skinbtn');if(anchor)anchor.parentNode.insertBefore(hb,anchor);

// кнопка видна, только когда есть с кем поговорить; цветные имена таких NPC кликабельны
setInterval(()=>{const l=(typeof npcList!=='undefined'&&npcList)||[];const talk=l.filter(n=>n.talk);hb.hidden=!talk.length;
  const names=new Set(talk.map(n=>n.n));
  document.querySelectorAll('.msg.gm .npc:not([data-tk])').forEach(s=>{s.dataset.tk='1';
    const n=(s.title||'').split(' — ')[0];if(names.has(n)){s.classList.add('talk');s.title+=' · клик — поговорить';
      s.addEventListener('click',()=>open(n))}})},1500);
})();
