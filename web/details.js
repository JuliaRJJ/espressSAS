import {button,el,get,fields,source,flex,link} from './api.js';
import {num,unit,prop,medium,kind,flag} from './formatters.js';
import {grid,raw,openProfile,tabs,browse} from './cards.js';
import {stats} from './charts.js';
import {downloads} from './export.js';

const labels={inchi_key_full:'Полный InChIKey',inchi_key_parent:'InChIKey родительской структуры',canonical_smiles:'Канонический SMILES',inchikey:'InChIKey',reference_match_type:'Связь с источником',
  source_url:'Ссылка на источник',raw_record_uid:'Исходная запись',normalized_value:'Нормализованное значение',normalized_unit:'Единица после нормализации',
  value_cat:'Категория',name:'Название',uid:'Идентификатор',kind:'Тип образца',record_kind:'Тип записи',sample_name_reported:'Исходное название',
  temperature_c:'Температура, °C',medium:'Среда',salinity_mg_l:'Минерализация, мг/л',ph:'pH',additives_raw:'Добавки',
  surfactant_concentration:'Концентрация ПАВ',surfactant_concentration_unit:'Единица концентрации',oil_phase:'Нефтяная фаза',
  oil_api_gravity:'Плотность, °API',oil_density_g_cm3:'Плотность нефти, г/см³',method:'Метод',method_raw:'Метод в источнике',
  notes:'Примечания',source_dataset:'Набор данных',source_locator:'Обозначение в источнике',is_calculated:'Признак расчёта',
  normalization_status:'Нормализация',fraction:'Доля',fraction_kind:'Тип доли',formula:'Формула',cas:'CAS',match:'Тип сопоставления',
  raw_value:'Исходное значение',raw_unit:'Исходная единица',value:'Значение',position:'Позиция',reference_doi:'DOI',p_value:'p-значение'};
function params(obj,required=[]){
  const out={};
  for(const k of new Set([...required,...Object.keys(obj)])){
    if(/(^uid$|_id$|^id$|^priority_)/.test(k))continue;
    const v=obj[k];
    out[labels[k]||k.replaceAll('_',' ')]=v==null?'Не указано':k==='source_url'?link(v,v):k==='medium'?medium(v):k==='kind'?kind(v):
      typeof v==='boolean'?flag(v):typeof v==='number'?num(v):v;
  }
  return fields(out);
}
export function normalize(r,g){
  if(r.measurement_uid)return r;
  return {measurement_uid:r.uid,property_code:r.code,value:r.value,value_cat:r.label,unit:r.unit,conditions:[r.condition],sources:r.sources,
    sample:{uid:g.id,name:g.name},is_calculated:r.calculated,source_locator:r.locator};
}
const val=r=>r.value_cat||num(r.value)+' '+unit(r.unit);
export function recordTabs(summary,all,references,state){
  const node=tabs([['По запросу',summary],['Все параметры',all],['Источники',references]],state.current,name=>state.current=name);
  node.classList.add('record-tabs');
  return node;
}

export function references(sources,record,meta={}){
  const box=el('div');
  if(sources.length)box.append(el('h3','Связанные источники в базе'));
  for(const s of sources)box.append(flex(source(s),el('span',s.title||'')));
  if(!sources.length&&!Object.values(meta).some(v=>v instanceof Node)&&!meta['Идентификатор источника'])box.append(el('p','Источник не указан.'));
  box.append(fields(meta),raw(record));
  return box;
}

