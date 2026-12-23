import {similar,chemistry,recordTabs,references} from './details.js';
import {button,el,get,section,fields,link,source,flex,json} from './api.js';
import {kind,flag,prop,num,unit} from './formatters.js';
import {table} from './tables.js';

const url=id=>'/samples/'+encodeURIComponent(id);
const profile=document.querySelector('#profile');

function components(info){
  const box=el('div');
  if(info.sample.formulation_components)box.append(fields({'Состав по исходной записи':info.sample.formulation_components}));
  if(!info.components.length)box.append(el('p','В графе нет привязанного соединения.'));
  for(const c of info.components){
    box.append(el('strong',c.name||c.uid),fields({
      'Формула':c.formula,'Молекулярная масса, г/моль':c.molecular_weight,'CAS':c.cas_all||c.cas,
      'Класс ПАВ':c.surfactant_class,'Доля компонента':c.fraction==null?null:c.fraction_kind==='pure'?'100%':c.fraction,
      'Название IUPAC':c.iupac_name,'PubChem':c.pubchem_cid?link(c.pubchem_title||'CID '+c.pubchem_cid,
        'https://pubchem.ncbi.nlm.nih.gov/compound/'+encodeURIComponent(c.pubchem_cid)):null,
      'Формальный заряд':c.formal_charge,'Смесь':flag(c.is_mixture),'Нет противоиона':flag(c.counterion_missing),
      'Акцепторы H-связей':c.hba,'Доноры H-связей':c.hbd,'TPSA, Å²':c.tpsa,'Вращаемые связи':c.rotatable_bonds,
      'XLogP':c.xlogp,'ID':c.uid}));
    if(c.canonical_smiles)box.append(section('Структура молекулы',()=>{
      const v=el('div'),image=el('img');
      image.alt='Структура '+c.name;
      image.onerror=()=>image.replaceWith(el('p','Структуру не удалось отобразить.'));
      image.src='/compounds/'+encodeURIComponent(c.uid)+'/structure.png';
      v.append(image,fields({'SMILES':c.canonical_smiles,'InChI':c.inchi,'InChIKey':c.inchi_key_full}));return v;
    },true));
    if(c.synonyms)box.append(section('Синонимы',el('p',String(c.synonyms).split(' | ').join(' · '))));
  }
  return box;
}
function sources(info){
  const box=el('div');
  if(!info.sources.length) box.append(el('p','Источники не указаны.'));
  for(const {source:s,n} of info.sources){
    box.append(flex(source(s),el('span','Измерений в источнике для образца — '+n,'note')));
    box.append(section('Другие образцы из этого источника',async()=>{
      const list=el('div');let offset=0;
      async function more(){
        const data=await get('/sources/'+encodeURIComponent(s.uid)+'/samples',{offset,limit:20});
        next.remove();offset+=data.length;
        for(const x of data)if(x.uid!==info.sample.uid)list.append(flex(button(x.name||x.uid,()=>openProfile(x.uid),'text'),el('span','× '+x.n,'note')));
        if(data.length===20)list.append(next);
        if(!list.childElementCount)list.append(el('p','Других образцов нет.'));
      }
      const next=button('Показать ещё',more);
      await more();return list;
    }));
  }
  return box;
}

export function grid(headers,rows,onRow){
  const box=el('div',null,'scroll study'),t=el('table');
  const h=t.createTHead().insertRow();
  for(const name of onRow?[...headers,"Детали"]:headers)h.append(el('th',name));
  const body=t.createTBody();
  for(const [index,cells] of rows.entries()){
    const row=body.insertRow();
    for(const c of cells)row.insertCell().append(c instanceof Node?c:String(c??'—'));
    if(onRow)row.insertCell().append(button("Подробнее",()=>onRow(index)));
    const action=row.querySelector('button.text');
    if(action){
      row.className='clickable';
      row.onclick=e=>{if(!e.target.closest('button,a,label,input,summary,details'))onRow?onRow(index):action.click();};
    }
  }
  box.append(t);return box;
}

export function tabs(entries,initial,onChange){
  const box=el('div'),menu=flex(),panel=el('div');
  menu.classList.add('tabbar');box.append(menu,panel);
  let current;
  async function activate(b,build){
    current=b;onChange?.(b.textContent);
    for(const x of menu.children)x.setAttribute('aria-pressed',String(x===b));
    panel.replaceChildren(el('p','Загрузка…','note'));
    try{const content=await build();if(current===b)panel.replaceChildren(content);}
    catch(e){if(current===b)panel.textContent=e.message;}
  }
  for(const [name,fn] of entries){
    const b=button(name,()=>activate(b,fn),'tab');menu.append(b);
  }
  menu.children[Math.max(0,entries.findIndex(([name])=>name===initial))].click();
  return box;
}

