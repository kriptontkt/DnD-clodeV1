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
@media (max-width:600px){.anketa .row2{grid-template-columns:1fr}}`;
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
      const act=el('div','act');const save=el('button','primary','Сохранить анкету');
      const note=el('small',null,r.data.updated?'Сохранена '+new Date(r.data.updated*1000).toLocaleString('ru-RU'):'Ещё не отправлена мастеру');
      act.appendChild(save);act.appendChild(note);f.appendChild(act);b.appendChild(f);
      save.onclick=()=>{const data={};for(const k in inputs)data[k]=inputs[k].value;save.disabled=true;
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
