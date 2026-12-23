import {research} from './research.js';
import {button,el,get,flex,fields} from './api.js';
import {grid,browse,profileView} from './cards.js';
import {measurements,resultPanel} from './details.js';
import {downloads} from './export.js';
import {prop,unit,num,title,medium,kind} from './formatters.js';

const form=document.querySelector('#form'),question=document.querySelector('#question');
const status=document.querySelector('#status'),result=document.querySelector('#result'),send=document.querySelector('#send');
let context=null,active;
const modes={chemical:"Структурный поиск ПАВ",routes:'Найденные маршруты синтеза',ranking:'Ранжированный перечень ПАВ',structures:'Химические структуры найденных ПАВ',
  compare:'Сравнение ПАВ',map:'Область применения ПАВ',prediction:'Прогноз межфазного натяжения',
  efficiency:'Зависимость МФН от концентрации ПАВ',origin:'Происхождение данных о МФН'};

function conditions(p){
  const box=flex(),chip=t=>box.append(el('span',t,'badge'));
  const bound=(name,b,u,scale=1)=>{
    if(!b)return;
    const fmt=v=>num(v/scale);
    const text=b.ge!=null&&b.ge===b.le?fmt(b.ge):Object.entries(b).filter(([,v])=>v!=null).map(([k,v])=>({ge:'≥',le:'≤',gt:'>',lt:'<'})[k]+fmt(v)).join(' ');
    if(text)chip(name+' '+text+' '+u);
  };
  const f=p.structure_filter||{};
  if(f.similar)chip('Сходство по Танимото');
  if(f.aromatic!=null)chip(f.aromatic?'Есть ароматическое кольцо':'Без ароматических колец');
  if(f.benzene!=null)chip(f.benzene?'Есть бензольное кольцо':'Без бензольных колец');
  if(f.branched!=null)chip(f.branched?'Разветвлённая цепь':'Без ветвления');
  if(f.chain)chip([...new Set(f.chain)].map(n=>'C'+n).join('–'));
  if(f.catalog)chip('Каталог ПАВ96');
  if(p.q)chip(p.q);
  for(const name of p.names||[])chip(name);
  if(p.class)chip(p.class);
  if(p.medium)chip(medium(p.medium));
  if(p.required&&p.codes)chip('С прямой связью с синтезом');
  bound('Минерализация',p.salt,'г/л',1000);
  bound('Температура',p.temp||{ge:p.temperature_min,le:p.temperature_max},'°C');
  bound('Концентрация',p.conc,'мас.%');bound('pH',p.ph,'');
  for(const code of p.codes||[]){
    if(p[code])bound(prop(code),p[code],unit(code==='cmc'?p.cmc_unit:code==='Pour_point_c'?'C':code==='CMC_g_l'?'г/л':'mN/m'));
    else chip(prop(code));
  }
  if(p.property){
    chip(prop(p.property));bound('Значение',{ge:p.value_min,le:p.value_max},unit(p.unit));
  }
  if(p.mode==='ranking'&&p.codes?.includes('oil_water_ift'))chip((p.metric==='median'?'По медиане':'По минимуму')+(p.descending?' ↓':' ↑'));
  return box;
}

function standard(d,box){
  const page=el('div'),f=d.filters;
  box.append(page);
  async function move(offset){
    const params={...f,offset,limit:10};
    show(await get('/explore',params),params);
  }
  function show(data,params){
    const groups=new Map(),s=data.summary;
    for(const row of data.items){
      const id=row.sample?.uid||row.measurement_uid;
      if(!groups.has(id))groups.set(id,{id,name:title(row),rows:[]});
      groups.get(id).rows.push(row);
    }
    const items=[...groups.values()];
    page.replaceChildren();
    if(!items.length){
      const matches=new Map((s.candidates||[]).map(v=>[v.uid,v]));
      for(const v of Object.values(s.profiles||{}))matches.set(v.sample.uid,v.sample);
      const samples=[...matches.values()].map(v=>({id:v.uid,name:v.name||v.uid,record:v}));
      if(samples.length)page.append(grid(['ПАВ','Тип образца'],samples.map((v,i)=>[
        button(v.name,()=>browse(samples,i,make),'text'),kind(v.record.kind)
      ]),i=>browse(samples,i,g=>resultPanel(g,fields({'Название':g.name,'Идентификатор':g.id,'Тип':kind(g.record.kind),'Измерения':'Нет совпадений по запросу'})))));
      return;
    }
    function make(g){
      return profileView(g,null,({properties:'Свойства',sources:'Источники'})[d.plan.intent]);
    }
    function makeResult(g){
      const node=el('div','Загрузка…');
      (async()=>{
        let rows=g.rows;
        if(s.matching?.[g.id]>rows.length){
          rows=[];
          for(let offset=0;;offset+=100){
            const r=await get('/measurements',{...f,sample:g.id,distinct_samples:false,offset,limit:100});
            rows.push(...r.items);if(!r.has_more)break;
          }
        }
        node.replaceChildren(measurements(g,rows));
      })().catch(e=>node.textContent=e.message);
      return resultPanel(g,node);
    }
    page.append(el('p','Всего измерений — '+s.total+' · Образцов — '+s.samples,'note'),downloads(data.items,params));
    page.append(grid(['ПАВ','Свойства на странице','Значения','Измерений по запросу'],items.map((g,i)=>[
      button(g.name,()=>browse(items,i,make),'text'),[...new Set(g.rows.map(r=>prop(r.property_code)))].join(', '),
      g.rows.map(r=>r.value_cat||num(r.value)+' '+unit(r.unit)).join(' · '),s.matching?.[g.id]||g.rows.length]),i=>browse(items,i,makeResult)));
    const nav=flex();
    if(params.offset)nav.append(button('← Назад',()=>params.offset===f.limit?show(d,f):move(Math.max(f.limit,params.offset-10))));
    if(data.has_more)nav.append(button('Следующие 10 →',()=>move((params.offset||0)+data.items.length)));
    page.append(nav);
  }
  show(d,f);
}