export function raw(data){
  return button('Исходная запись',()=>showModal(json(data)));
}

async function properties(info){
  const box=el('div'),rows=[];
  for(let offset=0;;offset+=100){
    const page=await get('/measurements',{sample:info.sample.uid,limit:100,offset});
    rows.push(...page.items);if(!page.has_more)break;
  }
  if(!rows.length)return el('p','У образца нет связанных измерений.');
  const sets=new Map(),detail=el('div');
  for(const r of rows){
    const key=JSON.stringify([r.property_code,r.unit]);
    if(!sets.has(key))sets.set(key,[]);
    sets.get(key).push(r);
  }
  const category=code=>/^(Oil_|water_|Pour_|Cloud_|Krafft_|Emulsion_|Salt_|Static_|dynamic_retention|winsor_|Biodegradation|Hydrolysis|Sor_|Nc_)/.test(code)?'Технологические':'Физико-химические';
  const lines=Array.from(sets.values(),items=>{
    const values=items.map(r=>r.value).filter(Number.isFinite).sort((a,b)=>a-b);
    const n=values.length,k=items[0].property_code;
    const show=()=>detail.replaceChildren(el('h3',prop(k)),table(items));
    return [button(prop(k),show,'text'),unit(items[0].unit)||'—',num(values[0]),
      num(n?(values[Math.floor((n-1)/2)]+values[Math.floor(n/2)])/2:null),num(values.at(-1)),items.length];
  });
  const filter=el('select'),summary=el('div');
  filter.setAttribute('aria-label','Раздел свойств');
  for(const name of ['Все свойства','Физико-химические','Технологические'])filter.append(new Option(name,name));
  const types=Array.from(sets.values(),items=>category(items[0].property_code));
  filter.onchange=()=>{
    const subset=lines.filter((line,i)=>!filter.selectedIndex||types[i]===filter.value);
    summary.replaceChildren(subset.length?grid(['Свойство','Ед.','Мин.','Медиана','Макс.','Записей'],subset):el('p','Для этой категории нет измерений.'));
    detail.replaceChildren();
  };
  filter.onchange();
  box.append(el('p','Все измерения этого образца по каждой единице отдельно. Выберите свойство для просмотра записей и графиков.','note'),
    flex(filter),summary,detail);
  return box;
}

export function routeList(routes){
  if(!routes.length)return el('p','Прямых связей с маршрутами синтеза не найдено.');
  const labels={exact_inchi_key:'Совпадение InChIKey компонента',representative_only:'Представительная структура',uvcb_no_smiles:'Продукт без однозначной структуры'};
  const state={};
  const entries=routes.map(({raw:r,sources},i)=>['Маршрут '+(i+1),()=>{
    const box=el('div',null,'record');
    const status=labels[r.compound_match_status]||r.compound_match_status||'Соответствие не указано';
    const main={'Уравнение':r.equation,'Описание процедуры':r.procedure||'Не указано в записи'};
    const summary=()=>fields({...main,'Сведения источника':!r.procedure?r.description:null});
    const full=()=>{
      const view=el('div');
      view.append(fields({'Название на английском':r.name_en,...main,'Описание':r.description,'Примечания':r.notes,
        'SMILES реакции':r.reaction_smiles,'SMILES продукта':r.product_smiles,'Исходный SMILES продукта':r.product_smiles_raw,
        'InChIKey продукта':r.product_inchi_key_full,'InChIKey родительской структуры':r.product_inchi_key_parent,
        'Строка каталога':r.catalog_row,'Идентификатор источника':r.source_identifier,'Обозначение в источнике':r.source_locator,
        'ID соединения':r.compound_id,'ID маршрута':r.route_id,'ID источника':r.source_id,'ID исходной записи':r.raw_record_id,
        'ID при импорте':r.legacy_id,'Идентификатор в графе':r.uid}),raw(r));
      return view;
    };
    const refs=()=>references(sources,r,{'Идентификатор источника':sources.some(s=>s.identifier===r.source_identifier)?null:r.source_identifier,'Обозначение в источнике':r.source_locator,
      'Строка каталога':r.catalog_row,'Сведения источника':r.description,'ID маршрута':r.route_id});
    box.append(el('h3',r.name),el('span',status,'badge'),recordTabs(summary,full,refs,state));
    return box;
  }]);
  if(routes.length>1)entries.push(['Сравнить',()=>grid(['№','Источник','Соответствие','Уравнение','Процедура'],
    routes.map(({raw:r},i)=>[i+1,r.source_identifier,labels[r.compound_match_status],r.equation,r.procedure?'Есть':'Нет']))]);
  return tabs(entries);
}

