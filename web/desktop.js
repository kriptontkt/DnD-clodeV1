// Удобства программы (этап 5): сигнал «мастер ответил», поле боя отдельным окном.
// Работает и в окне DnD Clode (через window.pywebview.api), и в обычном браузере.
(function(){
'use strict';
const params=new URLSearchParams(location.search);
const BOARD_ONLY=params.get('board')==='1';
const app=()=>window.pywebview&&window.pywebview.api;

// ---------- окно «только поле» (для второго монитора) ----------
if(BOARD_ONLY){
  const css=document.createElement('style');css.textContent=`
body.boardonly header,body.boardonly main,body.boardonly #modal,body.boardonly #bsplit{display:none!important}
body.boardonly #bboard{display:flex!important;top:0!important;right:0!important;border:0!important}
body.boardonly #bclose{display:none}`;
  document.head.appendChild(css);document.body.classList.add('boardonly');document.title='Поле боя — DnD Clode';
  const open=()=>{if(window.boardToggle)window.boardToggle(true);else setTimeout(open,300)};open();
}

// ---------- сигнал, когда окно не в фокусе ----------
let blinkT=null;const baseTitle=document.title;
function stopBlink(){if(blinkT){clearInterval(blinkT);blinkT=null;document.title=baseTitle}}
addEventListener('focus',stopBlink);
function attention(text){
  if(BOARD_ONLY||document.hasFocus())return;
  try{if(typeof tone==='function'){tone(660,.18,'sine',.08);tone(880,.28,'sine',.07,.18)}}catch(e){}
  const a=app();
  if(a&&a.attention){a.attention(text).catch(()=>{})}
  else if('Notification' in window&&Notification.permission==='granted'){try{new Notification('DnD Clode',{body:text})}catch(e){}}
  if(!blinkT){let on=false;blinkT=setInterval(()=>{on=!on;document.title=on?'● '+text:baseTitle},900)}
}
window.dndAttention=attention;
// браузер: разрешение на уведомления спрашиваем по первому клику, не сразу
if(!app()&&'Notification' in window&&Notification.permission==='default')
  addEventListener('click',()=>{try{Notification.requestPermission()}catch(e){}},{once:true});

// ответ мастера пришёл «вживую» — позвать игрока
const origAdd=window.addMsg;
if(typeof origAdd==='function'){
  window.addMsg=function(m){const r=origAdd.apply(this,arguments);
    try{if(m&&m.kind==='gm'&&typeof live!=='undefined'&&live)attention('Мастер ответил')}catch(e){}return r};
}

// ---------- кнопка «поле в отдельном окне» ----------
window.openBoardWindow=function(){
  const url=location.origin+'/?board=1';
  const a=app();
  if(a&&a.open_board){a.open_board(url).catch(()=>window.open(url,'dndboard','width=1280,height=860'))}
  else window.open(url,'dndboard','width=1280,height=860');
};
})();
