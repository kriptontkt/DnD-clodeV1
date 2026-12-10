// Анкета героя: игрок заполняет имя, способности, предысторию… Мастер получает её в turn.md.
// Использует из index.html: api(), modal(), closeModal(), el(), toast(), $(), S.
(function(){
'use strict';
const css=document.createElement('style');css.textContent=`
.anketa label{display:flex;flex-direction:column;gap:4px;font-size:13px;color:var(--dim)}
.anketa label b{color:var(--text);font-weight:600}
.anketa input,.anketa textarea{font:inherit;font-size:14px}
.anketa textarea{min-height:70px;resize:vertical}
.anketa .row2{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.anketa .act{display:flex;gap:10px;align-items:center;margin-top:6px}
.anketa .act small{color:var(--dim)}
.anketa .stats{border:1px solid var(--line,#444);border-radius:10px;padding:10px;display:flex;flex-direction:column;gap:8px}
.anketa .stats .how{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.anketa .stats .how button.on{outline:2px solid var(--gold,#d9b44a)}
.anketa .stats .pool{display:flex;gap:6px;flex-wrap:wrap}
.anketa .stats .pool span{padding:3px 8px;border-radius:8px;background:rgba(255,255,255,.06);font-size:13px}
.anketa .stats .grid{display:grid;grid-template-columns:repeat(6,1fr);gap:6px}
.anketa .stats .grid label{align-items:center}
.anketa .stats select{width:100%}
@media (max-width:600px){.anketa .row2{grid-template-columns:1fr}.anketa .stats .grid{grid-template-columns:repeat(3,1fr)}}`;
document.head.appendChild(css);

function open(){
  api('form_get',{}).then(r=>{
    modal('Анкета героя — '+(r.campaign||''),b=>{
      const f=el('div','anketa');f.style.cssText='display:flex;flex-direction:column;gap:10px';
      f.appendChild(el('p',null,'Расскажите мастеру о своём герое. Видят анкету только вы и мастер. Способности мастер оценит и даст им цену по правилам мира.'));
      const inputs={};let pair=null;
      r.fields.forEach(fl=>{
        const lab=el('label');lab.appendChild(el('b',null,fl.label));
        const inp=fl.multi?el('textarea'):el('input');inp.placeholder=fl.hint||'';inp.value=r.data[fl.key]||'';
        if(fl.key==='abilities'||fl.key==='story')inp.style.minHeight='110px';
        inputs[fl.key]=inp;lab.appendChild(inp);
        if(!fl.multi){if(!pair){pair=el('div','row2');f.appendChild(pair)}pair.appendChild(lab);if(pair.children.length>=2)pair=null}
        else{pair=null;f.appendChild(lab)}
      });
      // ---- характеристики: бросок 4d6 (на сервере, один раз) или стандартный набор ----
      const st=el('div','stats');st.appendChild(el('b',null,'Характеристики'));
      const how=el('div','how');const bRoll=el('button',null,'🎲 Бросить 4d6');const bStd=el('button',null,'📋 Стандартный набор');
      how.appendChild(bRoll);how.appendChild(bStd);how.appendChild(el('small',null,'HP и КД посчитает сервер по классу и ТЕЛ/ЛОВ.'));
      const pool=el('div','pool');const grid=el('div','grid');st.appendChild(how);st.appendChild(pool);st.appendChild(grid);
      const locked=!!(r.data.stats);let method=r.data.method||'';let rolls=r.rolls||null;const sel={};
      function values(){return method==='roll'&&rolls?rolls.map(x=>x.total):method==='array'?r.standard.slice():[]}
      function draw(){
        bRoll.classList.toggle('on',method==='roll');bStd.classList.toggle('on',method==='array');
        pool.innerHTML='';grid.innerHTML='';const vals=values();if(!vals.length)return;
        if(method==='roll')rolls.forEach(x=>pool.appendChild(el('span',null,x.total+' ('+x.dice.join('+')+')')));
        else pool.appendChild(el('span',null,'15 · 14 · 13 · 12 · 10 · 8 — каждое число один раз'));
        r.stats.forEach(k=>{const lab=el('label');lab.appendChild(el('b',null,k));const s=el('select');
          s.appendChild(new Option('—',''));vals.forEach((v,i)=>s.appendChild(new Option(String(v),String(i))));
          if(locked&&r.data.stats){const want=r.data.stats[k];const i=vals.findIndex((v,j)=>v===want&&!Object.values(sel).some(o=>o.value===String(j)));if(i>=0)s.value=String(i)}
          s.disabled=locked;s.onchange=sync;sel[k]=s;lab.appendChild(s);grid.appendChild(lab)});
        sync()}
      function sync(){const used=Object.values(sel).map(s=>s.value).filter(Boolean);
        Object.values(sel).forEach(s=>[...s.options].forEach(o=>{o.disabled=!!o.value&&o.value!==s.value&&used.includes(o.value)}))}
      bRoll.onclick=()=>{if(locked)return;if(rolls){method='roll';draw();return}bRoll.disabled=true;
        api('chargen_roll',{}).then(j=>{rolls=j.rolls;method='roll';draw()}).catch(()=>{}).finally(()=>bRoll.disabled=false)};
      bStd.onclick=()=>{if(locked)return;method='array';draw()};
      if(locked){bRoll.disabled=bStd.disabled=true;how.appendChild(el('small',null,'Уже на листе героя.'))}
      draw();f.appendChild(st);
      function statsPayload(){if(locked||!method)return null;const vals=values();const out={};
        for(const k of r.stats){if(!sel[k]||!sel[k].value)return 'missing';out[k]=vals[+sel[k].value]}return out}

      const act=el('div','act');const save=el('button','primary','Сохранить анкету');
      const note=el('small',null,r.data.updated?'Сохранена '+new Date(r.data.updated*1000).toLocaleString('ru-RU'):'Ещё не отправлена мастеру');
      act.appendChild(save);act.appendChild(note);f.appendChild(act);b.appendChild(f);
      save.onclick=()=>{const data={};for(const k in inputs)data[k]=inputs[k].value;
        const sp=statsPayload();if(sp==='missing'){toast('Разложи все шесть характеристик');return}
        if(sp){data.stats=sp;data.method=method}
        save.disabled=true;
        api('form_save',{data}).then(()=>{toast('Анкета сохранена — мастер увидит её в следующем ходе');closeModal()}).catch(()=>{save.disabled=false})};
      setTimeout(()=>inputs.name&&inputs.name.focus(),50);
    });
  }).catch(()=>{});
}
window.openAnketa=open;

// кнопка в шапке
const hb=document.createElement('button');hb.id='anketabtn';hb.className='hb';hb.textContent='📜';hb.title='Анкета героя';hb.onclick=open;
const ht=$('hosttoggle');if(ht)ht.parentNode.insertBefore(hb,ht);

// новая кампания и анкеты ещё нет — предложить один раз
let asked=false;
function check(){
  if(asked)return;if(!S||!S.campaign){setTimeout(check,1500);return}
  asked=true;const key='dnd_anketa_'+S.campaign;
  if(localStorage.getItem(key))return;
  const started=document.querySelector('#log .msg.gm');
  api('form_get',{}).then(r=>{if(r.data&&r.data.updated){localStorage.setItem(key,'1');return}
    if(!started){localStorage.setItem(key,'1');open()}}).catch(()=>{});
}
if(new URLSearchParams(location.search).get('board')!=='1')setTimeout(check,2500);
})();