// Keep the actual views so tab state, form controls and pending loads survive a return.
const historyStack=[];
const content=profile.querySelector('.modal-content');
const back=profile.querySelector('[data-back]');
const closeAll=profile.querySelector('[data-all]');
const closeOne=profile.querySelector('[data-close]');

function renderLevel(node,scroll=0,focus=null){
  back.hidden=closeAll.hidden=!historyStack.length;
  content.replaceChildren(node);
  if(!profile.open)profile.showModal();
  (focus?.isConnected&&!focus.disabled?focus:closeOne).focus({preventScroll:true});
  profile.scrollTop=scroll;
}

function showModal(node,replace=false){
  if(profile.open&&!replace){
    historyStack.push({node:content.firstElementChild,scroll:profile.scrollTop,focus:document.activeElement});
  }
  renderLevel(node);
}

function dismissAll(){
  historyStack.length=0;
  profile.close();
  content.replaceChildren();
}

function goBack(){
  const previous=historyStack.pop();
  if(previous)renderLevel(previous.node,previous.scroll,previous.focus);
  else dismissAll();
}

back.onclick=closeOne.onclick=goBack;
closeAll.onclick=dismissAll;
profile.oncancel=event=>{
  event.preventDefault();
  goBack();
};

export function openProfile(uid){
  showModal(profileView({id:uid},null));
}

export function profileView(g,content,initial,paths){
  const box=el('article');
  const sample=g.id?.includes(':Sample:')||g.id?.includes(':sample:');
  const info=sample?get(url(g.id)):Promise.resolve(null);
  const title=el('h2',g.name||g.id),meta=el('div',g.family||'','note');
  box.append(title,meta);
  const entries=[];
  if(content)entries.push(['По запросу',content]);
  if(sample){
    info.then(v=>{
      title.textContent=v.sample.name||g.id;
      meta.textContent=[kind(v.sample.kind),v.components[0]?.formula,v.components[0]?.cas].filter(Boolean).join(' · ');
    }).catch(e=>{meta.textContent=e.message;});
    entries.push(['Состав и структура',async()=>components(await info)],
      ['Свойства',async()=>properties(await info)]);
  }
  if(!sample&&!g.catalog)entries.push(['Образец',()=>el('p','В источнике указано название, но запись не связана с отдельной карточкой ПАВ. Доступны исходные данные.')]);
  if(g.catalog)entries.push(['Каталог',()=>{
    const node=el('div');
    node.append(fields({'Название':g.name,'Группа':g.family,'Тип':g.kind,'CAS':g.cas,'Гидрофоб':g.hydrophobe,'Головная группа':g.head,'Формула':g.formula,'Референс':g.reference,'SMILES':g.smiles}));
    if(g.samples?.length){
      node.append(el('h3','Связанные образцы'));
      for(const id of new Set(g.samples))node.append(button(id,()=>openProfile(id),'text'));
    }else node.append(el('p','Прямая связь с образцом отсутствует.'));
    return node;
  }]);
  if(paths?.length||sample)entries.push(['Синтез',async()=>routeList(paths?.length?paths:await get(url(g.id)+'/routes'))]);
  if(sample)entries.push(['Источники',async()=>sources(await info)],['Похожие ПАВ',()=>similar(g.id)]);
  if(sample||g.catalog)entries.push(['Структурный анализ',()=>chemistry(g.id)]);
  entries.push(['Данные',async()=>raw(await info||g)]);
  box.append(tabs(entries,initial));return box;
}

export function browse(groups,i,make,replace=false){
  const box=el('div');
  box.append(make(groups[i]));
  const bar=flex();
  if(i)bar.append(button('← Предыдущий',()=>browse(groups,i-1,make,true)));
  if(i+1<groups.length)bar.append(button('Следующий →',()=>browse(groups,i+1,make,true)));
  box.append(bar);showModal(box,replace);
}