function readable(text){
  return text.replace(/\b[a-zA-Z][a-zA-Z0-9_]*\b/g,key=>prop(key));
}

function render(d){
  const intro=el('section',null,'analysis'),body=el('section'),footer=el('section',null,'next');
  const lead=el('p','Анализирую результаты…'),detail=el('p'),limits=el('aside'),next=el('p'),links=el('div');
  intro.append(el('h2','Результаты анализа'),lead,detail,limits);
  footer.append(el('h2','Что можно исследовать дальше'),next,links);
  footer.hidden=true;
  const heading=d.status==='empty'?'Нет точных совпадений':d.status==='clarification'?'Уточните запрос':
    d.research?(d.plan.multiple_routes&&!d.plan.codes?.length?(d.plan.catalog_routes?'Позиции каталога с несколькими маршрутами синтеза':'ПАВ с несколькими маршрутами синтеза'):!d.plan.codes?'Найденные маршруты синтеза':d.plan.codes.includes('water_compatibility_state')?'Совместимость с водой':modes[d.plan.mode]):'Найденные данные';
  body.append(el('h2',heading),conditions(d.filters));
  if(d.status==='clarification')body.append(el('p',d.answer));
  if(d.research)research(d,body);else standard(d,body);
  result.replaceChildren(intro,body,footer);result.hidden=false;
  const warnings=[...d.warnings];
  function warn(){
    if(warnings.length)limits.replaceChildren(el('strong','Ограничения данных'),...warnings.map(t=>el('p',t)));
  }
  warn();
  let generated=false;
  return e=>{
    if(e.warnings){warnings.splice(0,warnings.length,...e.warnings);warn();}
    if(e.reason){warnings.unshift(e.reason);warn();}
    if(e.analysis){lead.textContent=readable(e.analysis);generated=true;}
    if(e.detail)detail.textContent=readable(e.detail);
    if(e.limits&&!warnings.length){warnings.push(e.limits);warn();}
    if(e.next){next.textContent=readable(e.next);footer.hidden=false;}
    if(e.questions){
      footer.hidden=false;
      for(const q of e.questions)links.append(button(q,()=>{question.value=q;form.requestSubmit();}));
    }
    if(e.done&&!generated)lead.textContent=d.research?d.answer:d.introduction|| (d.items.length?'Найдено измерений — '+d.summary.total+'.':d.answer);
    if(e.unavailable)intro.append(el('p','Полный анализ модели недоступен. Результаты поиска сохранены.','note'));
  };
}

form.onsubmit=async e=>{
  e.preventDefault();
  if(!question.value.trim())return;
  active?.abort();
  const controller=active=new AbortController();
  const q=question.value.trim();
  status.textContent='Проверяю данные…';status.className='';result.hidden=true;
  send.disabled=true;
  let update;
  try{
    const response=await fetch('/query',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:q,context}),signal:controller.signal});
    if(!response.ok)throw Error((await response.json()).detail||'Поиск недоступен');
    const reader=response.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer='';
    while(true){
      const {done,value}=await reader.read();if(done)break;
      buffer+=value;
      const lines=buffer.split('\n');buffer=lines.pop();
      for(const line of lines){
        if(!line)continue;
        const event=JSON.parse(line);
        if(event.result){
          context=event.result.context||null;
          update=render(event.result);send.disabled=false;status.textContent='';
        }else update(event);
      }
    }
  }catch(err){if(!controller.signal.aborted){status.className='error';status.textContent=err.message;}}
  finally{if(controller===active){send.disabled=false;update?.({done:true});}}
};