export function measurementView(r,state={}){
  const box=el('div',null,'record');
  box.append(el('h3',prop(r.property_code)),el('div',val(r),'value'));
  let request;
  const load=()=>request??=get('/measurements/'+encodeURIComponent(r.measurement_uid)+'/details').catch(e=>{request=null;throw e;});
  const summary=()=>{
    const view=el('div');
    if(!r.conditions.length)view.append(el('p','Условия не указаны.'));
    for(const c of r.conditions)view.append(fields({'Температура, °C':c.temperature_c==null?null:num(c.temperature_c),
      'Среда':c.medium?medium(c.medium):null,'Минерализация, г/л':c.salinity_mg_l==null?null:num(c.salinity_mg_l/1000),
      'Концентрация ПАВ':c.surfactant_concentration==null?null:num(c.surfactant_concentration)+' '+(c.surfactant_concentration_unit||''),
      'pH':c.ph,'Добавки':c.additives_raw}));
    view.append(fields({'Расчётное значение':flag(r.is_calculated)}));
    return view;
  };
  const full=async()=>{
    const data=await load(),view=el('div');
    view.append(el('h3','Условия эксперимента'));
    for(const c of data.conditions.length?data.conditions:[{}])view.append(params(c,['temperature_c','medium','salinity_mg_l','ph','additives_raw','surfactant_concentration']));
    view.append(el('h3','Образец и компоненты'));
    for(const s of [...data.samples,...data.components])view.append(params(s));
    if(!data.samples.length)view.append(el('p',r.sample?.name||'Связанный образец не указан.'));
    view.append(el('h3','Сведения об измерении'),params(data.measurement,['method','is_calculated','source_dataset']));
    for(const v of data.reported)view.append(params(v));
    if(data.catalog.length)view.append(el('h3','Каталог ПАВ96'),...data.catalog.map(c=>params(c)));
    view.append(raw(data));
    return view;
  };
  const refs=async()=>{
    const d=await load(),m=d.measurement;
    const view=references(d.sources,d,{'DOI из записи измерения':m.reference_doi?source({identifier:m.reference_doi}):null,
      'Набор данных':m.source_dataset,'Обозначение в источнике':m.source_locator,'ID записи':m.uid});
    for(const c of d.catalog)view.append(params(c));
    return view;
  };
  box.append(recordTabs(summary,full,refs,state));
  return box;
}

export function measurements(g,rows){
  const root=el('div'),detail=el('div');
  const multi=rows.length>1;
  const state={};
  function show(i){
    const r=rows[i];
    const nav=flex();
    if(multi){
      nav.append(button('← К списку',()=>{state.current=null;detail.replaceChildren();list.hidden=false;}),el('span',(i+1)+' из '+rows.length,'badge'));
      if(i)nav.append(button('Предыдущее',()=>show(i-1)));
      if(i+1<rows.length)nav.append(button('Следующее',()=>show(i+1)));
    }
    list.hidden=true;
    detail.replaceChildren(nav,measurementView(r,state));
  }
  const list=el('div');
  root.append(list,detail);
  if(!multi){if(rows.length)show(0);return root;}
  const format=(r,key)=>r.conditions.map(c=>num(c[key])).join(' / ')||'—';
  const lines=rows.map((r,i)=>[button(String(i+1)+' ›',()=>show(i),'text'),prop(r.property_code),val(r),
    format(r,'temperature_c'),format(r,'salinity_mg_l'),r.conditions.map(c=>num(c.surfactant_concentration)+' '+(c.surfactant_concentration_unit||'')).join(' / '),
    r.sources.map(x=>x.identifier||x.uid).join(', ')]);
  const actions=[['Измерения · '+rows.length,()=>grid(['№','Свойство','Значение','°C','мг/л','Конц.','Источник'],lines)],
    ['Графики и статистика',()=>{
      const box=el('div');
      for(const code of new Set(rows.map(r=>r.property_code))){
        const data=rows.filter(r=>r.property_code===code&&Number.isFinite(r.value));
        if(data.length){const chart=stats(data);chart.open=true;box.append(el('h3',prop(code)),chart);}
      }
      if(!box.childElementCount)box.append(el('p','Нет числовых значений.'));
      return box;
    }],['Источники',()=>flex(...Array.from(new Map(rows.flatMap(r=>r.sources.map(s=>[s.uid,s]))).values(),source))]];
  list.append(downloads(rows),tabs(actions));return root;
}
export function structureRecord(g){
  const node=el('div');
  const c=g.chemistry;
  node.append(fields({'Сходство по Танимото':c.similarity==null?null:num(+(100*c.similarity).toFixed(1))+'%','Основание отбора':c.origin,'Гидрофоб каталога':c.description}));
  chemistry(g.id).then(view=>node.append(view,raw(c))).catch(e=>node.append(el('p',e.message,'error')));
  return node;
}

