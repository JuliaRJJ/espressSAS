import {button,el,get,section,flex,json} from './api.js';
import {card,openProfile,profileCard} from './cards.js';
import {downloads} from './export.js';

const form=document.querySelector('#form'),question=document.querySelector('#question');
const status=document.querySelector('#status'),result=document.querySelector('#result'),send=document.querySelector('#send');

function render(data){
  const summary=data.summary, filters=data.filters;
  const intro=el('div',null,'intro');
  intro.append(el('div',data.answer_mode==='llm'?'Ответ ассистента':'Результат поиска','eyebrow'),
    data.introduction||data.answer);
  result.replaceChildren(intro);
  for(const w of data.warnings)result.append(el('p',w,'note'));
  const opts=flex();
  for(const c of summary.candidates||[])opts.append(button(c.name||c.uid,()=>openProfile(c.uid)));
  if(opts.childElementCount)result.append(section('Совпадения по названию · '+summary.candidate_count+
    (summary.candidate_count>10?' (первые 10)':''),opts,!data.items.length));
  if(Object.keys(filters).length)result.append(section('Как выполнен поиск',json({filters,
    intent:data.plan.intent,measurements:summary.total,samples:summary.samples,
    matches:summary.candidates?.map(c=>({name:c.name,matched:c.hit||'часть названия'}))})));
  const pages=el('div');result.append(pages);
  async function move(offset){
    const params={...filters,limit:10,offset};
    const next=await get('/explore',params);
    if(!pages.isConnected)return;
    page(next.items,next.summary,next.has_more,params);
    pages.scrollIntoView({block:'start'});
  }
  function page(rows,stats,more,params){
    pages.replaceChildren();
    intro.hidden=!!params.offset;
    if(!rows.length){
      for(const info of Object.values(stats.profiles||{}))pages.append(profileCard(info,data.plan.intent));
      return;
    }
    const groups=new Map();
    for(const r of rows){
      const key=r.sample?.uid||r.measurement_uid;
      if(!groups.has(key))groups.set(key,[]);
      groups.get(key).push(r);
    }
    const start=params.offset||0, end=start+rows.length;
    const label=params.distinct_samples?'Образцы':'Измерения';
    pages.append(el('p',label+' '+(start+1)+'–'+end+' · Всего измерений '+stats.total+' · Образцов '+stats.samples,'note'),
      downloads(rows,params));
    for(const [key,items] of groups)pages.append(card(items,params,stats.matching[key]||items.length,data.plan.intent,stats.profiles?.[key]));
    const controls=flex();
    if(start)controls.append(button('← Назад',()=>{
      if(start===filters.limit){page(data.items,summary,data.has_more,filters);pages.scrollIntoView();}
      else return move(Math.max(0,start-10));
    }));
    if(more)controls.append(button('Следующие 10 →',()=>move(end),'primary'));
    pages.append(controls);
  }
  page(data.items,summary,data.has_more,filters);
  if(data.suggestions.length){
    const suggestions=flex();
    for(const q of data.suggestions)suggestions.append(button(q,()=>{
      question.value=q;question.focus();question.scrollIntoView({block:'center'});
    }));
    result.append(el('strong','Что ещё можно спросить'),suggestions);
  }
  result.hidden=false;
}
form.onsubmit=async e=>{
  e.preventDefault();
  if(send.disabled||!question.value.trim())return;
  send.disabled=true;result.hidden=true;status.className='';
  const start=Date.now();
  function pending(){status.textContent='Обрабатываю вопрос и проверяю данные… '+Math.floor((Date.now()-start)/1000)+' с';}
  pending();const timer=setInterval(pending,1000);
  try{
    render(await get('/ask',{}, {question:question.value.trim()}));status.textContent='';
  } catch(e){status.className='error';status.textContent=e.message;}
  finally{clearInterval(timer);send.disabled=false;}
};