export function resultPanel(g,content,open){
  const box=el('article');
  box.append(el('div','Подробности результата','eyebrow'),el('h2',g.name||g.id));
  if(open||g.id?.toLowerCase().includes(':sample:'))box.append(button('Открыть карточку ПАВ',open||(()=>openProfile(g.id))));
  box.append(content);return box;
}

export async function chemistry(uid){
  const box=el('div'),data=await get('/chemistry/'+encodeURIComponent(uid));
  if(data.component){
    const img=el('img');img.src='/compounds/'+encodeURIComponent(data.component)+'/structure.png';
    img.alt='Структура соединения';img.loading='lazy';box.append(img);
  }
  if(data.conflicts.length)box.append(el('p','Структуры источников расходятся по признакам — '+data.conflicts.join(', ')+'. Проверьте соответствие продукта.','warning'));
  if(!data.sources.length)box.append(el('p','Для этого образца нет однозначной структуры.'));
  for(const s of data.sources){
    const f=s.features;
    box.append(el('h3',s.source),el('span',s.status,'badge'),fields({
      'Гидрофоб по каталогу':s.hydrophobe,'Головная группа':s.head,'Формула каталога':s.formula,
      'Тип фрагмента':f?.hydrophobe,'Ароматических колец':f?.rings,'Ароматических атомов':f?.aromatic_atoms,
      'Атомов углерода':f?.carbons,'Наибольшая длина цепи':f?.chain?'C'+f.chain:'Не определена',
      'Цепи фрагментов':f?.fragments.map(x=>'C'+x).join(', '),'Разветвление цепи':flag(f?.branched),
      'Двойных связей вне ароматической системы':f?.double_bonds,'Распознанные группы':f?.groups.join(', '),'SMILES':s.smiles}));
  }
  box.append(el('p','Расчёт RDKit по указанным структурам. Длина — максимальный путь по ациклическим атомам углерода без карбонильных групп. Разветвление — минимум три соседа внутри такой цепи. Диапазон каталога относится к продукту.','note'));
  return box;
}

export async function similar(uid){
  const items=await get('/samples/'+encodeURIComponent(uid)+'/similar');
  if(!items.length)return el('p','Недостаточно структурных данных для сравнения.');
  const box=el('div'),comparison=flex(),selected=new Set();
  box.append(el('p','Ближайшие структуры по коэффициенту Танимото. Сходство не гарантирует совпадения свойств.','note'));
  box.append(grid(['ПАВ','Сходство','Класс','Измерений','Сравнить'],items.map(s=>{
    const pick=el('input');pick.type='checkbox';pick.setAttribute('aria-label','Сравнить '+s.name);
    pick.onchange=()=>{
      if(pick.checked)selected.add(s);else selected.delete(s);
      comparison.replaceChildren();
      for(const item of selected){
        const c=item.components[0],node=el('div'),img=el('img');
        img.src='/compounds/'+encodeURIComponent(c.id)+'/structure.png';img.alt=item.name;
        node.append(el('strong',item.name),img,el('p',c.smiles,'note'));comparison.append(node);
      }
    };
    return [button(s.name||s.id,()=>openProfile(s.id),'text'),num(+(s.similarity*100).toFixed(1))+'%',s.components[0]?.class,s.measured,pick];
  }),i=>browse(items,i,s=>resultPanel(s,structureRecord({...s,chemistry:{similarity:s.similarity,origin:'SMILES соединения'}})))),comparison);
  comparison.classList.add('structures');return box;
}
